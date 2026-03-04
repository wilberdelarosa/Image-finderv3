import fitz
import sys

doc = fitz.open(sys.argv[1])
print(f"Total pages: {len(doc)}")

for i in range(min(5, len(doc))):
    page = doc[i]
    images = page.get_images()
    print(f"Page {i}: {len(images)} images")
