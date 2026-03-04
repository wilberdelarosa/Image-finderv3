import os
import sys
import json
import base64
from io import BytesIO
from typing import Any

import numpy as np
import cv2
from PIL import Image
from dotenv import load_dotenv
import fitz  # PyMuPDF
from supabase import create_client, Client
from google import genai
from google.genai import types

# Cargar variables de entorno del archivo .env original
env_path = r"c:\Users\wilbe\Downloads\image finder\catalogo a buscar imagenes\.env"
print(f"Cargando configuración desde: {env_path}")
load_dotenv(dotenv_path=env_path)

SUPABASE_URL = os.environ.get("SUPABASE_PROJECT_REF")
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")

if SUPABASE_URL and not SUPABASE_URL.startswith("http"):
    SUPABASE_URL = f"https://{SUPABASE_URL}.supabase.co"

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
# Configuraciones por defecto si no están en el .env
SUPABASE_BUCKET = os.environ.get("SUPABASE_BUCKET", "catalogo-imagenes")
SUPABASE_TABLE = os.environ.get("SUPABASE_TABLE", "productos")

if not SUPABASE_URL or not SUPABASE_KEY:
    print("❌ Error: SUPABASE_PROJECT_REF o SUPABASE_SERVICE_ROLE_KEY no encontrados en el archivo .env")
    sys.exit(1)

if not GEMINI_API_KEY:
    print("\n" + "="*80)
    print("❌ ERROR CRITICO: GEMINI_API_KEY NO ENCONTRADO EN .env")
    print("="*80)
    print("Para que la IA pueda recortar las fotos del PDF automáticamente necesitamos la API de Google Gemini.")
    print("1. Ve a: https://aistudio.google.com/app/apikey y crea una API KEY gratuita.")
    print(f"2. Abre el archivo: {env_path}")
    print("3. Añade esta nueva línea al final del archivo: GEMINI_API_KEY=tu_clave_aqui")
    print("4. Vuelve a ejecutar este script.")
    print("="*80 + "\n")
    sys.exit(1)

# Inicializar clientes
supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
ai_client = genai.Client(api_key=GEMINI_API_KEY)


def clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, value))


def normalized_bbox_to_pixels(bbox: dict[str, Any], width: int, height: int) -> tuple[int, int, int, int]:
    ymin = bbox.get('ymin', 0)
    xmin = bbox.get('xmin', 0)
    ymax = bbox.get('ymax', 1000)
    xmax = bbox.get('xmax', 1000)

    pixel_ymin = clamp(int((float(ymin) / 1000.0) * height), 0, height)
    pixel_xmin = clamp(int((float(xmin) / 1000.0) * width), 0, width)
    pixel_ymax = clamp(int((float(ymax) / 1000.0) * height), 0, height)
    pixel_xmax = clamp(int((float(xmax) / 1000.0) * width), 0, width)
    return pixel_xmin, pixel_ymin, pixel_xmax, pixel_ymax


def get_pdf_image_candidates(page: fitz.Page, pixel_width: int, pixel_height: int) -> list[tuple[int, int, int, int]]:
    """Devuelve bbox en píxeles de imágenes reales embebidas en la página PDF."""
    candidates: list[tuple[int, int, int, int]] = []
    page_rect = page.rect
    scale_x = pixel_width / page_rect.width
    scale_y = pixel_height / page_rect.height

    for image in page.get_images(full=True):
        xref = image[0]
        rects = page.get_image_rects(xref)
        for rect in rects:
            x1 = clamp(int(rect.x0 * scale_x), 0, pixel_width)
            y1 = clamp(int(rect.y0 * scale_y), 0, pixel_height)
            x2 = clamp(int(rect.x1 * scale_x), 0, pixel_width)
            y2 = clamp(int(rect.y1 * scale_y), 0, pixel_height)
            w = x2 - x1
            h = y2 - y1
            if w < 40 or h < 40:
                continue
            candidates.append((x1, y1, x2, y2))

    return candidates


def bbox_center(bbox: tuple[int, int, int, int]) -> tuple[float, float]:
    x1, y1, x2, y2 = bbox
    return (x1 + x2) / 2.0, (y1 + y2) / 2.0


def bbox_iou(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    inter_x1 = max(ax1, bx1)
    inter_y1 = max(ay1, by1)
    inter_x2 = min(ax2, bx2)
    inter_y2 = min(ay2, by2)
    if inter_x2 <= inter_x1 or inter_y2 <= inter_y1:
        return 0.0
    inter = (inter_x2 - inter_x1) * (inter_y2 - inter_y1)
    a_area = max(1, (ax2 - ax1) * (ay2 - ay1))
    b_area = max(1, (bx2 - bx1) * (by2 - by1))
    return inter / float(a_area + b_area - inter)


def snap_bbox_to_pdf_image(
    predicted_bbox: tuple[int, int, int, int],
    candidates: list[tuple[int, int, int, int]],
    width: int,
    height: int,
) -> tuple[int, int, int, int]:
    """Ajusta la bbox de Gemini al rectángulo real de imagen más cercano del PDF."""
    if not candidates:
        return predicted_bbox

    px, py = bbox_center(predicted_bbox)
    diagonal = max(1.0, (width ** 2 + height ** 2) ** 0.5)

    best_bbox = predicted_bbox
    best_score = -9999.0
    for candidate in candidates:
        cx, cy = bbox_center(candidate)
        dist = ((px - cx) ** 2 + (py - cy) ** 2) ** 0.5 / diagonal
        iou = bbox_iou(predicted_bbox, candidate)
        area_pred = max(1, (predicted_bbox[2] - predicted_bbox[0]) * (predicted_bbox[3] - predicted_bbox[1]))
        area_cand = max(1, (candidate[2] - candidate[0]) * (candidate[3] - candidate[1]))
        area_ratio = min(area_pred, area_cand) / max(area_pred, area_cand)
        score = (iou * 2.2) + (area_ratio * 0.8) - (dist * 1.2)
        if score > best_score:
            best_score = score
            best_bbox = candidate

    # Solo aceptar el snap si no es claramente una asociación errónea.
    if best_score < -0.25:
        return predicted_bbox
    return best_bbox


def refine_bbox_with_cv(
    image: Image.Image,
    bbox: tuple[int, int, int, int],
    margin_ratio: float = 0.08,
) -> tuple[int, int, int, int]:
    """Refina el recorte buscando el contorno principal dentro de una región ampliada."""
    width, height = image.size
    x1, y1, x2, y2 = bbox
    bw = max(1, x2 - x1)
    bh = max(1, y2 - y1)

    mx = int(bw * margin_ratio)
    my = int(bh * margin_ratio)
    ex1 = clamp(x1 - mx, 0, width)
    ey1 = clamp(y1 - my, 0, height)
    ex2 = clamp(x2 + mx, 0, width)
    ey2 = clamp(y2 + my, 0, height)

    if ex2 <= ex1 or ey2 <= ey1:
        return bbox

    roi = image.crop((ex1, ey1, ex2, ey2))
    roi_np = np.array(roi)
    if roi_np.size == 0:
        return bbox

    gray = cv2.cvtColor(roi_np, cv2.COLOR_RGB2GRAY)
    non_white = gray < 245
    edges = cv2.Canny(gray, 40, 130)
    mask = np.logical_or(non_white, edges > 0).astype(np.uint8) * 255
    kernel = np.ones((5, 5), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=2)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel, iterations=1)

    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return bbox

    contour = max(contours, key=cv2.contourArea)
    area = cv2.contourArea(contour)
    region_area = max(1, (ex2 - ex1) * (ey2 - ey1))
    if area / region_area < 0.03:
        return bbox

    rx, ry, rw, rh = cv2.boundingRect(contour)
    if rw < 40 or rh < 40:
        return bbox

    pad = 6
    final_x1 = clamp(ex1 + rx - pad, 0, width)
    final_y1 = clamp(ey1 + ry - pad, 0, height)
    final_x2 = clamp(ex1 + rx + rw + pad, 0, width)
    final_y2 = clamp(ey1 + ry + rh + pad, 0, height)

    fw = final_x2 - final_x1
    fh = final_y2 - final_y1
    if fw <= 0 or fh <= 0:
        return bbox

    # Protección contra "tiras" muy delgadas.
    aspect = fw / float(fh)
    if aspect < 0.10 and bw > 120:
        return bbox

    return final_x1, final_y1, final_x2, final_y2

def extract_products_from_page(page_image: Image.Image) -> list:
    """Usa Gemini para identificar productos y sus cajas delimitadoras (bounding boxes) en una página del catálogo."""
    buffered = BytesIO()
    page_image.save(buffered, format="JPEG")
    image_bytes = buffered.getvalue()

    prompt = """
    Analiza esta página de un catálogo de productos físico.
    Extrae todos los productos visibles. Para cada uno, proporciona:
    - nombre: El nombre o título del producto.
    - descripcion: La descripción o características relevantes (si las hay).
    - ymin, xmin, ymax, xmax: Las coordenadas (bounding box) de la FOTO del producto en sí relativas a la imagen total.
      IMPORTANTE: Las coordenadas deben ser valores numéricos (enteros) entre 0 y 1000.
      Donde (0,0) es la esquina superior izquierda y (1000, 1000) la esquina inferior derecha.

    Responde ESTRICTAMENTE con un array JSON válido sin texto adicional ni bloques de código markdown, sólo el JSON plain text. Ejemplo:
    [
      {
        "nombre": "Licuadora Premier",
        "descripcion": "800W con vaso de vidrio",
        "ymin": 100, "xmin": 50, "ymax": 300, "xmax": 200
      }
    ]
    """
    try:
        response = ai_client.models.generate_content(
            model='gemini-2.5-flash',
            contents=[prompt, types.Part.from_bytes(data=image_bytes, mime_type='image/jpeg')],
        )
        
        # Limpiar la respuesta para asegurar JSON válido
        text = response.text.strip()
        if text.startswith("```json"):
            text = text[7:]
        if text.startswith("```"):
            text = text[3:]
        if text.endswith("```"):
            text = text[:-3]
            
        data = json.loads(text.strip())
        return data
    except Exception as e:
        print(f"Error parseando con Gemini: {e}")
        # Intentar debuggear la salida pura si falla el JSON
        try:
           print(f"Respuesta bruta que falló: {response.text}")
        except:
           pass
        return []

def process_pdf(pdf_path: str, max_pages_to_process: int = None):
    print(f"📄 Abriendo PDF: {pdf_path}")
    doc = fitz.open(pdf_path)
    total_pages = len(doc)
    print(f"✅ PDF abierto. Total páginas: {total_pages}")
    
    pages_to_run = total_pages if max_pages_to_process is None else min(total_pages, max_pages_to_process)
    
    for i in range(pages_to_run):
        print(f"\n⏳ Procesando página {i+1} de {pages_to_run}...")
        page = doc[i]
        pix = page.get_pixmap(dpi=220) # resolución mayor para recortes más precisos
        
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        width, height = img.size
        image_candidates = get_pdf_image_candidates(page, width, height)
        print(f"🧭 Candidatos de imagen embebida detectados: {len(image_candidates)}")
        
        products = extract_products_from_page(img)
        print(f"🔍 Gemini encontró {len(products)} productos en la página {i+1}.")
        
        for p in products:
            nombre = p.get('nombre', 'Producto Sin Nombre').strip()
            descripcion = p.get('descripcion', '').strip()
            
            # Evitar productos sin nombre
            if not nombre: continue 
            
            predicted_bbox = normalized_bbox_to_pixels(p, width, height)
            snapped_bbox = snap_bbox_to_pdf_image(predicted_bbox, image_candidates, width, height)
            final_bbox = refine_bbox_with_cv(img, snapped_bbox)
            pixel_xmin, pixel_ymin, pixel_xmax, pixel_ymax = final_bbox
            
            # Evitar recortes inválidos
            if pixel_ymax <= pixel_ymin or pixel_xmax <= pixel_xmin:
                 print(f"   ⚠️ Coordenadas inválidas para '{nombre}'. Saltando recorte.")
                 continue
            crop_w = pixel_xmax - pixel_xmin
            crop_h = pixel_ymax - pixel_ymin
            if crop_w < 60 or crop_h < 60:
                print(f"   ⚠️ Recorte muy pequeño para '{nombre}' ({crop_w}x{crop_h}). Saltando.")
                continue
                 
            # Recortar imagen
            product_img = img.crop((pixel_xmin, pixel_ymin, pixel_xmax, pixel_ymax))
            
            # Guardar a bytes
            img_byte_arr = BytesIO()
            product_img.save(img_byte_arr, format='JPEG', quality=85)
            img_bytes = img_byte_arr.getvalue()
            
            # Upload a Supabase Storage
            safe_name = "".join([c if c.isalnum() else "_" for c in nombre])[:30]
            filename = f"pagina_{i+1}_{safe_name}.jpg"
            
            print(f"   ⬆️ Subiendo {filename} a Storage...")
            try:
                # Subir imagen
                res = supabase.storage.from_(SUPABASE_BUCKET).upload(
                    file=img_bytes, 
                    path=filename, 
                    file_options={"content-type": "image/jpeg", "upsert": "true"}
                )
                
                # Obtener URL pública
                public_url = supabase.storage.from_(SUPABASE_BUCKET).get_public_url(filename)
                
                # Insertar registro en BD
                print(f"   💾 Guardando '{nombre}' en la base de datos...")
                data, count = supabase.table(SUPABASE_TABLE).insert({
                    "nombre": nombre,
                    "descripcion": descripcion,
                    "imagen_url": public_url
                }).execute()
                print("   ✅ Listo.")
                
            except Exception as e:
                print(f"   ❌ Error procesando '{nombre}': {e}")
                
    print("\n🎉 Proceso completado exitosamente.")

if __name__ == "__main__":
    pdf_file = r"c:\Users\wilbe\Downloads\image finder\catalogo a buscar imagenes\900913170-CATALOGO-PREMIER.pdf"
    
    # IMPORTANTE: Configura aquí cuántas páginas probar primero. Por ejemplo: 2 para testear.
    # Si quieres procesar todo el PDF pon: max_pages_to_process=None
    process_pdf(pdf_file, max_pages_to_process=None)
