import os
import fitz  # PyMuPDF
import json

def analyze_pdfs(directory):
    pdf_files = [f for f in os.listdir(directory) if f.lower().endswith('.pdf')]
    results = []

    for pdf in pdf_files:
        path = os.path.join(directory, pdf)
        try:
            doc = fitz.open(path)
            num_pages = len(doc)
            
            # Analyze a sample of pages (up to 3)
            sample_pages = min(3, num_pages)
            has_lines = False
            total_images = 0
            total_text_blocks = 0
            
            for i in range(sample_pages):
                page = doc[i]
                
                # Check for vector graphics (lines/rectangles often used for tables)
                paths = page.get_drawings()
                if len(paths) > 10:  # Arbitrary threshold to suggest a drawn table/grid
                    has_lines = True
                    
                # Count images
                images = page.get_images(full=True)
                total_images += len(images)
                
                # Count text blocks
                text_blocks = page.get_text("blocks")
                total_text_blocks += len(text_blocks)
                
            report = {
                "archivo": pdf,
                "paginas_totales": num_pages,
                "imagenes_promedio_por_pagina": round(total_images / sample_pages, 1) if sample_pages else 0,
                "bloques_texto_promedio": round(total_text_blocks / sample_pages, 1) if sample_pages else 0,
                "posible_formato_tabla": has_lines
            }
            results.append(report)
            doc.close()
        except Exception as e:
            results.append({"archivo": pdf, "error": str(e)})

    # Print summary
    print(f"=== ANÁLISIS DE {len(pdf_files)} CATÁLOGOS ===")
    table_catalogs = [r for r in results if r.get("posible_formato_tabla")]
    floating_catalogs = [r for r in results if not r.get("posible_formato_tabla") and "error" not in r]
    
    print(f"\n📂 Catálogos en formato TABLA/CUADRÍCULA estricta ({len(table_catalogs)}):")
    for r in table_catalogs:
        print(f"  - {r['archivo']} (Promedio: {r['imagenes_promedio_por_pagina']} imgs/pág)")
        
    print(f"\n📂 Catálogos en formato FLOTANTE/LIBRE ({len(floating_catalogs)}):")
    for r in floating_catalogs:
        print(f"  - {r['archivo']} (Promedio: {r['imagenes_promedio_por_pagina']} imgs/pág)")

if __name__ == "__main__":
    analyze_pdfs(r"c:\Users\wilbe\Downloads\image finder\catalogo a buscar imagenes")
