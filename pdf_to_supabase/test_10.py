"""
V2 TEST - Sube solo 10 productos a Supabase para verificación visual en la web app.
"""
import os, sys, json
from io import BytesIO
from PIL import Image
from dotenv import load_dotenv
import fitz
from supabase import create_client, Client
from google import genai
from google.genai import types

env_path = r"c:\Users\wilbe\Downloads\image finder\catalogo a buscar imagenes\.env"
load_dotenv(dotenv_path=env_path)

SUPABASE_URL = os.environ.get("SUPABASE_PROJECT_REF")
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
if SUPABASE_URL and not SUPABASE_URL.startswith("http"):
    SUPABASE_URL = f"https://{SUPABASE_URL}.supabase.co"
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
SUPABASE_BUCKET = "catalogo-imagenes"
SUPABASE_TABLE = "productos"

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
ai_client = genai.Client(api_key=GEMINI_API_KEY)

PDF_PATH = r"c:\Users\wilbe\Downloads\image finder\catalogo a buscar imagenes\900913170-CATALOGO-PREMIER.pdf"
MAX_PRODUCTS = 10

def clean_old_data():
    print("🧹 Limpiando datos anteriores...")
    try:
        supabase.table(SUPABASE_TABLE).delete().neq("id", "00000000-0000-0000-0000-000000000000").execute()
        print("  ✅ Tabla limpiada")
    except Exception as e:
        print(f"  ⚠️ {e}")
    try:
        files = supabase.storage.from_(SUPABASE_BUCKET).list()
        if files:
            names = [f["name"] for f in files]
            if names:
                supabase.storage.from_(SUPABASE_BUCKET).remove(names)
                print(f"  ✅ {len(names)} imágenes eliminadas del storage")
    except Exception as e:
        print(f"  ⚠️ {e}")

def identify_products_batch(images_data):
    page_num = images_data[0]["page"]
    prompt = f"""Analiza estas {len(images_data)} imágenes de productos del catálogo PREMIER (página {page_num}).
Para cada imagen devuelve nombre y descripcion en JSON array, en orden:
[{{"nombre": "...", "descripcion": "..."}}]
Solo JSON sin markdown."""

    contents = [prompt]
    for img in images_data:
        contents.append(types.Part.from_bytes(data=img["png_bytes"], mime_type="image/png"))
    
    try:
        response = ai_client.models.generate_content(model='gemini-2.5-flash', contents=contents)
        text = response.text.strip()
        for p in ["```json", "```"]:
            if text.startswith(p): text = text[len(p):]
        if text.endswith("```"): text = text[:-3]
        return json.loads(text.strip())
    except Exception as e:
        print(f"  ❌ Gemini error: {e}")
        return [{"nombre": f"Producto #{i+1}", "descripcion": ""} for i in range(len(images_data))]

def run():
    doc = fitz.open(PDF_PATH)
    clean_old_data()
    
    uploaded = 0
    all_images = []
    
    # Extraer todas las imágenes del PDF primero
    for page_num in range(len(doc)):
        page = doc[page_num]
        for idx, img_info in enumerate(page.get_images(full=True)):
            xref = img_info[0]
            try:
                base = doc.extract_image(xref)
                w, h = base["width"], base["height"]
                if w < 50 or h < 50: continue
                img = Image.open(BytesIO(base["image"])).convert("RGB")
                buf = BytesIO()
                img.save(buf, format="PNG")
                all_images.append({
                    "page": page_num + 1, "index": idx,
                    "width": w, "height": h, "png_bytes": buf.getvalue()
                })
            except:
                pass
    
    print(f"📸 Total imágenes válidas encontradas: {len(all_images)}")
    print(f"🔬 Subiendo solo las primeras {MAX_PRODUCTS} para verificación...\n")
    
    # Tomar solo las primeras MAX_PRODUCTS
    test_images = all_images[:MAX_PRODUCTS]
    
    # Identificar con Gemini
    print("🤖 Identificando productos con Gemini...")
    identifications = identify_products_batch(test_images)
    while len(identifications) < len(test_images):
        identifications.append({"nombre": f"Producto #{len(identifications)+1}", "descripcion": ""})
    
    # Subir a Supabase
    for i, (img_data, ident) in enumerate(zip(test_images, identifications)):
        nombre = ident.get("nombre", "Sin nombre").strip()
        descripcion = ident.get("descripcion", "").strip()
        
        safe_name = "".join([c if c.isalnum() else "_" for c in nombre])[:35]
        filename = f"p{img_data['page']}_{i:02d}_{safe_name}.png"
        
        try:
            supabase.storage.from_(SUPABASE_BUCKET).upload(
                file=img_data["png_bytes"], path=filename,
                file_options={"content-type": "image/png", "upsert": "true"}
            )
            public_url = supabase.storage.from_(SUPABASE_BUCKET).get_public_url(filename)
            supabase.table(SUPABASE_TABLE).insert({
                "nombre": nombre, "descripcion": descripcion, "imagen_url": public_url
            }).execute()
            uploaded += 1
            print(f"  ✅ [{uploaded}/{MAX_PRODUCTS}] {nombre}")
        except Exception as e:
            print(f"  ❌ {nombre}: {e}")
    
    print(f"\n🎉 TEST: {uploaded} productos subidos. Verifica en http://localhost:5173/")

if __name__ == "__main__":
    run()
