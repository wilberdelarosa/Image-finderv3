import fitz  # PyMuPDF
import json

pdf_path = r"c:\Users\wilbe\Downloads\image finder\catalogo a buscar imagenes\900913170-CATALOGO-PREMIER.pdf"
doc = fitz.open(pdf_path)

# Analizar página 1
page = doc[0]
images = page.get_image_info(hashes=False)
text_blocks = page.get_text("blocks")

print(f"--- Análisis de Página 1 ---")
print(f"Imágenes encontradas: {len(images)}")
print(f"Bloques de texto: {len(text_blocks)}")

analysis = []

for i, img in enumerate(images):
    img_bbox = img["bbox"]
    print(f"\nImagen {i} en bbox: {img_bbox}")
    
    # Buscar texto cercano (por ejemplo, debajo o al lado)
    nearby_text = []
    for block in text_blocks:
        text_bbox = block[:4]
        text_content = block[4].strip()
        
        # Heurística simple: texto que esté cerca vertical u horizontalmente
        # (Ajustaremos esto según veamos los resultados)
        if abs(text_bbox[1] - img_bbox[3]) < 100: # Texto debajo de la imagen
            nearby_text.append(text_content.replace("\n", " "))
            
    print(f"Texto cercano tentativo: {nearby_text[:2]}...")

doc.close()
