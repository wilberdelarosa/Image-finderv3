import json
data = json.load(open(r"c:\Users\wilbe\Downloads\image finder\pdf_to_supabase\catalog_analysis\analysis_summary.json", "r", encoding="utf-8"))
for d in data:
    fn = d["filename"][:50]
    print(f"{fn}")
    print(f"  pages={d['pages']} p1_imgs={d['p1_images']} p1_txt={d['p1_text_blocks']} p2_imgs={d['p2_images']} p2_txt={d['p2_text_blocks']}")
    print(f"  img_sizes={d['img_sizes_sample'][:3]}")
    print(f"  text={d['text_preview'][:120]}")
    print()
