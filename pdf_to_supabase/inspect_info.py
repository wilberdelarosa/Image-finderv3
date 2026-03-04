import fitz
pdf_path = r"c:\Users\wilbe\Downloads\image finder\catalogo a buscar imagenes\900913170-CATALOGO-PREMIER.pdf"
doc = fitz.open(pdf_path)
page = doc[0]
img_info = page.get_image_info(hashes=False)
if img_info:
    print(f"Keys in img_info[0]: {img_info[0].keys()}")
    print(f"Sample img_info[0]: {img_info[0]}")
doc.close()
