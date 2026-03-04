import fitz
import os
import sys
import json
import unicodedata
from io import BytesIO
from PIL import Image
from dotenv import load_dotenv
from supabase import create_client, Client

# Config
env_path = r"c:\Users\wilbe\Downloads\image finder\catalogo a buscar imagenes\.env"
load_dotenv(dotenv_path=env_path)

SUPABASE_URL = os.environ.get("SUPABASE_PROJECT_REF")
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
if SUPABASE_URL and not SUPABASE_URL.startswith("http"):
    SUPABASE_URL = f"https://{SUPABASE_URL}.supabase.co"

SUPABASE_BUCKET = "catalogo-imagenes"
SUPABASE_TABLE = "productos"

if not SUPABASE_URL or not SUPABASE_KEY:
    print("❌ Faltan credenciales de Supabase en .env")
    sys.exit(1)

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
PDF_PATH = r"c:\Users\wilbe\Downloads\image finder\catalogo a buscar imagenes\900913170-CATALOGO-PREMIER.pdf"

def sanitize_filename(name):
    """Limpia tildes y caracteres especiales."""
    n = unicodedata.normalize('NFKD', name).encode('ASCII', 'ignore').decode('utf-8')
    return "".join([c if c.isalnum() else "_" for c in n])[:40]

def get_category(nombre):
    """Categorización básica por palabras clave."""
    n = nombre.upper()
    if any(k in n for k in ["REFRIGERADORA", "NEVERA", "MINIBAR", "VITRINA", "FREEZER", "CONGELADOR"]):
        return "Refrigeración"
    if any(k in n for k in ["ABANICO", "VENTILADOR", "AIRE", "ACONDICIONADOR", "AIR"]):
        return "Climatización"
    if any(k in n for k in ["LICUADORA", "BATIDORA", "EXTRACTOR", "CAFETERA", "ESTUFA", "COCINA", "OVEN", "HORNO", "FREIDORA", "AIR FRYER", "SARTEN", "TOSTADORA", "PLANCHA"]):
        return "Cocina"
    return "Otros"

def extract_page_products(doc, page_num):
    page = doc[page_num]
    
    # 1. Obtener todas las imágenes y sus bboxes mediante get_image_info
    img_list = page.get_image_info(hashes=False)
    # 2. Obtener todos los bloques de texto
    text_blocks = page.get_text("blocks")
    
    extracted = []
    
    for i, img_info in enumerate(img_list):
        img_bbox = fitz.Rect(img_info["bbox"])
        
        # Filtrar mini-imágenes
        if img_bbox.width < 50 or img_bbox.height < 50:
            continue
            
        # 3. Heurística de búsqueda de texto: encontrar el bloque más cercano debajo
        best_text = "Producto sin descripción"
        min_dist = 9999
        
        for block in text_blocks:
            text_bbox = fitz.Rect(block[:4])
            content = block[4].strip()
            
            # El texto suele estar debajo. Distancia vertical desde bottom img a top text.
            dist_v = text_bbox.y0 - img_bbox.y1
            # Alineación horizontal de centros
            dist_h = abs((text_bbox.x0 + text_bbox.x1)/2 - (img_bbox.x0 + img_bbox.x1)/2)
            
            # Preferencia: debajo de la imagen y alineado
            if -20 < dist_v < 180 and dist_h < 150:
                if dist_v < min_dist:
                    min_dist = dist_v
                    best_text = content
        
        # 4. Procesar el texto
        lines = [l.strip() for l in best_text.split("\n") if l.strip()]
        if len(lines) >= 1:
            # Si el texto es muy corto o es una "página de", lo ignoramos
            if "Página" in best_text and len(best_text) < 20:
                continue
            
            # Limpiar nombre (algunos empiezan con "Modelo:")
            nombre = lines[0].replace("Modelo:", "").strip()
            if not nombre:
                nombre = f"Producto P{page_num+1}_{i}"
            descripcion = " ".join(lines[1:]) if len(lines) > 1 else ""
        else:
            continue
            
        # 5. Renderizar el área de la imagen directamente (V4 clipping)
        try:
            pix = page.get_pixmap(clip=img_bbox, matrix=fitz.Matrix(2, 2))
            img_pil = Image.open(BytesIO(pix.tobytes())).convert("RGB")
            
            buf = BytesIO()
            img_pil.save(buf, format="PNG")
            png_bytes = buf.getvalue()
            
            extracted.append({
                "nombre": nombre,
                "descripcion": descripcion,
                "png_bytes": png_bytes,
                "page": page_num + 1,
                "categoria": get_category(nombre)
            })
        except:
            continue
            
    return extracted

def clean_and_sync():
    print("🚀 Iniciando Extracción V4 (Clipping + Mapeo Espacial)")
    doc = fitz.open(PDF_PATH)
    
    # Limpiar Supabase
    print("🧹 Limpiando base de datos y storage...")
    try:
        supabase.table(SUPABASE_TABLE).delete().neq("id", "00000000-0000-0000-0000-000000000000").execute()
        files = supabase.storage.from_(SUPABASE_BUCKET).list()
        if files:
            names = [f["name"] for f in files]
            supabase.storage.from_(SUPABASE_BUCKET).remove(names)
    except:
        pass
    
    total = 0
    for p_num in range(len(doc)):
        print(f"📄 Procesando página {p_num + 1}...")
        products = extract_page_products(doc, p_num)
        
        for prod in products:
            safe_name = sanitize_filename(prod["nombre"])
            fname = f"v4_p{prod['page']}_{total}_{safe_name}.png"
            
            try:
                # Upload Storage
                supabase.storage.from_(SUPABASE_BUCKET).upload(
                    file=prod["png_bytes"], path=fname,
                    file_options={"content-type": "image/png", "upsert": "true"}
                )
                
                url = supabase.storage.from_(SUPABASE_BUCKET).get_public_url(fname)
                
                # Insert DB
                supabase.table(SUPABASE_TABLE).insert({
                    "nombre": prod["nombre"],
                    "descripcion": prod["descripcion"],
                    "imagen_url": url,
                    "categoria": prod["categoria"]
                }).execute()
                
                total += 1
                print(f"  ✅ [{total}] {prod['nombre'][:40]} ({prod['categoria']})")
            except Exception as e:
                print(f"  ❌ Error en {prod['nombre']}: {e}")
                
    doc.close()
    print(f"\n🎉 Sincronización completa. {total} productos procesados con éxito.")

if __name__ == "__main__":
    clean_and_sync()
