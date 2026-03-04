"""
V5 Extractor Adaptativo Multi-Catálogo
=======================================
Estrategia de 3 capas:
  1. PyMuPDF (local, gratis) → extraer imágenes embebidas + texto espacial
  2. Groq (texto, gratis) → generar nombre/descripción estructurados
  3. Gemini Vision (emergencia) → solo si no hay imágenes embebidas

Modo test: 5 productos por documento para verificar antes de full run.
"""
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
SUPABASE_TABLE = "productos"
CATALOG_DIR = r"c:\Users\wilbe\Downloads\image finder\catalogo a buscar imagenes"

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

# Groq client (optional)
groq_client = None
if GROQ_API_KEY:
    try:
        from groq import Groq
        groq_client = Groq(api_key=GROQ_API_KEY)
        print("✅ Groq inicializado")
    except Exception as e:
        print(f"⚠️ Groq no disponible: {e}")

# --- Utilidades ---
def sanitize(name: str) -> str:
    n = unicodedata.normalize('NFKD', name).encode('ASCII', 'ignore').decode('utf-8')
    return "".join(c if c.isalnum() else "_" for c in n)[:50]

def img_hash(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()[:12]

def infer_category(text: str) -> str:
    t = (text or "").upper()
    rules = [
        ("Televisores", ["TV", "TELEVISOR", "QLED", "UHD", "SMART TV", "GOOGLE TV"]),
        ("Refrigeración", ["NEVERA", "REFRIGERADOR", "CONGELADOR", "FRIGOBAR", "VITRINA REFRIG"]),
        ("Lavado", ["LAVADORA", "SECADORA DE ROPA"]),
        ("Climatización", ["ABANICO", "VENTILADOR", "AIRE ACONDICIONADO", "BTU", "INVERTER"]),
        ("Cocina", ["ESTUFA", "HORNO", "MICROONDAS", "ARROCERA", "FREIDORA", "SANDWICHERA", "TOSTADORA"]),
        ("Preparación", ["LICUADORA", "BATIDORA", "CAFETERA", "HERVIDOR", "EXTRACTOR", "PROCESADOR"]),
        ("Planchado", ["PLANCHA DE VAPOR", "PLANCHA ELECTRICA", "PLANCHA A VAPOR"]),
        ("Muebles", ["MESA", "SILLA", "COMEDOR", "SOFÁ", "SOFA", "BUTACA", "SALA", "MUEBLE", "CAMA"]),
        ("Exterior", ["PISCINA", "JARDÍN", "EXTERIOR", "TERRAZA", "PATIO"]),
    ]
    for cat, keywords in rules:
        if any(k in t for k in keywords):
            return cat
    return "Otros"

def infer_brand(filename: str) -> str:
    fn = filename.upper()
    brands = {
        "PREMIER": "Premier", "TCL": "TCL", "DRIJA": "Drija",
        "RIMAX": "Rimax", "JENSEN": "Jensen", "ISHA": "ISHA", "MABEC": "Mabec"
    }
    for key, val in brands.items():
        if key in fn:
            return val
    return Path(filename).stem[:20]

# --- Auto-crop con OpenCV ---
def auto_crop_whitespace(pil_img: Image.Image, threshold=240, min_size=80) -> Image.Image:
    """Elimina bordes blancos excesivos de la imagen."""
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
    
    # Agregar padding de 5px
    h, w = gray.shape
    y0 = max(0, y0 - 5)
    x0 = max(0, x0 - 5)
    y1 = min(h, y1 + 5)
    x1 = min(w, x1 + 5)
    
    if (x1 - x0) < min_size or (y1 - y0) < min_size:
        return pil_img
    
    return pil_img.crop((x0, y0, x1, y1))

# --- Capa 1: Extracción Local con PyMuPDF ---
def extract_page_products_local(doc, page_num: int) -> list[dict]:
    """Extrae productos de una página usando imágenes embebidas + texto espacial."""
    page = doc[page_num]
    
    # Obtener imágenes con bbox
    img_infos = page.get_image_info(hashes=False)
    text_blocks = page.get_text("blocks")
    
    products = []
    seen_hashes = set()
    
    for img_info in img_infos:
        bbox = img_info.get("bbox")
        if not bbox:
            continue
        
        rect = fitz.Rect(bbox)
        
        # Filtrar imágenes pequeñas (logos, iconos)
        if rect.width < 60 or rect.height < 60:
            continue
        
        # Renderizar la región exacta de la imagen a alta resolución
        try:
            pix = page.get_pixmap(clip=rect, matrix=fitz.Matrix(3, 3))
            raw_bytes = pix.tobytes("png")
        except:
            continue
        
        # Deduplicar por hash
        h = img_hash(raw_bytes)
        if h in seen_hashes:
            continue
        seen_hashes.add(h)
        
        # Convertir a PIL y auto-crop
        pil_img = Image.open(BytesIO(raw_bytes)).convert("RGB")
        pil_img = auto_crop_whitespace(pil_img)
        
        # Verificar tamaño post-crop
        if pil_img.width < 80 or pil_img.height < 80:
            continue
        
        # Mapear texto cercano
        associated_text = find_nearest_text(rect, text_blocks)
        
        # Extraer nombre del texto
        nombre = extract_name_from_text(associated_text)
        
        # Guardar PNG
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

def find_nearest_text(img_rect: fitz.Rect, text_blocks: list) -> str:
    """Encuentra el texto más cercano a una imagen, priorizando debajo y alineado."""
    scored = []
    
    for block in text_blocks:
        if len(block) < 5:
            continue
        text_rect = fitz.Rect(block[:4])
        content = block[4].strip()
        if not content or len(content) < 3:
            continue
        
        # Filtrar ruido
        lower = content.lower()
        if any(noise in lower for noise in ["página", "pagina", "hora:", "fecha:", "catálogo 2025"]):
            continue
        
        # Calcular score de proximidad
        # Centros
        img_cx = (img_rect.x0 + img_rect.x1) / 2
        img_cy = (img_rect.y0 + img_rect.y1) / 2
        txt_cx = (text_rect.x0 + text_rect.x1) / 2
        txt_cy = (text_rect.y0 + text_rect.y1) / 2
        
        # Distancia horizontal de centros (normalizada)
        h_dist = abs(img_cx - txt_cx)
        # Distancia vertical
        v_dist = text_rect.y0 - img_rect.y1  # positivo = debajo
        
        score = 0.0
        
        # Bonus: texto debajo de la imagen (lo más común en catálogos)
        if 0 < v_dist < 200:
            score += 3.0 - (v_dist / 100)
        # Texto al lado (a la izquierda, como en Premier)
        elif abs(v_dist) < 50 and h_dist < 300:
            score += 2.0
        # Texto encima
        elif -150 < v_dist < 0:
            score += 1.5
        else:
            continue
        
        # Penalizar desalineación horizontal
        score -= h_dist / 200
        
        scored.append((score, content))
    
    if not scored:
        return ""
    
    scored.sort(key=lambda x: x[0], reverse=True)
    # Tomar los mejores 3 bloques
    best = [t for _, t in scored[:3]]
    return "\n".join(best)

def extract_name_from_text(text: str) -> str:
    """Extrae un nombre de producto limpio desde el texto del catálogo."""
    if not text:
        return ""
    
    lines = [l.strip() for l in text.split("\n") if l.strip()]
    if not lines:
        return ""
    
    # Patrones comunes
    for line in lines:
        # "Modelo: XX-YYYY NOMBRE DEL PRODUCTO"
        match = re.match(r"Modelo:\s*\S+\s+(.+?)(?:\s+Emp:|\s+220V|\s+110V|$)", line, re.IGNORECASE)
        if match:
            return match.group(1).strip()[:80]
        
        # "** EXISTENCIA:XX NOMBRE PRODUCTO CODIGO"
        match = re.match(r"\*\*\s*EXISTENCIA:\d+\s+(.+?)(?:\s+[A-Z]{2,4}-\d|$)", line, re.IGNORECASE)
        if match:
            return match.group(1).strip()[:80]
        
        # "CODIGO NOMBRE..." (para tablas)
        match = re.match(r"\d{4,6}\s+(.+)", line)
        if match:
            candidate = match.group(1).strip()
            if len(candidate) > 5:
                return candidate[:80]
    
    # Fallback: primera línea limpia
    first = lines[0]
    # Quitar "Modelo:" prefix
    first = re.sub(r"^Modelo:\s*\S+\s*", "", first, flags=re.IGNORECASE).strip()
    if first and len(first) > 3:
        return first[:80]
    
    return ""

# --- Capa 2: Refinamiento con Groq ---
def refine_with_groq(nombre: str, text: str) -> tuple[str, str]:
    """Usa Groq para generar nombre y descripción estructurados desde texto."""
    if not groq_client or not text or len(text) < 10:
        return nombre, text[:300]
    
    try:
        prompt = f"""Eres un asistente que estructura datos de catálogo en español.
Texto del producto:
\"\"\"{text[:1500]}\"\"\"

Extrae:
1. "nombre": nombre corto del producto (ej: "Licuadora 2 en 1", "Nevera 510L Inox")
2. "descripcion": descripción breve con specs clave

Responde SOLO JSON: {{"nombre": "...", "descripcion": "..."}}"""
        
        completion = groq_client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
        )
        
        raw = completion.choices[0].message.content.strip()
        # Limpiar markdown
        for prefix in ["```json", "```"]:
            if raw.startswith(prefix):
                raw = raw[len(prefix):]
        if raw.endswith("```"):
            raw = raw[:-3]
        
        data = json.loads(raw.strip())
        n = (data.get("nombre") or nombre).strip()
        d = (data.get("descripcion") or text[:300]).strip()
        if n:
            return n, d
    except Exception as e:
        print(f"      ⚠️ Groq: {e}")
    
    return nombre, text[:300]

# --- Supabase Operations ---
def clean_supabase():
    """Vacía completamente la tabla y el storage."""
    print("🧹 Vaciando base de datos...")
    try:
        supabase.table(SUPABASE_TABLE).delete().neq("id", "00000000-0000-0000-0000-000000000000").execute()
        print("   ✅ Tabla limpia")
    except Exception as e:
        print(f"   ⚠️ Error limpiando tabla: {e}")
    
    print("🧹 Vaciando storage...")
    try:
        files = supabase.storage.from_(SUPABASE_BUCKET).list()
        if files:
            batch_size = 100
            for i in range(0, len(files), batch_size):
                batch = [f["name"] for f in files[i:i+batch_size]]
                supabase.storage.from_(SUPABASE_BUCKET).remove(batch)
            print(f"   ✅ {len(files)} archivos eliminados del storage")
        else:
            print("   ✅ Storage ya estaba vacío")
    except Exception as e:
        print(f"   ⚠️ Error limpiando storage: {e}")

def upload_product(nombre: str, descripcion: str, categoria: str, marca: str,
                   png_bytes: bytes, filename: str, source_doc: str, page: int) -> bool:
    """Sube una imagen y su registro a Supabase."""
    try:
        supabase.storage.from_(SUPABASE_BUCKET).upload(
            file=png_bytes, path=filename,
            file_options={"content-type": "image/png", "upsert": "true"}
        )
        url = supabase.storage.from_(SUPABASE_BUCKET).get_public_url(filename)
        
        supabase.table(SUPABASE_TABLE).insert({
            "nombre": nombre,
            "descripcion": f"[{marca}] {descripcion}",
            "imagen_url": url,
        }).execute()
        return True
    except Exception as e:
        print(f"      ❌ Upload error: {e}")
        return False

# --- Procesador Principal ---
def process_all_catalogs(test_mode=True, max_per_doc=5):
    """Procesa todos los PDFs del directorio de catálogos."""
    pdfs = sorted([f for f in os.listdir(CATALOG_DIR) if f.lower().endswith(".pdf")])
    
    print("=" * 60)
    print(f"🚀 EXTRACTOR V5 ADAPTATIVO")
    print(f"   PDFs encontrados: {len(pdfs)}")
    print(f"   Modo: {'TEST (max {}/doc)'.format(max_per_doc) if test_mode else 'COMPLETO'}")
    print(f"   Groq: {'✅' if groq_client else '❌'}")
    print("=" * 60)
    
    clean_supabase()
    
    total_uploaded = 0
    total_errors = 0
    
    for pdf_name in pdfs:
        pdf_path = os.path.join(CATALOG_DIR, pdf_name)
        brand = infer_brand(pdf_name)
        
        print(f"\n{'─' * 50}")
        print(f"📘 {pdf_name}")
        print(f"   Marca: {brand}")
        
        try:
            doc = fitz.open(pdf_path)
        except Exception as e:
            print(f"   ❌ No se pudo abrir: {e}")
            continue
        
        total_pages = len(doc)
        print(f"   Páginas: {total_pages}")
        
        doc_products = 0
        seen_hashes = set()
        
        for page_num in range(total_pages):
            if test_mode and doc_products >= max_per_doc:
                print(f"   ⏹️ Límite de test alcanzado ({max_per_doc} productos)")
                break
            
            products = extract_page_products_local(doc, page_num)
            
            if not products:
                continue
            
            print(f"   📄 Pág {page_num+1}: {len(products)} productos detectados")
            
            for prod in products:
                if test_mode and doc_products >= max_per_doc:
                    break
                
                # Deduplicar globalmente
                h = img_hash(prod["png_bytes"])
                if h in seen_hashes:
                    continue
                seen_hashes.add(h)
                
                nombre = prod["nombre"] or f"Producto P{prod['page']}"
                text = prod.get("text_raw", "")
                categoria = infer_category(text + " " + nombre)
                
                # Capa 2: Refinar con Groq
                if groq_client and text:
                    nombre, descripcion = refine_with_groq(nombre, text)
                else:
                    descripcion = prod["descripcion"]
                
                # Generar filename único
                safe = sanitize(nombre)
                fname = f"v5_{sanitize(brand)}_{prod['page']:02d}_{safe}_{h}.png"
                
                ok = upload_product(
                    nombre=nombre,
                    descripcion=descripcion,
                    categoria=categoria,
                    marca=brand,
                    png_bytes=prod["png_bytes"],
                    filename=fname,
                    source_doc=pdf_name,
                    page=prod["page"],
                )
                
                if ok:
                    doc_products += 1
                    total_uploaded += 1
                    print(f"      ✅ [{total_uploaded}] {nombre[:50]} ({categoria})")
                else:
                    total_errors += 1
                
                # Pequeño delay para no saturar Groq
                time.sleep(0.3)
        
        doc.close()
        print(f"   📊 Subidos de este documento: {doc_products}")
    
    print(f"\n{'=' * 60}")
    print(f"🎉 EXTRACCIÓN V5 COMPLETA")
    print(f"   Total subidos: {total_uploaded}")
    print(f"   Errores: {total_errors}")
    print(f"{'=' * 60}")

if __name__ == "__main__":
    # MODO TEST: 5 productos por documento
    process_all_catalogs(test_mode=True, max_per_doc=5)
