# Subir imágenes a Supabase Storage

1. Copia `.env.example` a `.env` y completa `SUPABASE_SERVICE_ROLE_KEY`.
2. Ejecuta:

```powershell
c:/python313/python.exe "catalogo a buscar imagenes/upload_images_to_supabase.py" --source-document "899817862-Nuevo-Catalogo-2025-TCL.pdf" --images-dir "catalogo a buscar imagenes/output_tcl/images"
```

Resultado esperado:
- Sube las imágenes al bucket `productos-tcl`.
- Actualiza `image_url` con URL pública.
- Actualiza `image_path` con ruta remota del bucket.
