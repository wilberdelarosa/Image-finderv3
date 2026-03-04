import os
import sys
import json
import re
from io import BytesIO
from typing import Any

import numpy as np
import cv2
from PIL import Image
from dotenv import load_dotenv
import fitz  # PyMuPDF
from supabase import create_client, Client
from groq import Groq

# Cargar variables de entorno del archivo .env original
env_path = r"c:\Users\wilbe\Downloads\image finder\catalogo a buscar imagenes\.env"
print(f"Cargando configuración desde: {env_path}")
load_dotenv(dotenv_path=env_path)

SUPABASE_URL = os.environ.get("SUPABASE_PROJECT_REF")
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")

if SUPABASE_URL and not SUPABASE_URL.startswith("http"):
    SUPABASE_URL = f"https://{SUPABASE_URL}.supabase.co"

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
DISABLE_GEMINI = os.environ.get("DISABLE_GEMINI", "1").strip().lower() in {"1", "true", "yes", "on"}
# Configuraciones por defecto si no están en el .env
SUPABASE_BUCKET = os.environ.get("SUPABASE_BUCKET", "catalogo-imagenes")
SUPABASE_TABLE = os.environ.get("SUPABASE_TABLE", "productos")
SEGMENTO_CODIGO = os.environ.get("SEGMENTO_CODIGO", "general").strip().lower()
SEGMENTO_NOMBRE = os.environ.get("SEGMENTO_NOMBRE", "General").strip()
SEGMENTO_DESCRIPCION = os.environ.get("SEGMENTO_DESCRIPCION", "Segmento general de catálogo").strip()

if not SUPABASE_URL or not SUPABASE_KEY:
    print("❌ Error: SUPABASE_PROJECT_REF o SUPABASE_SERVICE_ROLE_KEY no encontrados en el archivo .env")
    sys.exit(1)

# Inicializar clientes
supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
ai_client = None
groq_client: Groq | None = None
groq_model_candidates: list[str] = []
groq_failed_models: set[str] = set()


def get_groq_model_priority() -> list[str]:
    custom = os.environ.get("GROQ_MODEL_PRIORITY", "").strip()
    if custom:
        values: list[str] = []
        for item in custom.split(","):
            cleaned = item.strip()
            if cleaned:
                values.append(cleaned)
        return values
    return [
        "llama-3.3-70b-versatile",
        "qwen/qwen3-32b",
        "openai/gpt-oss-120b",
        "openai/gpt-oss-20b",
        "llama-3.1-8b-instant",
        "meta-llama/llama-4-maverick-17b-128e-instruct",
        "meta-llama/llama-4-scout-17b-16e-instruct",
        "moonshotai/kimi-k2-instruct",
        "groq/compound-mini",
    ]


def configure_groq_models(client: Groq) -> list[str]:
    priority = get_groq_model_priority()
    try:
        models_response = client.models.list()
        available = {model.id for model in models_response.data}
        ordered = [model for model in priority if model in available]
        if ordered:
            print(f"✅ Modelos Groq habilitados para fallback: {', '.join(ordered[:6])}")
            return ordered
        print("⚠️ No coincidieron modelos prioritarios; usando lista por defecto.")
        return priority
    except Exception as model_error:
        print(f"⚠️ No se pudo listar modelos Groq, usando prioridad por defecto: {model_error}")
        return priority


if GROQ_API_KEY:
    try:
        groq_client = Groq(api_key=GROQ_API_KEY)
        print("✅ Cliente Groq inicializado (para nombres y descripciones)")
        groq_model_candidates = configure_groq_models(groq_client)
    except Exception as groq_error:
        print(f"⚠️ No se pudo inicializar Groq: {groq_error}")
        groq_client = None
        groq_model_candidates = []


def clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, value))


def normalize_whitespace(text: str) -> str:
    return " ".join((text or "").split()).strip()


MODEL_REGEX = re.compile(r"\b[A-Z]{1,4}-[A-Z0-9\-]{2,}\b")
NAME_FROM_MODEL_REGEX = re.compile(
    r"MODELO:\s*[A-Z0-9\-\(\)\s]+\s+([A-ZÁÉÍÓÚÑ0-9\"\s]{4,90}?)(?:\s+EMP:|\s+AC\d|\s+220V|\s+110V|$)",
    re.IGNORECASE,
)


def extract_model_codes(text: str) -> list[str]:
    codes: list[str] = []
    for raw in MODEL_REGEX.findall((text or "").upper()):
        cleaned = raw.strip()
        if cleaned not in codes:
            codes.append(cleaned)
    return codes


def infer_category_from_text(text: str) -> str:
    source = (text or "").upper()
    rules: list[tuple[str, list[str]]] = [
        ("televisores", ["QLED", "UHD", "TV", "TELEVISOR", "GOOGLE TV", "ANDROID TV", "SMART TV"]),
        ("refrigeracion", ["NEVERA", "CONGELADOR", "FRIGOBAR", "VITRINA"]),
        ("lavado", ["LAVADORA", "SECADORA"]),
        ("climatizacion", ["AIRE", "BTU", "INVERTER", "ACONDICIONADOR", "CALEFACTOR", "VENTILADOR"]),
        ("cocina", ["ESTUFA", "HORNO", "ARROCERA", "PIZZA", "SANDWICHERA", "TOSTADORA", "FREIDORA"]),
        ("preparacion_alimentos", ["LICUADORA", "BATIDORA", "CAFETERA", "HERVIDOR", "PLANCHA", "TETERA"]),
        ("cuidado_personal", ["AFEITADORA", "SECADOR", "SECADORA DE CABELLO"]),
    ]
    for category, keywords in rules:
        if any(keyword in source for keyword in keywords):
            return category
    return "otros"


def ensure_segment_exists() -> None:
    if SUPABASE_TABLE != "catalogo_productos_segmentados":
        return
    payload = {
        "codigo": SEGMENTO_CODIGO,
        "nombre": SEGMENTO_NOMBRE,
        "descripcion": SEGMENTO_DESCRIPCION,
    }
    try:
        existing = supabase.table("catalogo_segmentos").select("id").eq("codigo", SEGMENTO_CODIGO).limit(1).execute()
        data = getattr(existing, "data", None) or []
        if data:
            row_id = data[0].get("id")
            supabase.table("catalogo_segmentos").update(payload).eq("id", row_id).execute()
        else:
            supabase.table("catalogo_segmentos").insert(payload).execute()
        print(f"✅ Segmento activo: {SEGMENTO_CODIGO}")
    except Exception as segment_error:
        print(f"⚠️ No se pudo registrar segmento '{SEGMENTO_CODIGO}': {segment_error}")


def title_from_text_fallback(text: str, current_name: str) -> str:
    inferred = infer_name_from_text(text)
    if inferred:
        return inferred

    upper = (text or "").upper()
    candidates = [
        "ABANICO DE PEDESTAL",
        "HERVIDOR ELECTRICO",
        "HERVIDOR ELÉCTRICO",
        "FREIDORA SIN ACEITE",
        "CAFETERA",
        "HORNO",
        "LICUADORA",
        "PLANCHA",
        "BATIDORA",
        "ARROCERA",
        "ESTUFA",
        "TELEVISOR",
    ]
    for item in candidates:
        if item in upper:
            return item.title().replace("Electrico", "Eléctrico")
    clean_current = normalize_whitespace(current_name).strip('"').strip("'")
    if clean_current:
        return clean_current[:120]
    return "Producto"


def infer_name_from_text(text: str) -> str:
    clean = normalize_whitespace(text)
    if not clean:
        return ""

    match = NAME_FROM_MODEL_REGEX.search(clean.upper())
    if match:
        candidate = normalize_whitespace(match.group(1)).strip('"').strip("'")
        if candidate:
            return candidate.title()

    # Fallback: tomar palabras clave después de "MODELO".
    upper = clean.upper()
    if "MODELO:" in upper:
        after = upper.split("MODELO:", 1)[1]
        tokens = normalize_whitespace(after).split()
        filtered: list[str] = []
        for token in tokens:
            if token.startswith("AB-") or token.startswith("NV-") or token.startswith("CG-") or token.startswith("LAV-"):
                continue
            if token in {"EMP:", "CTN", "PESO:", "CUBICAJE", "CAJA:", "AC220V/50HZ", "220V/50-60HZ"}:
                break
            filtered.append(token)
            if len(filtered) >= 6:
                break
        if filtered:
            return " ".join(filtered).title()

    return ""


def clean_ai_fields(nombre: str, descripcion: str, product_text: str) -> tuple[str, str]:
    final_name = normalize_whitespace(nombre).strip('"').strip("'")
    final_desc = normalize_whitespace(descripcion).strip('"').strip("'")
    text = normalize_whitespace(product_text)

    if not final_name or final_name.lower().startswith("producto "):
        final_name = title_from_text_fallback(text, "")
    else:
        final_name = title_from_text_fallback(text, final_name)

    models = extract_model_codes(text)
    if models:
        model_prefix = f"Modelo: {models[0]}"
        if final_desc:
            if models[0] not in final_desc.upper():
                final_desc = f"{model_prefix}. {final_desc}"
        else:
            final_desc = text[:500] if text else model_prefix

    if not final_desc:
        final_desc = text[:500] if text else "Sin descripción"

    return final_name[:180], final_desc[:1200]


def should_skip_non_product_content(nombre: str, descripcion: str, product_text: str) -> bool:
    text = normalize_whitespace(f"{nombre} {descripcion} {product_text}").upper()
    if not text:
        return True

    block_tokens = [
        "CATÁLOGO",
        "CATALOGO",
        "DISTRIBUCIONES DIVERSAS",
        "GOLD PREMIUM",
        "FRIGIDAIRE",
        "PORTADA",
        "INDICE",
        "ÍNDICE",
    ]

    if any(token in text for token in block_tokens):
        has_model = len(extract_model_codes(text)) > 0
        has_product_keyword = any(
            keyword in text
            for keyword in [
                "TV", "QLED", "NEVERA", "CONGELADOR", "LAVADORA", "AIRE",
                "VENTILADOR", "ESTUFA", "HORNO", "LICUADORA", "CAFETERA",
                "BATIDORA", "FREIDORA", "TOSTADORA", "ARROCERA",
            ]
        )
        if not has_model and not has_product_keyword:
            return True

    if text in {"PRODUCTO", "PRODUCTO 1", "PRODUCTO 2"}:
        return True

    return False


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


def get_text_blocks_in_pixels(page: fitz.Page, pixel_width: int, pixel_height: int) -> list[dict[str, Any]]:
    """Obtiene bloques de texto del PDF convertidos a coordenadas de píxeles de la imagen renderizada."""
    page_rect = page.rect
    scale_x = pixel_width / page_rect.width
    scale_y = pixel_height / page_rect.height

    blocks: list[dict[str, Any]] = []
    for block in page.get_text("blocks"):
        if len(block) < 5:
            continue
        x0, y0, x1, y1, text = block[:5]
        clean = normalize_whitespace(text)
        if not clean:
            continue
        bx1 = clamp(int(x0 * scale_x), 0, pixel_width)
        by1 = clamp(int(y0 * scale_y), 0, pixel_height)
        bx2 = clamp(int(x1 * scale_x), 0, pixel_width)
        by2 = clamp(int(y1 * scale_y), 0, pixel_height)
        if bx2 <= bx1 or by2 <= by1:
            continue
        blocks.append({"bbox": (bx1, by1, bx2, by2), "text": clean})
    return blocks


def score_text_block_for_image(
    image_bbox: tuple[int, int, int, int],
    block_bbox: tuple[int, int, int, int],
    page_width: int,
    page_height: int,
) -> float:
    ix1, iy1, ix2, iy2 = image_bbox
    bx1, by1, bx2, by2 = block_bbox

    iw = max(1, ix2 - ix1)
    bw = max(1, bx2 - bx1)
    inter_w = max(0, min(ix2, bx2) - max(ix1, bx1))
    overlap_ratio = inter_w / float(min(iw, bw))

    i_cx = (ix1 + ix2) / 2.0
    b_cx = (bx1 + bx2) / 2.0
    h_center_dist = abs(i_cx - b_cx) / max(1.0, float(page_width))

    if by1 >= iy2:
        v_gap = (by1 - iy2) / max(1.0, float(page_height))
    elif iy1 >= by2:
        v_gap = (iy1 - by2) / max(1.0, float(page_height))
    else:
        v_gap = 0.0

    block_is_below = by1 >= iy2
    block_overlaps_vertical = not (by1 >= iy2 or by2 <= iy1)

    score = (overlap_ratio * 3.2) - (h_center_dist * 1.5) - (v_gap * 2.0)
    if block_is_below and v_gap < 0.18:
        score += 1.2
    if block_overlaps_vertical:
        score += 0.6
    return score


def extract_text_for_image(
    image_bbox: tuple[int, int, int, int],
    text_blocks: list[dict[str, Any]],
    page_width: int,
    page_height: int,
    max_blocks: int = 8,
) -> str:
    scored: list[tuple[float, str]] = []
    for block in text_blocks:
        block_bbox = block["bbox"]
        score = score_text_block_for_image(image_bbox, block_bbox, page_width, page_height)
        if score < -0.2:
            continue
        scored.append((score, block["text"]))

    if not scored:
        return ""

    scored.sort(key=lambda item: item[0], reverse=True)
    selected = [text for _, text in scored[:max_blocks]]

    noise_tokens = ["catalogo de productos", "página", "pagina", "fecha:", "hora:"]

    unique_lines: list[str] = []
    seen = set()
    for line in selected:
        lower_line = line.lower()
        if any(token in lower_line for token in noise_tokens):
            continue
        key = line.lower()
        if key in seen:
            continue
        seen.add(key)
        unique_lines.append(line)
    return "\n".join(unique_lines)[:3000]


def describe_product_with_groq(
    product_text: str,
    nombre_inicial: str,
    descripcion_inicial: str,
) -> tuple[str, str]:
    """Usa Groq (texto) para extraer nombre/descripcion desde el texto asociado al producto.

    Si GROQ no está disponible o algo falla, devuelve los valores iniciales.
    """
    global groq_client, groq_model_candidates, groq_failed_models
    text = normalize_whitespace(product_text)
    if not text:
        return nombre_inicial, descripcion_inicial

    if groq_client is None:
        first = text.split(".")[0].strip()
        if first and len(first) <= 80:
            return first, text[:400]
        return nombre_inicial, descripcion_inicial

    try:
        prompt = (
            "Eres un asistente que estructura texto de catálogo en español.\n"
            "Recibirás texto que corresponde a UN producto (nombre, modelo, datos técnicos).\n\n"
            "OBJETIVO:\n"
            "- Detecta el nombre más representativo del producto para 'nombre'.\n"
            "- Construye una descripción breve y útil para 'descripcion'.\n"
            "- NO inventes datos que no estén en el texto visible.\n"
            "- Si hay modelo/capacidad/voltaje, inclúyelos en la descripción.\n\n"
            "TEXTO DEL PRODUCTO:\n"
            f"\"\"\"{text[:2800]}\"\"\"\n\n"
            "Responde SOLO con un JSON de un objeto con esta forma, sin texto extra:\n"
            "{\n"
            "  \"nombre\": \"Nombre corto del producto\",\n"
            "  \"descripcion\": \"Descripción breve basada solo en el texto\"\n"
            "}"
        )

        candidates = [m for m in groq_model_candidates if m not in groq_failed_models]
        if not candidates:
            candidates = get_groq_model_priority()

        completion = None
        last_error: Exception | None = None
        used_model = ""
        for model_name in candidates[:5]:
            try:
                completion = groq_client.chat.completions.create(
                    model=model_name,
                    messages=[
                        {
                            "role": "user",
                            "content": prompt,
                        }
                    ],
                    temperature=0.1,
                )
                used_model = model_name
                break
            except Exception as model_error:
                last_error = model_error
                groq_failed_models.add(model_name)
                print(f"   ⚠️ Groq modelo '{model_name}' falló, probando otro...")
                continue

        if completion is None:
            if last_error:
                raise last_error
            return nombre_inicial, descripcion_inicial

        content = completion.choices[0].message.content
        if isinstance(content, str):
            raw = content.strip()
        elif isinstance(content, list):
            text_parts: list[str] = []
            for part in content:
                if isinstance(part, dict):
                    value = part.get("text")
                    if isinstance(value, str) and value.strip():
                        text_parts.append(value.strip())
                else:
                    value = getattr(part, "text", None)
                    if isinstance(value, str) and value.strip():
                        text_parts.append(value.strip())
            raw = "\n".join(text_parts).strip()
        else:
            raw = str(content).strip()

        if not raw:
            return nombre_inicial, descripcion_inicial

        if raw.startswith("```json"):
            raw = raw[7:]
        if raw.startswith("```"):
            raw = raw[3:]
        if raw.endswith("```"):
            raw = raw[:-3]

        data = json.loads(raw.strip())
        nombre = (data.get("nombre") or nombre_inicial).strip()
        descripcion = (data.get("descripcion") or descripcion_inicial).strip()

        # Asegurar que no queden vacíos
        if not nombre:
            nombre = nombre_inicial
        if not descripcion:
            descripcion = descripcion_inicial
        if used_model:
            print(f"   🤖 Groq ({used_model}): ✅ '{nombre}'")
        return nombre, descripcion
    except Exception as e:
        print(f"   ⚠️ Groq falló al describir producto, usando valores iniciales: {e}")
        return nombre_inicial, descripcion_inicial

def extract_products_from_page(page_image: Image.Image) -> list:
    """Gemini está desactivado: usamos detección por imágenes embebidas del PDF."""
    if DISABLE_GEMINI:
        print("   ♊ Gemini desactivado por configuración. Se usará fallback embebido.")
        return []
    print("   ♊ Gemini no disponible en este flujo. Se usará fallback embebido.")
    return []


def build_products_from_image_candidates(candidates: list[tuple[int, int, int, int]]) -> list[dict[str, Any]]:
    """Fallback: crea productos base desde las imágenes embebidas detectadas en el PDF."""
    if not candidates:
        return []

    ordered = sorted(candidates, key=lambda item: (item[1], item[0]))
    products: list[dict[str, Any]] = []
    for idx, (x1, y1, x2, y2) in enumerate(ordered, start=1):
        products.append(
            {
                "nombre": f"Producto {idx}",
                "descripcion": "",
                "xmin": int((x1 / 1.0)),
                "ymin": int((y1 / 1.0)),
                "xmax": int((x2 / 1.0)),
                "ymax": int((y2 / 1.0)),
                "_is_pixel_bbox": True,
            }
        )
    return products

def process_pdf(pdf_path: str, max_pages_to_process: int = None, dry_run: bool = False):
    print("=" * 60)
    print(f"📘 PROCESAMIENTO DE CATALOGO: {os.path.basename(pdf_path)}")
    print(f"🌍 Segmento: {SEGMENTO_CODIGO} | Tabla: {SUPABASE_TABLE}")
    print(f"🤖 Groq Activo: {'SI' if groq_client else 'NO'}")
    print(f"♊ Gemini Activo: {'SI' if ai_client else 'NO'}")
    print("=" * 60)

    try:
        ensure_segment_exists()
    except Exception as e:
        print(f"⚠️ Advertencia: Falló registro de segmento: {e}")

    try:
        doc = fitz.open(pdf_path)
    except Exception as e:
        print(f"❌ Error crítico abriendo PDF: {e}")
        return

    total_pages = len(doc)
    print(f"✅ PDF abierto. Total páginas: {total_pages}")

    pages_to_run = total_pages if max_pages_to_process is None else min(total_pages, max_pages_to_process)

    for i in range(pages_to_run):
        print("\n" + "-" * 50)
        print(f"📄 PROCESANDO PÁGINA {i+1} / {pages_to_run}")
        print("-" * 50)

        page = doc[i]
        pix = page.get_pixmap(dpi=220)  # resolución mayor para recortes más precisos

        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        width, height = img.size
        
        # 1. Extracción de candidatos visuales
        image_candidates = get_pdf_image_candidates(page, width, height)
        text_blocks = get_text_blocks_in_pixels(page, width, height)
        print(f"   📊 Análisis base: {len(image_candidates)} imágenes incrustadas, {len(text_blocks)} bloques de texto")

        # 2. Inferencia visual con Gemini (o fallback)
        products = extract_products_from_page(img)
        source_type = "Gemini Vision"
        
        if not products:
            print("   ⚠️ Gemini no detectó productos válidos. Usando candidatos embebidos como fallback.")
            products = build_products_from_image_candidates(image_candidates)
            source_type = "Fallback Embebido"
        
        print(f"   🎯 Candidatos a procesar ({source_type}): {len(products)}")

        seen_text_signatures_on_page: set[str] = set()

        for idx, p in enumerate(products, start=1):
            if idx > 1:
                print(f"{' . ' * 10}") # separador ligero entre productos
            
            nombre = p.get("nombre", "Producto Sin Nombre").strip()
            descripcion = p.get("descripcion", "").strip()

            if not nombre:
                continue

            print(f"   🔹 Procesando candidato #{idx}: '{nombre[:40]}...'") 
            
            if p.get("_is_pixel_bbox"):
                predicted_bbox = (
                    clamp(int(p.get("xmin", 0)), 0, width),
                    clamp(int(p.get("ymin", 0)), 0, height),
                    clamp(int(p.get("xmax", width)), 0, width),
                    clamp(int(p.get("ymax", height)), 0, height),
                )
            else:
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

            # Asociar texto del PDF que corresponde a la imagen
            product_text = extract_text_for_image(final_bbox, text_blocks, width, height)

            # Refinar nombre y descripción usando IA sobre TEXTO (no imagen)
            nombre, descripcion = describe_product_with_groq(
                product_text=product_text,
                nombre_inicial=nombre,
                descripcion_inicial=descripcion,
            )
            nombre, descripcion = clean_ai_fields(nombre, descripcion, product_text)

            if should_skip_non_product_content(nombre, descripcion, product_text):
                print("   🚫 Contenido no-producto detectado (logo/portada). Se omite.")
                continue

            text_signature = normalize_whitespace(product_text).upper()[:260]
            if text_signature:
                if text_signature in seen_text_signatures_on_page:
                    print("   ↪️ Duplicado por texto en página, se omite.")
                    continue
                seen_text_signatures_on_page.add(text_signature)
            
            # Guardar a bytes
            img_byte_arr = BytesIO()
            product_img.save(img_byte_arr, format='JPEG', quality=85)
            img_bytes = img_byte_arr.getvalue()
            
            # Upload a Supabase Storage
            safe_name = "".join([c if c.isalnum() else "_" for c in nombre])[:30]
            filename = f"pagina_{i+1}_{idx:02d}_{safe_name}_{pixel_xmin}_{pixel_ymin}_{pixel_xmax}_{pixel_ymax}.jpg"
            categoria = infer_category_from_text(product_text)
            modelos = extract_model_codes(product_text)
            modelo_principal = modelos[0] if modelos else ""

            print(f"   🏷️ Nombre final: {nombre}")
            print(f"   📂 Categoría: {categoria}")
            if product_text:
                print(f"   📄 Texto asociado: {product_text[:140]}...")

            if dry_run:
                print(f"   🧪 DRY RUN activo, no se sube '{filename}'")
                continue
            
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
                
                # Insertar o actualizar registro en BD por imagen_url
                print(f"   💾 Guardando '{nombre}' en la base de datos...")
                existing_query = supabase.table(SUPABASE_TABLE).select("id").eq("imagen_url", public_url)
                if SUPABASE_TABLE == "catalogo_productos_segmentados":
                    existing_query = existing_query.eq("segmento_codigo", SEGMENTO_CODIGO)
                existing = existing_query.limit(1).execute()
                existing_data = getattr(existing, "data", None) or []

                if SUPABASE_TABLE == "catalogo_productos_segmentados":
                    payload = {
                        "segmento_codigo": SEGMENTO_CODIGO,
                        "categoria": categoria,
                        "nombre": nombre,
                        "descripcion": descripcion,
                        "modelo": modelo_principal,
                        "imagen_url": public_url,
                        "source_document": os.path.basename(pdf_path),
                        "source_page": i + 1,
                        "raw_text": product_text[:4000],
                    }
                else:
                    payload = {
                        "nombre": nombre,
                        "descripcion": descripcion,
                        "imagen_url": public_url,
                    }

                if existing_data:
                    row_id = existing_data[0].get("id")
                    supabase.table(SUPABASE_TABLE).update(payload).eq("id", row_id).execute()
                else:
                    supabase.table(SUPABASE_TABLE).insert(payload).execute()
                print("   ✅ Listo.")
                
            except Exception as e:
                print(f"   ❌ Error procesando '{nombre}': {e}")
                
    print("\n🎉 Proceso completado exitosamente.")

if __name__ == "__main__":
    pdf_file = r"c:\Users\wilbe\Downloads\image finder\catalogo a buscar imagenes\900913170-CATALOGO-PREMIER.pdf"
    
    # IMPORTANTE: Configura aquí cuántas páginas probar primero. Por ejemplo: 2 para testear.
    # Si quieres procesar todo el PDF pon: max_pages_to_process=None
    process_pdf(pdf_file, max_pages_to_process=None, dry_run=False)
