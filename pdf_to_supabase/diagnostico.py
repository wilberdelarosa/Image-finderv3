"""
Diagnóstico: Analiza las imágenes embebidas en el PDF.
En vez de renderizar la página y recortar con coordenadas de IA (impreciso),
intentaremos extraer las imágenes originales directamente del PDF.
"""
import fitz
import sys
import os
from PIL import Image
from io import BytesIO

pdf_path = r"c:\Users\wilbe\Downloads\image finder\catalogo a buscar imagenes\900913170-CATALOGO-PREMIER.pdf"
output_dir = r"c:\Users\wilbe\Downloads\image finder\pdf_to_supabase\diagnostico"
os.makedirs(output_dir, exist_ok=True)

doc = fitz.open(pdf_path)
print(f"Total páginas: {len(doc)}")

# Analizar página 1 en detalle
page = doc[0]
images = page.get_images(full=True)
print(f"\nPágina 1: {len(images)} imágenes embebidas")
print("-" * 80)

for idx, img_info in enumerate(images):
    xref = img_info[0]
    
    try:
        base_image = doc.extract_image(xref)
        image_bytes = base_image["image"]
        image_ext = base_image["ext"]
        width = base_image["width"]
        height = base_image["height"]
        colorspace = base_image.get("cs-name", "unknown")
        
        print(f"  Imagen {idx}: xref={xref}, {width}x{height}px, ext={image_ext}, colorspace={colorspace}, size={len(image_bytes)} bytes")
        
        # Guardar la imagen para inspección
        fname = os.path.join(output_dir, f"pagina1_img{idx}_xref{xref}_{width}x{height}.{image_ext}")
        with open(fname, "wb") as f:
            f.write(image_bytes)
        
    except Exception as e:
        print(f"  Imagen {idx}: xref={xref}, ERROR: {e}")

print(f"\nImágenes extraídas en: {output_dir}")

# Ahora hagamos lo mismo para las 10 páginas (solo estadísticas)
print("\n" + "=" * 80)
print("RESUMEN COMPLETO DEL PDF:")
print("=" * 80)
total_images = 0
for i in range(len(doc)):
    page = doc[i]
    imgs = page.get_images(full=True)
    total_images += len(imgs)
    
    # Analizar tamaños
    sizes = []
    for img_info in imgs:
        try:
            base_image = doc.extract_image(img_info[0])
            w, h = base_image["width"], base_image["height"]
            sizes.append((w, h))
        except:
            sizes.append((0, 0))
    
    big = sum(1 for w, h in sizes if w > 100 and h > 100)
    tiny = sum(1 for w, h in sizes if w <= 100 or h <= 100)
    print(f"  Página {i+1}: {len(imgs)} imágenes ({big} grandes, {tiny} pequeñas/decorativas)")

print(f"\nTotal imágenes en el PDF: {total_images}")
