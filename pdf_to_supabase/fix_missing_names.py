"""
Script para arreglar nombres de productos que no se pudieron procesar
porque se alcanzó el límite de cuota (Rate Limit) de la API de Gemini (15 RPM).

Busca en Supabase los productos con nombre "Producto pagX...", 
descarga la imagen ya subida, se la pasa a Gemini, 
y actualiza la base de datos. Si Gemini arroja error 429, espera 60s y reintenta.
"""
import os
import sys
import json
import time
import urllib.request
from dotenv import load_dotenv
from supabase import create_client, Client
from google import genai
from google.genai import types
from google.genai.errors import APIError

env_path = r"c:\Users\wilbe\Downloads\image finder\catalogo a buscar imagenes\.env"
load_dotenv(dotenv_path=env_path)

SUPABASE_URL = os.environ.get("SUPABASE_PROJECT_REF")
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
if SUPABASE_URL and not SUPABASE_URL.startswith("http"):
    SUPABASE_URL = f"https://{SUPABASE_URL}.supabase.co"

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
SUPABASE_TABLE = "productos"

if not SUPABASE_URL or not SUPABASE_KEY or not GEMINI_API_KEY:
    print("❌ Faltan credenciales en .env")
    sys.exit(1)

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
ai_client = genai.Client(api_key=GEMINI_API_KEY)

def fix_missing():
    print("🔍 Buscando productos con nombres incompletos en Supabase...")
    response = supabase.table(SUPABASE_TABLE).select("*").like("nombre", "Producto pag%").execute()
    bad_products = response.data
    
    if not bad_products:
        print("✅ No se encontraron productos con nombres faltantes. Todo está perfecto.")
        return
        
    print(f"🔧 Se encontraron {len(bad_products)} productos sin identificar.")
    print("⏳ Iniciando corrección con backoff para evitar Rate Limit (429)...\n")
    
    for i, p in enumerate(bad_products):
        print(f"[{i+1}/{len(bad_products)}] Analizando imagen de {p['nombre']}...")
        url = p['imagen_url']
        
        # Reintentos por rate limit
        success = False
        retries = 0
        while not success and retries < 5:
            try:
                req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
                with urllib.request.urlopen(req) as response_img:
                    image_bytes = response_img.read()
                
                prompt = '''Identifica el nombre y descripción de este producto de catálogo de electrodomésticos marca PREMIER.
Responde ESTRICTAMENTE con un objeto JSON:
{"nombre": "Nombre Real del Producto", "descripcion": "Descripción visible del producto"}
Solo JSON sin formato markdown ni texto extra.'''
                
                contents = [prompt, types.Part.from_bytes(data=image_bytes, mime_type="image/png")]
                
                response_ai = ai_client.models.generate_content(model='gemini-2.5-flash', contents=contents)
                text = response_ai.text.strip()
                
                for prefix in ["```json", "```"]:
                    if text.startswith(prefix): text = text[len(prefix):]
                if text.endswith("```"): text = text[:-3]
                
                data = json.loads(text.strip())
                nuevo_nombre = data.get("nombre", "").strip()
                nueva_desc = data.get("descripcion", "").strip()
                
                if nuevo_nombre:
                    supabase.table(SUPABASE_TABLE).update({
                        "nombre": nuevo_nombre, "descripcion": nueva_desc
                    }).eq("id", p["id"]).execute()
                    print(f"  ✅ Actualizado a: {nuevo_nombre}")
                else:
                    print("  ⚠️ Gemini devolvió JSON vacío.")
                
                success = True
                
            except APIError as api_err:
                if "429" in str(api_err) or "exhausted" in str(api_err).lower():
                    print(f"  ⏳ Límite de cuota alcanzado (429). Esperando 60 segundos antes de reintentar...")
                    time.sleep(60)
                    retries += 1
                else:
                    print(f"  ❌ Error de API: {api_err}")
                    break
            except Exception as e:
                if "429" in str(e):
                    print(f"  ⏳ Límite de cuota alcanzado (429). Esperando 60 segundos antes de reintentar...")
                    time.sleep(60)
                    retries += 1
                else:
                    print(f"  ❌ Error inesperado: {e}")
                    break
                    
        # Esperar siempre 4 segundos entre llamadas exitosas para mantenernos bajo los 15 RPM
        if success and i < len(bad_products) - 1:
            time.sleep(4)
            
    print("\n🎉 Todos los productos faltantes han sido procesados.")

if __name__ == "__main__":
    fix_missing()
