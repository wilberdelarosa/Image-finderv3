"""
run_extraction.py — Pipeline de extracción por documento
=========================================================
Invocado por el servidor Vite cuando el usuario hace clic en
"Iniciar extracción de productos" en la UI.

Estrategia: PyMuPDF local + Groq texto. SIN Gemini.
Filtra logos/iconos y solo sube productos reales.

Uso:
  python run_extraction.py --pdf <ruta.pdf> --segmento <codigo> --segmento-nombre <nombre>
"""
import argparse
import os
import sys
import json
import hashlib
import re
import unicodedata
import time
from io import BytesIO
from pathlib import Path

import fitz  # PyMuPDF
import numpy as np
import cv2
from PIL import Image
from dotenv import load_dotenv
from supabase import create_client, Client

# --- Config ---
env_path = r"c:\Users\wilbe\Downloads\image finder\catalogo a buscar imagenes\.env"
load_dotenv(dotenv_path=env_path)

SUPABASE_URL = os.environ.get("SUPABASE_PROJECT_REF")
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
if SUPABASE_URL and not SUPABASE_URL.startswith("http"):
    SUPABASE_URL = f"https://{SUPABASE_URL}.supabase.co"

GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
SUPABASE_BUCKET = "catalogo-imagenes"
TABLE = "catalogo_productos_segmentados"

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

# Groq
groq_client = None
if GROQ_API_KEY:
    try:
        from groq import Groq
        groq_client = Groq(api_key=GROQ_API_KEY)
        print("✅ Groq inicializado", flush=True)
    except Exception as e:
        print(f"⚠️ Groq no disponible: {e}", flush=True)

# ─── Utilidades ───

def sanitize(name: str) -> str:
    n = unicodedata.normalize('NFKD', name).encode('ASCII', 'ignore').decode('utf-8')
    return "".join(c if c.isalnum() else "_" for c in n)[:50]

def img_hash(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()[:12]

def is_logo_or_icon(pil_img: Image.Image, text: str) -> bool:
    """Detecta si una imagen es un logo/icono en vez de un producto real."""
    w, h = pil_img.size

    # Muy pequeña
    if w < 100 or h < 100:
        return True

    # Aspecto extremo (banners, barras)
    ratio = w / max(h, 1)
    if ratio > 5 or ratio < 0.2:
        return True

    # Analizar contenido: logos suelen tener muy pocos colores
    arr = np.array(pil_img.resize((100, 100)))
    if arr.ndim == 3:
        unique_colors = len(np.unique(arr.reshape(-1, 3), axis=0))
        if unique_colors < 15:
            return True

    # Detectar si es solo texto (sin objeto visual real)
    gray = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(gray, 50, 150)
    edge_ratio = np.count_nonzero(edges) / max(1, edges.size)

    # Logos suelen tener bordes muy definidos pero poca área
    # Productos reales tienen más gradientes
    if edge_ratio < 0.005:  # Casi sin bordes = bloque de color/logo
        return True

    # Texto en la imagen: si todo el texto asociado es solo una URL o marca
    if text:
        t_lower = text.lower().strip()
        logo_patterns = [
            "www.", ".com", ".cl", ".co", "distribuciones", "catálogo",
            "catalogo de productos", "all rights", "©", "®", "™"
        ]
        if any(p in t_lower for p in logo_patterns) and len(t_lower) < 60:
            return True

    return False

def infer_category(text: str) -> str:
    t = (text or "").upper()
    rules = [
        ("Televisores", ["TV", "TELEVISOR", "QLED", "UHD", "SMART TV", "GOOGLE TV", "ANDROID TV"]),
        ("Refrigeración", ["NEVERA", "REFRIGERADOR", "CONGELADOR", "FRIGOBAR", "VITRINA REFRIG", "ENFRIADOR"]),
        ("Lavado", ["LAVADORA", "SECADORA DE ROPA"]),
        ("Climatización", ["ABANICO", "VENTILADOR", "AIRE ACONDICIONADO", "BTU", "INVERTER", "ACONDICIONADOR"]),
        ("Cocina", ["ESTUFA", "HORNO", "MICROONDAS", "ARROCERA", "FREIDORA", "SANDWICHERA", "TOSTADORA", "PIZZA"]),
        ("Preparación", ["LICUADORA", "BATIDORA", "CAFETERA", "HERVIDOR", "EXTRACTOR", "PROCESADOR", "TETERA"]),
        ("Planchado", ["PLANCHA DE VAPOR", "PLANCHA ELECTRICA", "PLANCHA A VAPOR"]),
        ("Audio y Video", ["SOUNDBAR", "BARRA DE SONIDO", "PARLANTE", "BOCINA", "HOME THEATER"]),
        ("Muebles de Sala", ["SOFÁ", "SOFA", "SALA", "SECCIONAL", "BUTACA", "POLTRONA"]),
        ("Muebles de Comedor", ["COMEDOR", "MESA DE COMEDOR", "SILLA DE COMEDOR", "JUEGO DE COMEDOR"]),
        ("Sillas", ["SILLA", "BANQUETA", "TABURETE", "BAR"]),
        ("Camas y Dormitorio", ["CAMA", "LITERA", "CAMAROTE", "NOCHE", "DORMITORIO"]),
        ("Muebles de Exterior", ["EXTERIOR", "TERRAZA", "PATIO", "JARDÍN", "PISCINA", "REPOSERA", "TUMBONA"]),
        ("Almacenamiento", ["GABINETE", "ESTANTE", "ANAQUEL", "ORGANIZADOR", "CLOSET", "ARMARIO"]),
        ("Muebles Varios", ["MESA", "MUEBLE", "ESCRITORIO", "RACK"]),
    ]
    for cat, keywords in rules:
        if any(k in t for k in keywords):
            return cat
    return "Otros"

def infer_brand(filename: str) -> str:
    fn = filename.upper()
    brands = {
        "PREMIER": "Premier", "TCL": "TCL", "DRIJA": "Drija",
        "RIMAX": "Rimax", "JENSEN": "Jensen", "ISHA": "ISHA",
        "MABEC": "Mabec", "MABE": "Mabe",
    }
    for key, val in brands.items():
        if key in fn:
            return val
    return Path(filename).stem[:25]

# ─── Auto-crop ───

def auto_crop_whitespace(pil_img: Image.Image, threshold=240, min_size=80) -> Image.Image:
    arr = np.array(pil_img)
    if arr.ndim == 3:
        gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    else:
        gray = arr

    mask = gray < threshold
    coords = np.argwhere(mask)
    if len(coords) < 10:
        return pil_img

    y0, x0 = coords.min(axis=0)
    y1, x1 = coords.max(axis=0)

    h, w = gray.shape
    y0 = max(0, y0 - 5)
    x0 = max(0, x0 - 5)
    y1 = min(h, y1 + 5)
    x1 = min(w, x1 + 5)

    if (x1 - x0) < min_size or (y1 - y0) < min_size:
        return pil_img

    return pil_img.crop((x0, y0, x1, y1))

# ─── Capa 1: Extracción Local ───

def find_nearest_text(img_rect: fitz.Rect, text_blocks: list) -> str:
    scored = []
    for block in text_blocks:
        if len(block) < 5:
            continue
        text_rect = fitz.Rect(block[:4])
        content = block[4].strip()
        if not content or len(content) < 3:
            continue

        lower = content.lower()
        if any(noise in lower for noise in ["página", "pagina", "hora:", "fecha:", "catálogo 2025", "catalogo de productos"]):
            continue

        img_cx = (img_rect.x0 + img_rect.x1) / 2
        txt_cx = (text_rect.x0 + text_rect.x1) / 2

        h_dist = abs(img_cx - txt_cx)
        v_dist = text_rect.y0 - img_rect.y1

        score = 0.0
        if 0 < v_dist < 200:
            score += 3.0 - (v_dist / 100)
        elif abs(v_dist) < 50 and h_dist < 300:
            score += 2.0
        elif -150 < v_dist < 0:
            score += 1.5
        else:
            continue

        score -= h_dist / 200
        scored.append((score, content))

    if not scored:
        return ""

    scored.sort(key=lambda x: x[0], reverse=True)
    return "\n".join(t for _, t in scored[:4])

def extract_name_from_text(text: str) -> str:
    if not text:
        return ""
    lines = [l.strip() for l in text.split("\n") if l.strip()]
    if not lines:
        return ""

    for line in lines:
        m = re.match(r"Modelo:\s*\S+\s+(.+?)(?:\s+Emp:|\s+220V|\s+110V|$)", line, re.IGNORECASE)
        if m:
            return m.group(1).strip()[:80]
        m = re.match(r"\*\*\s*EXISTENCIA:\d+\s+(.+?)(?:\s+[A-Z]{2,4}-\d|$)", line, re.IGNORECASE)
        if m:
            return m.group(1).strip()[:80]
        m = re.match(r"\d{4,6}\s+(.+)", line)
        if m and len(m.group(1).strip()) > 5:
            return m.group(1).strip()[:80]

    first = re.sub(r"^Modelo:\s*\S+\s*", "", lines[0], flags=re.IGNORECASE).strip()
    if first and len(first) > 3:
        return first[:80]
    return ""

def extract_page_products(doc, page_num: int) -> list[dict]:
    page = doc[page_num]
    img_infos = page.get_image_info(hashes=False)
    text_blocks = page.get_text("blocks")

    products = []
    seen_hashes = set()

    for img_info in img_infos:
        bbox = img_info.get("bbox")
        if not bbox:
            continue

        rect = fitz.Rect(bbox)
        if rect.width < 60 or rect.height < 60:
            continue

        try:
            pix = page.get_pixmap(clip=rect, matrix=fitz.Matrix(3, 3))
            raw_bytes = pix.tobytes("png")
        except:
            continue

        h = img_hash(raw_bytes)
        if h in seen_hashes:
            continue
        seen_hashes.add(h)

        pil_img = Image.open(BytesIO(raw_bytes)).convert("RGB")
        pil_img = auto_crop_whitespace(pil_img)

        if pil_img.width < 80 or pil_img.height < 80:
            continue

        associated_text = find_nearest_text(rect, text_blocks)

        # *** FILTRO CLAVE: Excluir logos/iconos ***
        if is_logo_or_icon(pil_img, associated_text):
            continue

        nombre = extract_name_from_text(associated_text)

        buf = BytesIO()
        pil_img.save(buf, format="PNG", optimize=True)
        png_bytes = buf.getvalue()

        products.append({
            "nombre": nombre,
            "descripcion": associated_text[:500] if associated_text else "",
            "png_bytes": png_bytes,
            "page": page_num + 1,
            "text_raw": associated_text,
        })

    return products

# ─── Capa 2: Groq ───

def refine_with_groq(nombre: str, text: str) -> tuple[str, str]:
    if not groq_client or not text or len(text) < 10:
        return nombre or "Producto", text[:300] if text else ""

    try:
        prompt = f"""Eres un asistente que estructura datos de catálogo de productos en español.
Texto del producto:
\"\"\"{text[:1500]}\"\"\"

Extrae:
1. "nombre": nombre corto del producto (ej: "Licuadora 2 en 1", "Sofá Cama Seccional Gris")
2. "descripcion": descripción breve con especificaciones clave

Responde SOLO JSON: {{"nombre": "...", "descripcion": "..."}}"""

        completion = groq_client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
        )

        raw = completion.choices[0].message.content.strip()
        for prefix in ["```json", "```"]:
            if raw.startswith(prefix):
                raw = raw[len(prefix):]
        if raw.endswith("```"):
            raw = raw[:-3]

        data = json.loads(raw.strip())
        # Handle both dict and list responses
        if isinstance(data, list) and len(data) > 0:
            data = data[0] if isinstance(data[0], dict) else {}
        if not isinstance(data, dict):
            data = {}
        n = (data.get("nombre") or nombre or "Producto").strip()
        d = (data.get("descripcion") or text[:300]).strip()
        return n, d
    except Exception as e:
        print(f"      ⚠️ Groq: {e}", flush=True)

    return nombre or "Producto", text[:300] if text else ""

# ─── Supabase ───

def clean_segment(segment_code: str):
    """Elimina productos previos de este segmento."""
    print(f"🧹 Limpiando segmento '{segment_code}'...", flush=True)
    try:
        # Obtener URLs de imágenes del segmento
        existing = supabase.table(TABLE).select("id, imagen_url").eq("segmento_codigo", segment_code).execute()
        rows = getattr(existing, "data", []) or []

        if rows:
            # Borrar archivos del storage
            filenames = []
            for r in rows:
                url = r.get("imagen_url", "")
                if url:
                    fname = url.split("/")[-1].split("?")[0]
                    if fname:
                        filenames.append(fname)

            if filenames:
                for i in range(0, len(filenames), 50):
                    batch = filenames[i:i+50]
                    try:
                        supabase.storage.from_(SUPABASE_BUCKET).remove(batch)
                    except:
                        pass

            # Borrar filas de la tabla
            supabase.table(TABLE).delete().eq("segmento_codigo", segment_code).execute()
            print(f"   ✅ {len(rows)} productos anteriores eliminados", flush=True)
        else:
            print("   ✅ Segmento limpio (sin datos previos)", flush=True)
    except Exception as e:
        print(f"   ⚠️ Error limpiando segmento: {e}", flush=True)

def upload_product(segment_code: str, nombre: str, descripcion: str,
                   categoria: str, modelo: str, png_bytes: bytes,
                   filename: str, source_doc: str, page: int, raw_text: str) -> bool:
    try:
        supabase.storage.from_(SUPABASE_BUCKET).upload(
            file=png_bytes, path=filename,
            file_options={"content-type": "image/png", "upsert": "true"}
        )
        url = supabase.storage.from_(SUPABASE_BUCKET).get_public_url(filename)

        supabase.table(TABLE).insert({
            "segmento_codigo": segment_code,
            "categoria": categoria,
            "nombre": nombre,
            "descripcion": descripcion,
            "modelo": modelo,
            "imagen_url": url,
            "source_document": source_doc,
            "source_page": page,
            "raw_text": (raw_text or "")[:4000],
        }).execute()
        return True
    except Exception as e:
        print(f"      ❌ Upload: {e}", flush=True)
        return False

# ─── Main Pipeline ───

def run_pipeline(pdf_path: str, segment_code: str, segment_name: str):
    pdf_name = os.path.basename(pdf_path)
    brand = infer_brand(pdf_name)

    print("=" * 60, flush=True)
    print(f"📘 EXTRACCIÓN: {pdf_name}", flush=True)
    print(f"   Segmento: {segment_code}", flush=True)
    print(f"   Marca: {brand}", flush=True)
    print(f"   Groq: {'✅' if groq_client else '❌'}", flush=True)
    print("=" * 60, flush=True)

    # Registrar segmento
    try:
        existing = supabase.table("catalogo_segmentos").select("id").eq("codigo", segment_code).limit(1).execute()
        seg_data = getattr(existing, "data", []) or []
        payload = {"codigo": segment_code, "nombre": segment_name, "descripcion": f"Catálogo: {pdf_name}"}
        if seg_data:
            supabase.table("catalogo_segmentos").update(payload).eq("id", seg_data[0]["id"]).execute()
        else:
            supabase.table("catalogo_segmentos").insert(payload).execute()
        print(f"✅ Segmento registrado: {segment_code}", flush=True)
    except Exception as e:
        print(f"⚠️ Segmento (no crítico): {e}", flush=True)

    # Limpiar datos previos del segmento
    clean_segment(segment_code)

    # Abrir PDF
    try:
        doc = fitz.open(pdf_path)
    except Exception as e:
        print(f"❌ No se pudo abrir el PDF: {e}", flush=True)
        sys.exit(1)

    total_pages = len(doc)
    print(f"📄 Páginas: {total_pages}", flush=True)

    total_uploaded = 0
    total_skipped = 0
    global_hashes = set()

    for page_num in range(total_pages):
        products = extract_page_products(doc, page_num)

        if not products:
            continue

        print(f"\n📄 Pág {page_num+1}: {len(products)} productos detectados", flush=True)

        for prod in products:
            # Deduplicar globalmente
            h = img_hash(prod["png_bytes"])
            if h in global_hashes:
                total_skipped += 1
                continue
            global_hashes.add(h)

            nombre_raw = prod["nombre"] or ""
            text = prod.get("text_raw", "")
            categoria = infer_category(text + " " + nombre_raw)

            # Refinar con Groq
            if groq_client and text:
                nombre, descripcion = refine_with_groq(nombre_raw, text)
            else:
                nombre = nombre_raw or f"Producto P{prod['page']}"
                descripcion = prod["descripcion"]

            # Extraer modelo
            model_match = re.search(r'\b[A-Z]{1,4}-[A-Z0-9\-]{2,}\b', (text or "").upper())
            modelo = model_match.group(0) if model_match else ""

            safe = sanitize(nombre)
            fname = f"{segment_code}_{prod['page']:03d}_{safe}_{h}.png"

            ok = upload_product(
                segment_code=segment_code,
                nombre=nombre,
                descripcion=descripcion,
                categoria=categoria,
                modelo=modelo,
                png_bytes=prod["png_bytes"],
                filename=fname,
                source_doc=pdf_name,
                page=prod["page"],
                raw_text=text,
            )

            if ok:
                total_uploaded += 1
                print(f"   ✅ [{total_uploaded}] {nombre[:50]} ({categoria})", flush=True)

            time.sleep(0.2)

    doc.close()

    print(f"\n{'=' * 60}", flush=True)
    print(f"🎉 COMPLETADO: {pdf_name}", flush=True)
    print(f"   Subidos: {total_uploaded}", flush=True)
    print(f"   Duplicados omitidos: {total_skipped}", flush=True)
    print(f"{'=' * 60}", flush=True)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Extracción de productos de un PDF")
    parser.add_argument("--pdf", required=True, help="Ruta al archivo PDF")
    parser.add_argument("--segmento", required=True, help="Código del segmento")
    parser.add_argument("--segmento-nombre", default="", help="Nombre del segmento")
    args = parser.parse_args()

    run_pipeline(args.pdf, args.segmento, args.segmento_nombre or args.segmento)
