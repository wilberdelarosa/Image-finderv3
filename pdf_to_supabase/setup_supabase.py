"""
setup_supabase.py — Crea las tablas necesarias y limpia datos de prueba.
"""
import os
from dotenv import load_dotenv
from supabase import create_client

env_path = r"c:\Users\wilbe\Downloads\image finder\catalogo a buscar imagenes\.env"
load_dotenv(dotenv_path=env_path)

SUPABASE_URL = os.environ.get("SUPABASE_PROJECT_REF")
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
if SUPABASE_URL and not SUPABASE_URL.startswith("http"):
    SUPABASE_URL = f"https://{SUPABASE_URL}.supabase.co"

supabase = create_client(SUPABASE_URL, SUPABASE_KEY)

BUCKET = "catalogo-imagenes"

# ── 1. Limpiar tabla productos (datos de prueba V5) ──
print("🧹 Limpiando tabla 'productos' (datos de prueba)...")
try:
    supabase.table("productos").delete().neq("id", "00000000-0000-0000-0000-000000000000").execute()
    print("   ✅ Tabla 'productos' limpia")
except Exception as e:
    print(f"   ⚠️ {e}")

# ── 2. Limpiar storage ──
print("🧹 Limpiando storage...")
try:
    files = supabase.storage.from_(BUCKET).list()
    if files:
        all_names = [f["name"] for f in files if "name" in f]
        for i in range(0, len(all_names), 100):
            batch = all_names[i:i+100]
            supabase.storage.from_(BUCKET).remove(batch)
        print(f"   ✅ {len(all_names)} archivos eliminados")
    else:
        print("   ✅ Storage ya vacío")
except Exception as e:
    print(f"   ⚠️ {e}")

# ── 3. Crear tablas via SQL (usando rpc si disponible, si no via REST) ──
print("\n📋 Creando tablas si no existen...")

# Intentar crear catalogo_segmentos
try:
    test = supabase.table("catalogo_segmentos").select("id").limit(1).execute()
    print("   ✅ Tabla 'catalogo_segmentos' ya existe")
except:
    print("   ⚠️ Tabla 'catalogo_segmentos' no existe — necesita crearse en Supabase Dashboard")
    print("   SQL para crear:")
    print("""
    CREATE TABLE IF NOT EXISTS catalogo_segmentos (
        id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
        codigo TEXT UNIQUE NOT NULL,
        nombre TEXT NOT NULL,
        descripcion TEXT DEFAULT '',
        created_at TIMESTAMPTZ DEFAULT now()
    );

    ALTER TABLE catalogo_segmentos ENABLE ROW LEVEL SECURITY;
    CREATE POLICY "Allow all for service role" ON catalogo_segmentos FOR ALL USING (true);
    """)

# Intentar crear catalogo_productos_segmentados
try:
    test = supabase.table("catalogo_productos_segmentados").select("id").limit(1).execute()
    print("   ✅ Tabla 'catalogo_productos_segmentados' ya existe")
except:
    print("   ⚠️ Tabla 'catalogo_productos_segmentados' no existe — necesita crearse en Supabase Dashboard")
    print("   SQL para crear:")
    print("""
    CREATE TABLE IF NOT EXISTS catalogo_productos_segmentados (
        id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
        segmento_codigo TEXT NOT NULL,
        categoria TEXT DEFAULT 'Otros',
        nombre TEXT NOT NULL,
        descripcion TEXT DEFAULT '',
        modelo TEXT DEFAULT '',
        imagen_url TEXT DEFAULT '',
        source_document TEXT DEFAULT '',
        source_page INTEGER DEFAULT 0,
        raw_text TEXT DEFAULT '',
        created_at TIMESTAMPTZ DEFAULT now()
    );

    ALTER TABLE catalogo_productos_segmentados ENABLE ROW LEVEL SECURITY;
    CREATE POLICY "Allow all for service role" ON catalogo_productos_segmentados FOR ALL USING (true);
    CREATE POLICY "Allow anon read" ON catalogo_productos_segmentados FOR SELECT USING (true);
    """)

print("\n✅ Setup completo.")
