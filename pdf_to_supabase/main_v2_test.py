"""
V2 - Extracción de Catálogo: MODO TEST
=======================================
1. Extrae las imágenes embebidas directamente del PDF (sin recortes de IA).
2. Envía cada imagen a Gemini para que la nombre y describa.
3. Guarda TODO localmente para verificación visual ANTES de subir a Supabase.
"""
import os
import sys
import json
from io import BytesIO
from PIL import Image
from dotenv import load_dotenv
import fitz
from google import genai
from google.genai import types

# Config
env_path = r"c:\Users\wilbe\Downloads\image finder\catalogo a buscar imagenes\.env"
load_dotenv(dotenv_path=env_path)

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
if not GEMINI_API_KEY:
    print("❌ GEMINI_API_KEY no encontrado en .env")
    sys.exit(1)

ai_client = genai.Client(api_key=GEMINI_API_KEY)

PDF_PATH = r"c:\Users\wilbe\Downloads\image finder\catalogo a buscar imagenes\900913170-CATALOGO-PREMIER.pdf"
OUTPUT_DIR = r"c:\Users\wilbe\Downloads\image finder\pdf_to_supabase\test_v2"
os.makedirs(OUTPUT_DIR, exist_ok=True)

def extract_embedded_images(doc, page_num):
    """Extrae todas las imágenes embebidas de una página del PDF."""
    page = doc[page_num]
    images_info = page.get_images(full=True)
    extracted = []
    
    for idx, img_info in enumerate(images_info):
        xref = img_info[0]
        try:
            base_image = doc.extract_image(xref)
            image_bytes = base_image["image"]
            w = base_image["width"]
            h = base_image["height"]
            
            # Convertir a PNG (algunos son JPX que no todos los viewers abren)
            img = Image.open(BytesIO(image_bytes))
            img = img.convert("RGB")
            
            # Convertir a bytes PNG
            buf = BytesIO()
            img.save(buf, format="PNG")
            png_bytes = buf.getvalue()
            
            extracted.append({
                "page": page_num + 1,
                "index": idx,
                "xref": xref,
                "width": w,
                "height": h,
                "image": img,
                "png_bytes": png_bytes,
            })
        except Exception as e:
            print(f"  ⚠️ Pag {page_num+1} img {idx}: Error extrayendo: {e}")
    
    return extracted

def identify_products_batch(images_data: list) -> list:
    """
    Envía TODAS las imágenes de una página a Gemini en un solo request.
    Le pide que identifique qué producto es cada una.
    """
    page_num = images_data[0]["page"]
    
    prompt = f"""Estoy extrayendo productos de la página {page_num} de un catálogo de electrodomésticos marca PREMIER.
Te envío {len(images_data)} imágenes de productos extraídas de esta página.

Para CADA imagen, identifica:
- nombre: El nombre del producto visible o inferido (ej: "Abanico de Pedestal 18 pulgadas", "Licuadora 2 en 1")
- descripcion: Características visibles del producto (color, tamaño, modelo si se ve, etc.)

Responde ESTRICTAMENTE con un array JSON con {len(images_data)} elementos, uno por cada imagen en el MISMO ORDEN en que las recibiste.
Solo el JSON, sin bloques de código markdown ni texto adicional. Ejemplo:
[
  {{"nombre": "Abanico de Pedestal 18 pulgadas", "descripcion": "Color verde, manzana verde, base circular"}},
  {{"nombre": "Licuadora 2 en 1", "descripcion": "Con vaso de vidrio y accesorio de molinillo"}}
]
"""
    
    # Construir contenido multimodal: prompt + todas las imágenes
    contents = [prompt]
    for img_data in images_data:
        contents.append(types.Part.from_bytes(
            data=img_data["png_bytes"], 
            mime_type="image/png"
        ))
    
    try:
        response = ai_client.models.generate_content(
            model='gemini-2.5-flash',
            contents=contents,
        )
        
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
        print(f"  ❌ Error Gemini pag {page_num}: {e}")
        try:
            print(f"     Respuesta bruta: {response.text[:500]}")
        except:
            pass
        return [{"nombre": f"Producto desconocido {i+1}", "descripcion": ""} for i in range(len(images_data))]

def test_extraction(max_pages=2):
    """Ejecuta la extracción en modo test (solo guarda localmente)."""
    doc = fitz.open(PDF_PATH)
    total_pages = len(doc)
    pages_to_process = min(max_pages, total_pages) if max_pages else total_pages
    
    print(f"📄 PDF: {total_pages} páginas. Procesando {pages_to_process} para test.")
    
    all_products = []
    
    for page_num in range(pages_to_process):
        print(f"\n⏳ Página {page_num + 1}/{pages_to_process}...")
        
        # Fase 1: Extraer imágenes embebidas
        images = extract_embedded_images(doc, page_num)
        print(f"  📸 {len(images)} imágenes extraídas directamente del PDF")
        
        if not images:
            continue
        
        # Fase 2: Identificar con Gemini (1 solo request por página)
        print(f"  🤖 Enviando {len(images)} imágenes a Gemini para identificación...")
        identifications = identify_products_batch(images)
        
        if len(identifications) != len(images):
            print(f"  ⚠️ Gemini devolvió {len(identifications)} resultados para {len(images)} imágenes. Ajustando...")
            # Rellenar o truncar
            while len(identifications) < len(images):
                identifications.append({"nombre": f"Producto sin identificar", "descripcion": ""})
            identifications = identifications[:len(images)]
        
        # Fase 3: Guardar localmente para verificación
        for i, (img_data, ident) in enumerate(zip(images, identifications)):
            nombre = ident.get("nombre", "Sin nombre").strip()
            descripcion = ident.get("descripcion", "").strip()
            
            # Guardar imagen
            safe_name = "".join([c if c.isalnum() else "_" for c in nombre])[:40]
            filename = f"p{img_data['page']}_{i:02d}_{safe_name}.png"
            filepath = os.path.join(OUTPUT_DIR, filename)
            img_data["image"].save(filepath, "PNG")
            
            product = {
                "page": img_data["page"],
                "index": i,
                "nombre": nombre,
                "descripcion": descripcion,
                "image_file": filename,
                "size": f"{img_data['width']}x{img_data['height']}"
            }
            all_products.append(product)
            print(f"  ✅ [{i+1}/{len(images)}] {nombre}")
    
    # Guardar el JSON completo para revisión
    json_path = os.path.join(OUTPUT_DIR, "productos_test.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(all_products, f, ensure_ascii=False, indent=2)
    
    print(f"\n{'='*80}")
    print(f"🎉 TEST COMPLETADO")
    print(f"   Total productos: {len(all_products)}")
    print(f"   Imágenes guardadas en: {OUTPUT_DIR}")
    print(f"   Datos JSON en: {json_path}")
    print(f"{'='*80}")

if __name__ == "__main__":
    # Probar con 2 páginas primero
    test_extraction(max_pages=2)
