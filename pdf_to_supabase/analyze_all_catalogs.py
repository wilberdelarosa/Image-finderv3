"""
Diagnóstico rápido de TODOS los PDFs del catálogo.
Analiza: páginas, imágenes embebidas, bloques de texto, y guarda 1 muestra visual de cada PDF.
"""
import fitz
import os
import json
from pathlib import Path

CATALOG_DIR = r"c:\Users\wilbe\Downloads\image finder\catalogo a buscar imagenes"
OUTPUT_DIR = r"c:\Users\wilbe\Downloads\image finder\pdf_to_supabase\catalog_analysis"
os.makedirs(OUTPUT_DIR, exist_ok=True)

results = []

for fname in sorted(os.listdir(CATALOG_DIR)):
    if not fname.lower().endswith(".pdf"):
        continue
    
    fpath = os.path.join(CATALOG_DIR, fname)
    try:
        doc = fitz.open(fpath)
    except Exception as e:
        print(f"❌ No se pudo abrir: {fname} -> {e}")
        continue
    
    total_pages = len(doc)
    
    # Analizar primera página
    page = doc[0]
    images = page.get_images(full=True)
    img_info = page.get_image_info(hashes=False)
    text_blocks = page.get_text("blocks")
    text_content = page.get_text("text")[:500]
    
    # Guardar snapshot de página 1
    pix = page.get_pixmap(dpi=150)
    snapshot_path = os.path.join(OUTPUT_DIR, f"{Path(fname).stem}_p1.png")
    pix.save(snapshot_path)
    
    # También analizar página 2 si existe
    p2_images = 0
    p2_text_blocks = 0
    if total_pages > 1:
        p2 = doc[1]
        p2_images = len(p2.get_images(full=True))
        p2_text_blocks = len(p2.get_text("blocks"))
        pix2 = p2.get_pixmap(dpi=150)
        pix2.save(os.path.join(OUTPUT_DIR, f"{Path(fname).stem}_p2.png"))
    
    # Clasificar tipo de imágenes
    img_sizes = []
    for img in img_info:
        w = img.get("width", 0)
        h = img.get("height", 0)
        img_sizes.append((w, h))
    
    info = {
        "filename": fname,
        "pages": total_pages,
        "p1_images": len(images),
        "p1_img_info_count": len(img_info),
        "p1_text_blocks": len(text_blocks),
        "p2_images": p2_images,
        "p2_text_blocks": p2_text_blocks,
        "img_sizes_sample": img_sizes[:5],
        "text_preview": text_content[:200].replace("\n", " "),
        "snapshot": snapshot_path,
    }
    results.append(info)
    
    print(f"📄 {fname}")
    print(f"   Páginas: {total_pages} | P1 imgs: {len(images)} | P1 text blocks: {len(text_blocks)}")
    print(f"   Tamaños de imágenes (muestra): {img_sizes[:3]}")
    print(f"   Texto preview: {text_content[:100].replace(chr(10), ' ')}")
    print()
    
    doc.close()

# Guardar resumen JSON
with open(os.path.join(OUTPUT_DIR, "analysis_summary.json"), "w", encoding="utf-8") as f:
    json.dump(results, f, indent=2, ensure_ascii=False)

print(f"\n✅ Análisis completo. {len(results)} PDFs analizados.")
print(f"📁 Resultados en: {OUTPUT_DIR}")
