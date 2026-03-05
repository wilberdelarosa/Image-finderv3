"""
run_extraction.py - Pipeline de extraccion por documento (v2 - Precision Engine)
=================================================================================
Invocado por el servidor Vite cuando el usuario hace clic en
"Iniciar extraccion de productos" en la UI.

Estrategia v2:
  - TABLA: Si la pagina tiene lineas dibujadas, detecta celdas geometricas
    y asocia imagenes con textos que caen DENTRO de la misma celda. 100% preciso.
  - LIBRE: Si no hay tabla, usa clustering geometrico por proximidad Y-axis
    para agrupar imagenes con sus textos mas cercanos vertical y horizontalmente.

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
from typing import Optional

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
        print("[OK] Groq inicializado", flush=True)
    except Exception as e:
        print(f"[WARN] Groq no disponible: {e}", flush=True)

# ================================================================
# UTILIDADES
# ================================================================

def sanitize(name: str) -> str:
    n = unicodedata.normalize('NFKD', name).encode('ASCII', 'ignore').decode('utf-8')
    return "".join(c if c.isalnum() else "_" for c in n)[:50]

def img_hash(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()[:12]

def is_logo_or_icon(pil_img: Image.Image, text: str) -> bool:
    w, h = pil_img.size
    if w < 80 or h < 80:
        return True
    ratio = w / max(h, 1)
    if ratio > 5 or ratio < 0.2:
        return True
    arr = np.array(pil_img.resize((100, 100)))
    if arr.ndim == 3:
        unique_colors = len(np.unique(arr.reshape(-1, 3), axis=0))
        if unique_colors < 15:
            return True
    gray = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(gray, 50, 150)
    edge_ratio = np.count_nonzero(edges) / max(1, edges.size)
    if edge_ratio < 0.005:
        return True
    if text:
        t_lower = text.lower().strip()
        logo_patterns = [
            "www.", ".com", ".cl", ".co", "distribuciones", "catalogo",
            "catalogo de productos", "all rights", "(c)", "(r)"
        ]
        if any(p in t_lower for p in logo_patterns) and len(t_lower) < 60:
            return True
    return False

def infer_category(text: str) -> str:
    t = (text or "").upper()
    rules = [
        ("Televisores", ["TV", "TELEVISOR", "QLED", "UHD", "SMART TV", "GOOGLE TV", "ANDROID TV"]),
        ("Refrigeracion", ["NEVERA", "REFRIGERADOR", "CONGELADOR", "FRIGOBAR", "VITRINA REFRIG", "ENFRIADOR"]),
        ("Lavado", ["LAVADORA", "SECADORA DE ROPA"]),
        ("Climatizacion", ["ABANICO", "VENTILADOR", "AIRE ACONDICIONADO", "BTU", "INVERTER"]),
        ("Cocina", ["ESTUFA", "HORNO", "MICROONDAS", "ARROCERA", "FREIDORA", "SANDWICHERA", "TOSTADORA", "PIZZA"]),
        ("Preparacion", ["LICUADORA", "BATIDORA", "CAFETERA", "HERVIDOR", "EXTRACTOR", "PROCESADOR", "TETERA"]),
        ("Planchado", ["PLANCHA DE VAPOR", "PLANCHA ELECTRICA", "PLANCHA A VAPOR"]),
        ("Audio y Video", ["SOUNDBAR", "BARRA DE SONIDO", "PARLANTE", "BOCINA", "HOME THEATER"]),
        ("Muebles de Sala", ["SOFA", "SALA", "SECCIONAL", "BUTACA", "POLTRONA"]),
        ("Muebles de Comedor", ["COMEDOR", "MESA DE COMEDOR", "SILLA DE COMEDOR", "JUEGO DE COMEDOR"]),
        ("Sillas", ["SILLA", "BANQUETA", "TABURETE", "BAR"]),
        ("Camas y Dormitorio", ["CAMA", "LITERA", "CAMAROTE", "NOCHE", "DORMITORIO"]),
        ("Muebles de Exterior", ["EXTERIOR", "TERRAZA", "PATIO", "JARDIN", "PISCINA", "REPOSERA", "TUMBONA"]),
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

def is_noise_text(content: str) -> bool:
    lower = content.lower().strip()
    noise = ["pagina", "hora:", "fecha:", "catalogo 2025", "catalogo de productos",
             "www.", ".com", "all rights", "premier electric", "derechos reservados"]
    if any(n in lower for n in noise):
        return True
    if len(lower) < 3:
        return True
    return False

# ================================================================
# ESTRATEGIA 1: DETECCION POR CELDAS (TABLAS)
# ================================================================

def detect_table_cells(page: fitz.Page, min_cell_w=50, min_cell_h=50) -> list:
    """
    Detecta celdas de tablas a partir de las lineas dibujadas en la pagina.
    Retorna lista de fitz.Rect representando cada celda.
    """
    drawings = page.get_drawings()
    if not drawings:
        return []

    h_lines = []  # lineas horizontales
    v_lines = []  # lineas verticales

    for d in drawings:
        for item in d.get("items", []):
            if item[0] == "l":  # linea
                p1, p2 = item[1], item[2]
                dx = abs(p2.x - p1.x)
                dy = abs(p2.y - p1.y)
                if dy < 3 and dx > 30:  # horizontal
                    h_lines.append((min(p1.y, p2.y), min(p1.x, p2.x), max(p1.x, p2.x)))
                elif dx < 3 and dy > 30:  # vertical
                    v_lines.append((min(p1.x, p2.x), min(p1.y, p2.y), max(p1.y, p2.y)))
            elif item[0] == "re":  # rectangulo
                rect = item[1]
                if isinstance(rect, fitz.Rect):
                    if rect.width > min_cell_w and rect.height > min_cell_h:
                        h_lines.append((rect.y0, rect.x0, rect.x1))
                        h_lines.append((rect.y1, rect.x0, rect.x1))
                        v_lines.append((rect.x0, rect.y0, rect.y1))
                        v_lines.append((rect.x1, rect.y0, rect.y1))

    if len(h_lines) < 2 or len(v_lines) < 2:
        return []

    # Agrupar lineas cercanas (tolerancia 3px)
    def cluster_values(values, tol=3):
        values = sorted(set(values))
        clusters = []
        for v in values:
            if clusters and abs(v - clusters[-1]) < tol:
                clusters[-1] = (clusters[-1] + v) / 2
            else:
                clusters.append(v)
        return clusters

    y_positions = cluster_values([h[0] for h in h_lines])
    x_positions = cluster_values([v[0] for v in v_lines])

    if len(y_positions) < 2 or len(x_positions) < 2:
        return []

    # Generar celdas como la interseccion de cada par de lineas
    cells = []
    for i in range(len(y_positions) - 1):
        for j in range(len(x_positions) - 1):
            x0 = x_positions[j]
            y0 = y_positions[i]
            x1 = x_positions[j + 1]
            y1 = y_positions[i + 1]
            w = x1 - x0
            h = y1 - y0
            if w >= min_cell_w and h >= min_cell_h:
                cells.append(fitz.Rect(x0, y0, x1, y1))

    return cells


def rect_overlap(r1: fitz.Rect, r2: fitz.Rect) -> float:
    """Calcula la fraccion de r2 que esta dentro de r1."""
    ix0 = max(r1.x0, r2.x0)
    iy0 = max(r1.y0, r2.y0)
    ix1 = min(r1.x1, r2.x1)
    iy1 = min(r1.y1, r2.y1)
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    inter = (ix1 - ix0) * (iy1 - iy0)
    area2 = max(1, r2.width * r2.height)
    return inter / area2


def extract_with_cells(page: fitz.Page, cells: list) -> list:
    """
    Extrae productos usando celdas de tabla.
    Agrupa celdas que comparten la misma fila Y en una sola zona de producto.
    Esto maneja el caso comun donde el texto y la imagen estan en columnas separadas.
    """
    img_infos = page.get_image_info(hashes=False)
    text_blocks = page.get_text("blocks")
    products = []
    seen_hashes = set()

    # Agrupar celdas por fila (similar y0/y1 = misma fila)
    rows = {}
    for cell in cells:
        # Redondear y0 para agrupar celdas de la misma fila
        row_key = round(cell.y0, 0)
        if row_key not in rows:
            rows[row_key] = []
        rows[row_key].append(cell)

    # Para cada fila, crear zonas de producto separando por gaps entre celdas
    product_zones = []
    for row_key in sorted(rows.keys()):
        row_cells = rows[row_key]
        row_cells.sort(key=lambda c: c.x0)

        # Agrupar celdas adyacentes (gap=0) en sub-zonas
        # y separar cuando hay un gap > 2px (indica producto diferente)
        groups = [[row_cells[0]]]
        for i in range(1, len(row_cells)):
            gap = row_cells[i].x0 - row_cells[i-1].x1
            if gap > 2:  # Gap > 2px = producto diferente
                groups.append([row_cells[i]])
            else:
                groups[-1].append(row_cells[i])

        for group in groups:
            gx0 = min(c.x0 for c in group)
            gy0 = min(c.y0 for c in group)
            gx1 = max(c.x1 for c in group)
            gy1 = max(c.y1 for c in group)
            product_zones.append(fitz.Rect(gx0, gy0, gx1, gy1))

    for zone in product_zones:
        # Encontrar imagenes dentro de la zona
        zone_images = []
        for img_info in img_infos:
            bbox = img_info.get("bbox")
            if not bbox:
                continue
            img_rect = fitz.Rect(bbox)
            if img_rect.width < 40 or img_rect.height < 40:
                continue
            # Centroid de la imagen dentro de la zona
            img_cx = (img_rect.x0 + img_rect.x1) / 2
            img_cy = (img_rect.y0 + img_rect.y1) / 2
            expanded = fitz.Rect(zone.x0 - 5, zone.y0 - 5, zone.x1 + 5, zone.y1 + 5)
            if expanded.contains(fitz.Point(img_cx, img_cy)):
                zone_images.append(img_rect)

        if not zone_images:
            continue

        # Encontrar textos dentro de la zona (centroid containment)
        expanded_zone = fitz.Rect(zone.x0 - 5, zone.y0 - 5, zone.x1 + 5, zone.y1 + 5)
        zone_texts = []
        for block in text_blocks:
            if len(block) < 5:
                continue
            txt_rect = fitz.Rect(block[:4])
            content = block[4].strip()
            if not content:
                continue
            txt_cx = (txt_rect.x0 + txt_rect.x1) / 2
            txt_cy = (txt_rect.y0 + txt_rect.y1) / 2
            if expanded_zone.contains(fitz.Point(txt_cx, txt_cy)):
                if not is_noise_text(content):
                    zone_texts.append(content)

        associated_text = "\n".join(zone_texts)

        # Tomar la imagen mas grande de la zona como la imagen del producto
        best_img = max(zone_images, key=lambda r: r.width * r.height)

        try:
            pix = page.get_pixmap(clip=best_img, matrix=fitz.Matrix(3, 3))
            raw_bytes = pix.tobytes("png")
        except Exception:
            continue

        h = img_hash(raw_bytes)
        if h in seen_hashes:
            continue
        seen_hashes.add(h)

        pil_img = Image.open(BytesIO(raw_bytes)).convert("RGB")
        pil_img = auto_crop_whitespace(pil_img)

        if pil_img.width < 80 or pil_img.height < 80:
            continue

        if is_logo_or_icon(pil_img, associated_text):
            continue

        buf = BytesIO()
        pil_img.save(buf, format="PNG", optimize=True)
        png_bytes = buf.getvalue()

        products.append({
            "nombre": "",
            "descripcion": associated_text[:500],
            "png_bytes": png_bytes,
            "page": page.number + 1,
            "text_raw": associated_text,
            "method": "CELL",
        })

    return products


# ================================================================
# ESTRATEGIA 2: CLUSTERING GEOMETRICO (LIBRE)
# ================================================================

def extract_with_clustering(page: fitz.Page) -> list:
    """
    Para paginas sin tabla: agrupa imagenes y textos por proximidad geometrica.
    Usa bandas horizontales basadas en la posicion Y de las imagenes.
    """
    img_infos = page.get_image_info(hashes=False)
    text_blocks = page.get_text("blocks")
    page_w = page.rect.width
    page_h = page.rect.height

    # Recolectar imagenes validas
    valid_images = []
    for img_info in img_infos:
        bbox = img_info.get("bbox")
        if not bbox:
            continue
        rect = fitz.Rect(bbox)
        if rect.width < 60 or rect.height < 60:
            continue
        # Ignorar imagenes que cubren > 85% de la pagina (fondos)
        if (rect.width * rect.height) > (page_w * page_h * 0.85):
            continue
        valid_images.append(rect)

    if not valid_images:
        return []

    # Recolectar textos validos
    valid_texts = []
    for block in text_blocks:
        if len(block) < 5:
            continue
        content = block[4].strip()
        if not content or is_noise_text(content):
            continue
        valid_texts.append({
            "rect": fitz.Rect(block[:4]),
            "content": content,
            "assigned": False
        })

    # Ordenar imagenes de arriba a abajo, izquierda a derecha
    valid_images.sort(key=lambda r: (r.y0, r.x0))

    products = []
    seen_hashes = set()

    for img_rect in valid_images:
        # Para cada imagen, buscar textos que le pertenezcan
        # Criterio: el texto debe estar dentro de una "zona de influencia" de la imagen
        # La zona incluye: misma fila Y, o directamente arriba/abajo
        # con preferencia horizontal (texto a la izquierda o derecha de la imagen)

        img_cx = (img_rect.x0 + img_rect.x1) / 2
        img_cy = (img_rect.y0 + img_rect.y1) / 2
        img_h = img_rect.height
        img_w = img_rect.width

        # Zona de influencia: expandir la imagen en todas direcciones
        zone_margin_y = max(img_h * 0.6, 40)
        zone_margin_x = max(img_w * 0.8, 60)

        zone = fitz.Rect(
            img_rect.x0 - zone_margin_x,
            img_rect.y0 - zone_margin_y,
            img_rect.x1 + zone_margin_x,
            img_rect.y1 + zone_margin_y
        )

        # Buscar textos en la zona, puntuados por proximidad
        scored_texts = []
        for txt in valid_texts:
            if txt["assigned"]:
                continue
            tr = txt["rect"]
            overlap = rect_overlap(zone, tr)
            if overlap < 0.3:
                continue

            # Puntuacion por proximidad
            txt_cy = (tr.y0 + tr.y1) / 2
            txt_cx = (tr.x0 + tr.x1) / 2

            # Distancia vertical normalizada
            v_dist = abs(txt_cy - img_cy) / max(1, page_h)
            # Distancia horizontal normalizada
            h_dist = abs(txt_cx - img_cx) / max(1, page_w)

            # Menor distancia = mayor score
            score = 1.0 - (v_dist * 0.6 + h_dist * 0.4)

            # Bonus: texto directamente adyacente (izq/der/arriba/abajo)
            if tr.y0 >= img_rect.y0 and tr.y1 <= img_rect.y1:
                score += 0.3  # Mismo rango Y = probablemente pertenece

            scored_texts.append((score, txt))

        # Tomar los mejores textos
        scored_texts.sort(key=lambda x: x[0], reverse=True)
        associated = []
        for score, txt in scored_texts[:5]:
            if score > 0.3:
                associated.append(txt["content"])
                txt["assigned"] = True

        associated_text = "\n".join(associated)

        # Renderizar imagen
        try:
            pix = page.get_pixmap(clip=img_rect, matrix=fitz.Matrix(3, 3))
            raw_bytes = pix.tobytes("png")
        except Exception:
            continue

        h = img_hash(raw_bytes)
        if h in seen_hashes:
            continue
        seen_hashes.add(h)

        pil_img = Image.open(BytesIO(raw_bytes)).convert("RGB")
        pil_img = auto_crop_whitespace(pil_img)

        if pil_img.width < 80 or pil_img.height < 80:
            continue

        if is_logo_or_icon(pil_img, associated_text):
            continue

        buf = BytesIO()
        pil_img.save(buf, format="PNG", optimize=True)
        png_bytes = buf.getvalue()

        products.append({
            "nombre": "",
            "descripcion": associated_text[:500],
            "png_bytes": png_bytes,
            "page": page.number + 1,
            "text_raw": associated_text,
            "method": "CLUSTER",
        })

    return products


# ================================================================
# MOTOR PRINCIPAL: AUTO-SELECCION DE ESTRATEGIA
# ================================================================

def extract_page_products(doc, page_num: int) -> list:
    """
    Extrae productos de una pagina. Automaticamente elige la estrategia:
    - Si detecta celdas de tabla -> CELL (preciso al 100%)
    - Si no hay tabla -> CLUSTER (geometrico inteligente)
    """
    page = doc[page_num]

    # Intentar detectar celdas de tabla
    cells = detect_table_cells(page)

    if cells and len(cells) >= 2:
        products = extract_with_cells(page, cells)
        if products:
            for p in products:
                p["method"] = "CELL"
            return products

    # Fallback: clustering geometrico
    products = extract_with_clustering(page)
    for p in products:
        p["method"] = "CLUSTER"
    return products


# ================================================================
# EXTRACCION DE NOMBRE
# ================================================================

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


# ================================================================
# GROQ REFINAMIENTO (por lotes para ahorrar tokens)
# ================================================================

def refine_batch_with_groq(products: list) -> list:
    """Refina nombres y descripciones de un lote de productos con Groq."""
    if not groq_client or not products:
        return products

    input_data = []
    for i, p in enumerate(products):
        input_data.append({
            "idx": i,
            "raw_text": (p.get("text_raw") or "")[:800],
        })

    prompt = f"""Eres un asistente que estructura datos de catalogo de productos.
A continuacion tienes un arreglo JSON con textos crudos de productos.

{json.dumps(input_data, ensure_ascii=False)}

Para CADA producto, extrae:
- "nombre": nombre corto y claro del producto
- "descripcion": descripcion breve con especificaciones. SIN PRECIOS.

Responde SOLO con un arreglo JSON:
[{{"idx": 0, "nombre": "...", "descripcion": "..."}}, ...]"""

    try:
        completion = groq_client.chat.completions.create(
            model="llama-3.1-8b-instant",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
            max_tokens=2048,
        )
        raw = completion.choices[0].message.content.strip()
        start = raw.find('[')
        end = raw.rfind(']')
        if start != -1 and end != -1 and end > start:
            data = json.loads(raw[start:end+1])
            for item in data:
                idx = item.get("idx")
                if idx is not None and 0 <= idx < len(products):
                    if item.get("nombre"):
                        products[idx]["nombre"] = item["nombre"]
                    if item.get("descripcion"):
                        products[idx]["descripcion"] = item["descripcion"]
    except Exception as e:
        print(f"      [WARN] Groq batch: {e}", flush=True)

    return products


# ================================================================
# SUPABASE
# ================================================================

def clean_segment(segment_code: str):
    print(f"[CLEAN] Limpiando segmento '{segment_code}'...", flush=True)
    try:
        existing = supabase.table(TABLE).select("id, imagen_url").eq("segmento_codigo", segment_code).execute()
        rows = getattr(existing, "data", []) or []
        if rows:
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
                    except Exception:
                        pass
            supabase.table(TABLE).delete().eq("segmento_codigo", segment_code).execute()
            print(f"   [OK] {len(rows)} productos anteriores eliminados", flush=True)
        else:
            print("   [OK] Segmento limpio (sin datos previos)", flush=True)
    except Exception as e:
        print(f"   [WARN] Error limpiando segmento: {e}", flush=True)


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
        print(f"      [ERR] Upload: {e}", flush=True)
        return False


# ================================================================
# PIPELINE PRINCIPAL
# ================================================================

def run_pipeline(pdf_path: str, segment_code: str, segment_name: str):
    pdf_name = os.path.basename(pdf_path)
    brand = infer_brand(pdf_name)

    print("=" * 60, flush=True)
    print(f"[EXTRACT] {pdf_name}", flush=True)
    print(f"   Segmento: {segment_code}", flush=True)
    print(f"   Marca: {brand}", flush=True)
    print(f"   Groq: {'SI' if groq_client else 'NO'}", flush=True)
    print(f"   Motor: v2 (Celdas + Clustering)", flush=True)
    print("=" * 60, flush=True)

    # Registrar segmento
    try:
        existing = supabase.table("catalogo_segmentos").select("id").eq("codigo", segment_code).limit(1).execute()
        seg_data = getattr(existing, "data", []) or []
        payload = {"codigo": segment_code, "nombre": segment_name, "descripcion": f"Catalogo: {pdf_name}"}
        if seg_data:
            supabase.table("catalogo_segmentos").update(payload).eq("id", seg_data[0]["id"]).execute()
        else:
            supabase.table("catalogo_segmentos").insert(payload).execute()
        print(f"[OK] Segmento registrado: {segment_code}", flush=True)
    except Exception as e:
        print(f"[WARN] Segmento (no critico): {e}", flush=True)

    # Limpiar datos previos del segmento
    clean_segment(segment_code)

    # Abrir PDF
    try:
        doc = fitz.open(pdf_path)
    except Exception as e:
        print(f"[ERR] No se pudo abrir el PDF: {e}", flush=True)
        sys.exit(1)

    total_pages = len(doc)
    print(f"[INFO] Paginas: {total_pages}", flush=True)

    total_uploaded = 0
    total_skipped = 0
    global_hashes = set()
    groq_batch = []  # Acumular para refinar en lotes

    cell_count = 0
    cluster_count = 0

    for page_num in range(total_pages):
        products = extract_page_products(doc, page_num)

        if not products:
            continue

        method = products[0].get("method", "?")
        print(f"\n[PAGE {page_num+1}] {len(products)} productos ({method})", flush=True)

        for prod in products:
            # Deduplicar globalmente
            h = img_hash(prod["png_bytes"])
            if h in global_hashes:
                total_skipped += 1
                continue
            global_hashes.add(h)

            nombre_raw = extract_name_from_text(prod.get("text_raw", ""))
            text = prod.get("text_raw", "")
            categoria = infer_category(text + " " + nombre_raw)

            # Extraer modelo
            model_match = re.search(r'\b[A-Z]{1,4}-[A-Z0-9\-]{2,}\b', (text or "").upper())
            modelo = model_match.group(0) if model_match else ""

            nombre = nombre_raw or f"Producto P{prod['page']}"
            descripcion = prod.get("descripcion", "")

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
                m = prod.get("method", "?")
                if m == "CELL":
                    cell_count += 1
                else:
                    cluster_count += 1
                print(f"   [OK] [{total_uploaded}] {nombre[:50]} ({categoria}) [{m}]", flush=True)

            time.sleep(0.15)

    doc.close()

    print(f"\n{'=' * 60}", flush=True)
    print(f"[DONE] {pdf_name}", flush=True)
    print(f"   Subidos: {total_uploaded}", flush=True)
    print(f"   Duplicados omitidos: {total_skipped}", flush=True)
    print(f"   Metodo CELL (tabla): {cell_count}", flush=True)
    print(f"   Metodo CLUSTER (libre): {cluster_count}", flush=True)
    print(f"{'=' * 60}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Extraccion de productos de un PDF (v2)")
    parser.add_argument("--pdf", required=True, help="Ruta al archivo PDF")
    parser.add_argument("--segmento", required=True, help="Codigo del segmento")
    parser.add_argument("--segmento-nombre", default="", help="Nombre del segmento")
    args = parser.parse_args()

    run_pipeline(args.pdf, args.segmento, args.segmento_nombre or args.segmento)
