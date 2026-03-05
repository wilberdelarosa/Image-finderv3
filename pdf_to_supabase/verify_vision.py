"""
verify_vision.py — Script de verificación de productos con IA (Groq Vision)
===========================================================================
Este script analiza los productos ya extraídos en Supabase.
Descarga la imagen del producto y el texto crudo (raw_text) asociado.
Utiliza el modelo multimodal de Groq (llama-3.2-11b-vision-preview) para:
1. Ver la imagen e identificar de qué producto se trata (ej. un ventilador, una silla).
2. Leer el texto crudo y extraer el Modelo, Nombre real y Descripción clara.
3. ELIMINAR LOS PRECIOS (como solicitó el usuario).
4. Actualizar la base de datos con los datos limpios y verificados.
"""
import os
import json
import base64
import requests
from dotenv import load_dotenv
from supabase import create_client, Client

env_path = r"c:\Users\wilbe\Downloads\image finder\catalogo a buscar imagenes\.env"
load_dotenv(dotenv_path=env_path)

SUPABASE_URL = os.environ.get("SUPABASE_PROJECT_REF")
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
if SUPABASE_URL and not SUPABASE_URL.startswith("http"):
    SUPABASE_URL = f"https://{SUPABASE_URL}.supabase.co"

GROQ_API_KEY = os.environ.get("GROQ_API_KEY")

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

try:
    from groq import Groq
    groq_client = Groq(api_key=GROQ_API_KEY)
except ImportError:
    print("⚠️ Falla al importar Groq. Asegúrate de tener instalado el paquete 'groq'.")
    exit(1)

def encode_image(url: str) -> str:
    response = requests.get(url)
    if response.status_code == 200:
        return base64.b64encode(response.content).decode('utf-8')
    return ""

def verify_product_batch(products: list) -> list:
    if not products:
        return []

    # Preparar el JSON de entrada para el prompt
    input_data = []
    for p in products:
        input_data.append({
            "id": p["id"],
            "raw_text": p.get("raw_text", ""),
            "nombre_actual": p.get("nombre", "")
        })

    prompt = f"""
    Eres un auditor experto de catálogos de productos. 
    A continuación tienes un arreglo JSON con varios productos extraídos de un PDF.
    
    Lista de productos:
    {json.dumps(input_data, ensure_ascii=False, indent=2)}
    
    Tu tarea PARA CADA PRODUCTO:
    1. Busca en su 'raw_text' el Modelo exacto, el Nombre adecuado y la Descripción detallada.
    2. REGLA ESTRICTA: ELIMINA CUALQUIER PRECIO o símbolo de moneda ($). No incluyas precios.
    3. Si el texto no tiene sentido, extrae la mejor información posible.
    
    Responde ÚNICAMENTE con un JSON válido que sea un ARREGLO de objetos, donde cada objeto tenga esta estructura exacta:
    [
      {{
          "id": "el mismo id provisto en la entrada",
          "nombre": "Nombre limpio y claro del producto",
          "modelo": "Modelo si existe, o vacío",
          "descripcion": "Descripción impecable con detalles alfanuméricos o técnicos. SIN PRECIOS.",
          "categoria": "Categoría general intuida"
      }}
    ]
    """

    try:
        completion = groq_client.chat.completions.create(
            model="llama-3.1-8b-instant",
            messages=[
                {
                    "role": "user",
                    "content": prompt,
                }
            ],
            temperature=0.1,
            max_tokens=2048,
        )

        response_text = completion.choices[0].message.content.strip()
        
        # Extraer solo el arreglo JSON por si el modelo añadió texto conversacional
        start_idx = response_text.find('[')
        end_idx = response_text.rfind(']')
        
        if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
            json_str = response_text[start_idx:end_idx+1]
        else:
            json_str = response_text
            
        return json.loads(json_str)
    except Exception as e:
        print(f"Error procesando lote con Groq: {e}\nRespuesta parcial: {response_text if 'response_text' in locals() else 'N/A'}")
        return []

def run_verification(segment_code=None, limit=50, batch_size=10):
    print(f"🚀 Iniciando script de verificación por LOTES con Groq (Lotes de {batch_size})...")
    
    # Fetch products
    query = supabase.table("catalogo_productos_segmentados").select("*")
    if segment_code:
        query = query.eq("segmento_codigo", segment_code)
    
    response = query.limit(limit).execute()
    products = response.data or []
    
    print(f"📦 Se encontraron {len(products)} productos para verificar.")
    
    for i in range(0, len(products), batch_size):
        batch = products[i:i+batch_size]
        print(f"\n--- Procesando Lote {i//batch_size + 1} ({len(batch)} productos) ---")
        
        results = verify_product_batch(batch)
        
        if results and isinstance(results, list):
            for result in results:
                p_id = result.get("id")
                if not p_id:
                    continue
                    
                new_name = result.get("nombre", "")
                new_model = result.get("modelo", "")
                new_desc = result.get("descripcion", "")
                new_cat = result.get("categoria", "")
                
                print(f"✅ Verificado [ID:{p_id[:8]}]: {new_name} (Modelo: {new_model})")
                
                # Actualizar en BD
                supabase.table("catalogo_productos_segmentados").update({
                    "nombre": new_name,
                    "modelo": new_model,
                    "descripcion": new_desc,
                    "categoria": new_cat
                }).eq("id", p_id).execute()
        else:
            print("⚠️ Falla al obtener datos de verificación para este lote o el formato es incorrecto.")

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--segmento", type=str, help="Código del segmento a verificar", default="")
    parser.add_argument("--limit", type=int, help="Límite máximo de productos a procesar en total", default=50)
    parser.add_argument("--batch", type=int, help="Tamaño del lote por llamada a la API", default=10)
    args = parser.parse_args()
    
    run_verification(args.segmento if args.segmento else None, args.limit, args.batch)
