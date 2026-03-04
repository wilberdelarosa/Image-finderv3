"""
V2 PRODUCCIÓN - Extracción de Catálogo a Supabase
===================================================
Extracción directa de imágenes embebidas + Gemini solo para naming.
Limpia datos anteriores y reemplaza todo.
"""
import os
import sys
import json
from io import BytesIO
from PIL import Image
from dotenv import load_dotenv
import fitz
from supabase import create_client, Client
from google import genai
from google.genai import types

# Config
env_path = r"c:\Users\wilbe\Downloads\image finder\catalogo a buscar imagenes\.env"
load_dotenv(dotenv_path=env_path)

SUPABASE_URL = os.environ.get("SUPABASE_PROJECT_REF")
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
if SUPABASE_URL and not SUPABASE_URL.startswith("http"):
    SUPABASE_URL = f"https://{SUPABASE_URL}.supabase.co"

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
SUPABASE_BUCKET = os.environ.get("SUPABASE_BUCKET", "catalogo-imagenes")
SUPABASE_TABLE = os.environ.get("SUPABASE_TABLE", "productos")

if not SUPABASE_URL or not SUPABASE_KEY:
    print("❌ SUPABASE_PROJECT_REF o SUPABASE_SERVICE_ROLE_KEY no encontrados"); sys.exit(1)
if not GEMINI_API_KEY:
    print("❌ GEMINI_API_KEY no encontrado"); sys.exit(1)

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
ai_client = genai.Client(api_key=GEMINI_API_KEY)

PDF_PATH = r"c:\Users\wilbe\Downloads\image finder\catalogo a buscar imagenes\900913170-CATALOGO-PREMIER.pdf"
MIN_IMAGE_SIZE = 50  # Filtrar imágenes < 50px (placeholders, iconos)

def extract_embedded_images(doc, page_num):
    """Extrae imágenes embebidas de una página, filtrando placeholders."""
    page = doc[page_num]
    images_info = page.get_images(full=True)
    extracted = []
    
    for idx, img_info in enumerate(images_info):
        xref = img_info[0]
        try:
            base_image = doc.extract_image(xref)
            image_bytes = base_image["image"]
            w, h = base_image["width"], base_image["height"]
            
            # Filtrar imágenes muy pequeñas (placeholders, iconos)
            if w < MIN_IMAGE_SIZE or h < MIN_IMAGE_SIZE:
                continue
            
            img = Image.open(BytesIO(image_bytes)).convert("RGB")
            
            buf = BytesIO()
            img.save(buf, format="PNG")
            png_bytes = buf.getvalue()
            
            extracted.append({
                "page": page_num + 1,
                "index": idx,
                "xref": xref,
                "width": w,
                "height": h,
                "png_bytes": png_bytes,
            })
        except Exception as e:
            print(f"  ⚠️ Pag {page_num+1} img {idx}: {e}")
    
    return extracted

def identify_products_batch(images_data: list) -> list:
    """Envía todas las imágenes de una página a Gemini para naming."""
    page_num = images_data[0]["page"]
    
    prompt = f"""Estoy extrayendo productos de la página {page_num} de un catálogo de electrodomésticos marca PREMIER.
Te envío {len(images_data)} imágenes de productos extraídas de esta página.

Para CADA imagen, identifica:
- nombre: El nombre del producto (ej: "Abanico de Pedestal 18 pulgadas", "Licuadora 2 en 1")
- descripcion: Características visibles (color, tamaño, forma, modelo si se ve)

Responde ESTRICTAMENTE con un array JSON de {len(images_data)} elementos, en el MISMO ORDEN.
Solo JSON, sin bloques markdown ni texto:
[{{"nombre": "...", "descripcion": "..."}}, ...]
"""
    
    contents = [prompt]
    for img_data in images_data:
        contents.append(types.Part.from_bytes(data=img_data["png_bytes"], mime_type="image/png"))
    
    try:
        response = ai_client.models.generate_content(model='gemini-2.5-flash', contents=contents)
        text = response.text.strip()
        for prefix in ["```json", "```"]:
            if text.startswith(prefix):
                text = text[len(prefix):]
        if text.endswith("```"):
            text = text[:-3]
        return json.loads(text.strip())
    except Exception as e:
        print(f"  ❌ Error Gemini pag {page_num}: {e}")
        return [{"nombre": f"Producto pag{page_num} #{i+1}", "descripcion": ""} for i in range(len(images_data))]

def clean_old_data():
    """Elimina todos los datos anteriores de la tabla y el bucket."""
    print("🧹 Limpiando datos anteriores...")
    
    # 1. Borrar todos los registros de la tabla
    try:
        supabase.table(SUPABASE_TABLE).delete().neq("id", "00000000-0000-0000-0000-000000000000").execute()
        print("  ✅ Tabla limpiada")
    except Exception as e:
        print(f"  ⚠️ Error limpiando tabla: {e}")
    
    # 2. Borrar todas las imágenes del bucket
    try:
        files = supabase.storage.from_(SUPABASE_BUCKET).list()
        if files:
            file_names = [f["name"] for f in files]
            if file_names:
                supabase.storage.from_(SUPABASE_BUCKET).remove(file_names)
                print(f"  ✅ {len(file_names)} imágenes eliminadas del storage")
        else:
            print("  ✅ Storage ya vacío")
    except Exception as e:
        print(f"  ⚠️ Error limpiando storage: {e}")

def run_full_extraction():
    """Ejecuta la extracción completa V2."""
    doc = fitz.open(PDF_PATH)
    total_pages = len(doc)
    
    print(f"📄 PDF abierto: {total_pages} páginas")
    
    # Paso 0: Limpiar datos anteriores
    clean_old_data()
    
    total_processed = 0
    total_errors = 0
    
    for page_num in range(total_pages):
        print(f"\n{'='*60}")
        print(f"⏳ PÁGINA {page_num + 1}/{total_pages}")
        print(f"{'='*60}")
        
        # Fase 1: Extraer imágenes embebidas
        images = extract_embedded_images(doc, page_num)
        print(f"  📸 {len(images)} imágenes extraídas (filtradas de placeholders)")
        
        if not images:
            continue
        
        # Fase 2: Identificar con Gemini
        print(f"  🤖 Identificando productos con Gemini...")
        identifications = identify_products_batch(images)
        
        # Asegurar que las listas coincidan en longitud
        while len(identifications) < len(images):
            identifications.append({"nombre": f"Producto sin identificar", "descripcion": ""})
        identifications = identifications[:len(images)]
        
        # Fase 3: Subir a Supabase
        for i, (img_data, ident) in enumerate(zip(images, identifications)):
            nombre = ident.get("nombre", "Sin nombre").strip()
            descripcion = ident.get("descripcion", "").strip()
            
            if not nombre or nombre.lower().startswith("imagen no"):
                continue
            
            import unicodedata
            
            # Sanitizar nombre para el archivo: remover acentos y dejar solo alfanuméricos
            normalized_name = unicodedata.normalize('NFKD', nombre).encode('ASCII', 'ignore').decode('utf-8')
            safe_name = "".join([c if c.isalnum() else "_" for c in normalized_name])[:35]
            
            filename = f"p{img_data['page']}_{i:02d}_{safe_name}.png"
            
            try:
                # Subir imagen a Storage
                supabase.storage.from_(SUPABASE_BUCKET).upload(
                    file=img_data["png_bytes"],
                    path=filename,
                    file_options={"content-type": "image/png", "upsert": "true"}
                )
                
                # Obtener URL pública
                public_url = supabase.storage.from_(SUPABASE_BUCKET).get_public_url(filename)
                
                # Insertar en BD
                supabase.table(SUPABASE_TABLE).insert({
                    "nombre": nombre,
                    "descripcion": descripcion,
                    "imagen_url": public_url
                }).execute()
                
                total_processed += 1
                print(f"  ✅ [{i+1}/{len(images)}] {nombre}")
                
            except Exception as e:
                total_errors += 1
                print(f"  ❌ [{i+1}/{len(images)}] {nombre}: {e}")
    
    print(f"\n{'='*60}")
    print(f"🎉 EXTRACCIÓN V2 COMPLETA")
    print(f"   Productos subidos: {total_processed}")
    print(f"   Errores: {total_errors}")
    print(f"{'='*60}")

if __name__ == "__main__":
    run_full_extraction()
