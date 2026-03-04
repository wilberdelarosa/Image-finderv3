"""
Convierte las imágenes jpx a png para poder visualizarlas fácilmente,
y genera un mosaico de las imágenes de la página 1 para inspección rápida.
"""
import fitz
import os
from PIL import Image
from io import BytesIO

pdf_path = r"c:\Users\wilbe\Downloads\image finder\catalogo a buscar imagenes\900913170-CATALOGO-PREMIER.pdf"
output_dir = r"c:\Users\wilbe\Downloads\image finder\pdf_to_supabase\diagnostico_png"
os.makedirs(output_dir, exist_ok=True)

doc = fitz.open(pdf_path)
page = doc[0]
images = page.get_images(full=True)

converted = []
for idx, img_info in enumerate(images):
    xref = img_info[0]
    try:
        base_image = doc.extract_image(xref)
        image_bytes = base_image["image"]
        
        img = Image.open(BytesIO(image_bytes))
        img = img.convert("RGB")
        
        fname = os.path.join(output_dir, f"p1_img{idx}.png")
        img.save(fname, "PNG")
        converted.append(img)
        print(f"  ✅ Imagen {idx}: {img.size[0]}x{img.size[1]}px -> {fname}")
    except Exception as e:
        print(f"  ❌ Imagen {idx}: {e}")

# Crear un mosaico para inspección visual rápida
if converted:
    cols = min(4, len(converted))
    rows = (len(converted) + cols - 1) // cols
    thumb_w, thumb_h = 252, 189
    mosaic = Image.new("RGB", (cols * thumb_w, rows * thumb_h), (20, 20, 40))
    for i, img in enumerate(converted):
        r, c = divmod(i, cols)
        mosaic.paste(img.resize((thumb_w, thumb_h)), (c * thumb_w, r * thumb_h))
    
    mosaic_path = os.path.join(output_dir, "MOSAICO_pagina1.png")
    mosaic.save(mosaic_path, "PNG")
    print(f"\n📸 Mosaico guardado en: {mosaic_path}")
