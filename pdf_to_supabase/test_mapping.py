import fitz
import json

def get_mapping(pdf_path, page_num):
    doc = fitz.open(pdf_path)
    page = doc[page_num]
    
    # Obtener imágenes con sus bboxes
    images = page.get_image_info(hashes=False)
    # Obtener bloques de texto
    text_blocks = page.get_text("blocks")
    
    results = []
    
    for i, img in enumerate(images):
        img_bbox = fitz.Rect(img["bbox"])
        
        # Encontrar texto que esté "debajo" de la imagen
        # Usamos una tolerancia y buscamos el bloque más cercano
        best_block = None
        min_dist = 9999
        
        for block in text_blocks:
            text_bbox = fitz.Rect(block[:4])
            text_content = block[4].strip()
            
            # El texto suele estar debajo del producto en catálogos
            # O el centro de la imagen está alineado horizontalmente con el texto
            dist_v = text_bbox.y0 - img_bbox.y1
            dist_h = abs(text_bbox.x0 - img_bbox.x0)
            
            # Si el texto está debajo (dist_v > -10 y < 100) y alineado horizontalmente
            if -20 < dist_v < 150 and dist_h < 100:
                if dist_v < min_dist:
                    min_dist = dist_v
                    best_block = text_content
        
        results.append({
            "img_index": i,
            "img_bbox": list(img_bbox),
            "text": best_block if best_block else "No encontrado"
        })
        
    doc.close()
    return results

pdf_path = r"c:\Users\wilbe\Downloads\image finder\catalogo a buscar imagenes\900913170-CATALOGO-PREMIER.pdf"
res = get_mapping(pdf_path, 0)

for r in res:
    print(f"Imagen {r['img_index']} -> {r['text'][:100].replace(chr(10), ' ')}")
