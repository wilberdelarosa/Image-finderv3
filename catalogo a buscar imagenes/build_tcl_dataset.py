import argparse
import csv
import re
from pathlib import Path

import fitz


MODEL_PATTERN = re.compile(r"\b(?:[A-Z]{1,6}-[A-Z0-9/]{2,}|[A-Z]{1,4}[0-9]{2,}[A-Z0-9-]{1,}|[0-9]{2,}[A-Z]{1,}[A-Z0-9-]{1,})\b")
PRICE_PATTERN = re.compile(r"(?:RD\$|USD\$|\$)\s?\d[\d,\.]*")
MODEL_BLACKLIST = {
    "120HZ",
    "144HZ",
    "240HZ",
    "5000NITS",
    "R410A",
    "10WX2",
    "15WX2",
    "QLED",
    "DLG",
    "BTU",
}


def normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def split_lines(text: str) -> list[str]:
    lines = [normalize_whitespace(line) for line in text.splitlines()]
    return [line for line in lines if line]


def guess_brand(text: str) -> str:
    return "TCL" if "TCL" in text.upper() else "TCL"


def extract_models(lines: list[str]) -> list[str]:
    models: list[str] = []
    for line in lines:
        for match in MODEL_PATTERN.findall(line.upper()):
            clean = match.strip("- /")
            if len(clean) < 5:
                continue
            if clean in MODEL_BLACKLIST:
                continue
            if clean.isdigit():
                continue
            letters = sum(1 for char in clean if char.isalpha())
            digits = sum(1 for char in clean if char.isdigit())
            if letters < 2 or digits < 2:
                continue
            if "HZ" in clean and "-" not in clean:
                continue
            if clean.startswith("CAT") and digits <= 2:
                continue
            if clean.startswith("PAGE"):
                continue
            if clean.endswith("NITS"):
                continue
            if any(keyword in clean for keyword in ["WIFI", "BLUETOOTH", "DOLBY", "HDR"]):
                continue
            if clean.count("/") > 2:
                continue
            if clean:
                models.append(clean)

    unique: list[str] = []
    seen = set()
    for model in models:
        if model in seen:
            continue
        seen.add(model)
        unique.append(model)
    return unique


def get_title_for_model(lines: list[str], model: str) -> str:
    upper_lines = [line.upper() for line in lines]
    for idx, line in enumerate(upper_lines):
        if model in line:
            title_line = lines[idx]
            if len(title_line) > 140 and idx > 0:
                return lines[idx - 1]
            return title_line
    return lines[0] if lines else model


def get_description(lines: list[str], model: str) -> str:
    upper_lines = [line.upper() for line in lines]
    for idx, line in enumerate(upper_lines):
        if model in line:
            start = max(0, idx - 1)
            end = min(len(lines), idx + 4)
            return normalize_whitespace(" | ".join(lines[start:end]))
    return normalize_whitespace(" | ".join(lines[:4]))


def extract_price(text: str) -> str:
    match = PRICE_PATTERN.search(text)
    return match.group(0) if match else ""


def sanitize_sql(value: str) -> str:
    return value.replace("'", "''")


def write_create_table_sql(output_file: Path) -> None:
    sql = """
create table if not exists public.productos_tcl (
  id bigserial primary key,
    sku text,
  nombre text not null,
  descripcion text,
  marca text,
    modelo text not null,
  categoria text,
  price_text text,
  image_url text,
  image_path text,
  source_document text not null,
    source_page integer not null,
  search_query text,
  status text default 'ok',
  confidence numeric(5,2) default 0.75,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists idx_productos_tcl_modelo on public.productos_tcl(modelo);
create index if not exists idx_productos_tcl_status on public.productos_tcl(status);
create index if not exists idx_productos_tcl_source_document on public.productos_tcl(source_document);

create unique index if not exists ux_productos_tcl_doc_model
    on public.productos_tcl(source_document, modelo, source_page);
""".strip()
    output_file.write_text(sql, encoding="utf-8")


def build_insert_sql(rows: list[dict], table_name: str) -> str:
    if not rows:
        return "-- No rows generated"

    values_sql = []
    for row in rows:
        values_sql.append(
            "(" + ",".join(
                [
                    f"'{sanitize_sql(row['sku'])}'",
                    f"'{sanitize_sql(row['nombre'])}'",
                    f"'{sanitize_sql(row['descripcion'])}'",
                    f"'{sanitize_sql(row['marca'])}'",
                    f"'{sanitize_sql(row['modelo'])}'",
                    f"'{sanitize_sql(row['categoria'])}'",
                    f"'{sanitize_sql(row['price_text'])}'",
                    f"'{sanitize_sql(row['image_url'])}'",
                    f"'{sanitize_sql(row['image_path'])}'",
                    f"'{sanitize_sql(row['source_document'])}'",
                    str(row['source_page']),
                    f"'{sanitize_sql(row['search_query'])}'",
                    f"'{sanitize_sql(row['status'])}'",
                    str(row['confidence']),
                ]
            ) + ")"
        )

    return (
        f"insert into public.{table_name} ("
        "sku,nombre,descripcion,marca,modelo,categoria,price_text,image_url,image_path,"
        "source_document,source_page,search_query,status,confidence"
        ") values\n"
        + ",\n".join(values_sql)
        + "\non conflict (source_document, modelo, source_page) do update set\n"
        "  nombre = excluded.nombre,\n"
        "  descripcion = excluded.descripcion,\n"
        "  marca = excluded.marca,\n"
        "  categoria = excluded.categoria,\n"
        "  price_text = excluded.price_text,\n"
        "  image_url = excluded.image_url,\n"
        "  image_path = excluded.image_path,\n"
        "  search_query = excluded.search_query,\n"
        "  status = excluded.status,\n"
        "  confidence = excluded.confidence,\n"
        "  updated_at = now();"
    )


def build_rows_from_pdf(pdf_path: Path, output_images_dir: Path) -> list[dict]:
    rows: list[dict] = []
    document = fitz.open(pdf_path)
    output_images_dir.mkdir(parents=True, exist_ok=True)

    for page_index in range(document.page_count):
        page = document.load_page(page_index)
        page_no = page_index + 1
        text = page.get_text("text")
        lines = split_lines(text)

        image_paths: list[str] = []
        images = page.get_images(full=True)
        for image_idx, image in enumerate(images, start=1):
            xref = image[0]
            base_image = document.extract_image(xref)
            image_bytes = base_image["image"]
            image_ext = base_image.get("ext", "png")
            image_name = f"page_{page_no:03d}_{image_idx:02d}.{image_ext}"
            image_path = output_images_dir / image_name
            image_path.write_bytes(image_bytes)
            image_paths.append(image_name)

        models = extract_models(lines)
        price = extract_price(text)

        if not models:
            if not lines and not image_paths:
                continue
            model = f"PAGE-{page_no:03d}"
            title = lines[0] if lines else f"Producto página {page_no}"
            row = {
                "sku": model,
                "nombre": title[:250],
                "descripcion": normalize_whitespace(" | ".join(lines[:6]))[:1500],
                "marca": guess_brand(title),
                "modelo": model,
                "categoria": "catalogo",
                "price_text": price,
                "image_url": image_paths[0] if image_paths else "",
                "image_path": image_paths[0] if image_paths else "",
                "source_document": pdf_path.name,
                "source_page": page_no,
                "search_query": f"TCL {title}"[:300],
                "status": "ok" if image_paths else "missing_image",
                "confidence": 0.55 if image_paths else 0.35,
            }
            rows.append(row)
            continue

        for idx, model in enumerate(models, start=1):
            title = get_title_for_model(lines, model)
            description = get_description(lines, model)
            image_name = image_paths[min(idx - 1, len(image_paths) - 1)] if image_paths else ""
            row = {
                "sku": model,
                "nombre": title[:250],
                "descripcion": description[:1500],
                "marca": guess_brand(title),
                "modelo": model,
                "categoria": "catalogo",
                "price_text": price,
                "image_url": image_name,
                "image_path": image_name,
                "source_document": pdf_path.name,
                "source_page": page_no,
                "search_query": f"TCL {model}"[:300],
                "status": "ok" if image_name else "missing_image",
                "confidence": 0.82 if image_name else 0.60,
            }
            rows.append(row)

    document.close()
    return rows


def write_csv(rows: list[dict], output_file: Path) -> None:
    if not rows:
        output_file.write_text("", encoding="utf-8")
        return

    fieldnames = list(rows[0].keys())
    with output_file.open("w", newline="", encoding="utf-8") as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract TCL catalog products and images from PDF")
    parser.add_argument("--pdf", required=True, help="Path to the source PDF")
    parser.add_argument("--out-dir", required=True, help="Directory for generated files")
    parser.add_argument("--table", default="productos_tcl", help="Destination table name")
    args = parser.parse_args()

    pdf_path = Path(args.pdf)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    images_dir = out_dir / "images"
    rows = build_rows_from_pdf(pdf_path, images_dir)

    csv_file = out_dir / "productos_tcl_extract.csv"
    sql_file = out_dir / "productos_tcl_upsert.sql"
    create_file = out_dir / "create_productos_tcl.sql"

    write_csv(rows, csv_file)
    sql_file.write_text(build_insert_sql(rows, args.table), encoding="utf-8")
    write_create_table_sql(create_file)

    print(f"Rows extracted: {len(rows)}")
    print(f"CSV: {csv_file}")
    print(f"SQL upsert: {sql_file}")
    print(f"SQL create table: {create_file}")
    print(f"Images folder: {images_dir}")


if __name__ == "__main__":
    main()
