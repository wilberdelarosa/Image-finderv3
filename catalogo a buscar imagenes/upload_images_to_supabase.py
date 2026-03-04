import argparse
import mimetypes
import os
from pathlib import Path

import requests


def read_env_file(dotenv_path: Path) -> None:
    if not dotenv_path.exists():
        return
    for line in dotenv_path.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        key, value = text.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def upload_file(
    file_path: Path,
    bucket: str,
    remote_path: str,
    project_ref: str,
    service_role_key: str,
) -> str:
    url = f"https://{project_ref}.supabase.co/storage/v1/object/{bucket}/{remote_path}"
    content_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"

    headers = {
        "Authorization": f"Bearer {service_role_key}",
        "apikey": service_role_key,
        "Content-Type": content_type,
        "x-upsert": "true",
    }

    with file_path.open("rb") as file_handle:
        response = requests.post(url, headers=headers, data=file_handle.read(), timeout=60)

    if response.status_code not in (200, 201):
        raise RuntimeError(f"Upload failed for {file_path.name}: {response.status_code} {response.text}")

    public_url = f"https://{project_ref}.supabase.co/storage/v1/object/public/{bucket}/{remote_path}"
    return public_url


def update_row_urls(
    project_ref: str,
    service_role_key: str,
    source_document: str,
    modelo: str,
    source_page: int,
    public_url: str,
    image_path: str,
) -> None:
    url = f"https://{project_ref}.supabase.co/rest/v1/productos_tcl"
    params = {
        "source_document": f"eq.{source_document}",
        "modelo": f"eq.{modelo}",
        "source_page": f"eq.{source_page}",
    }
    headers = {
        "Authorization": f"Bearer {service_role_key}",
        "apikey": service_role_key,
        "Content-Type": "application/json",
        "Prefer": "return=minimal",
    }
    payload = {
        "image_url": public_url,
        "image_path": image_path,
    }

    response = requests.patch(url, params=params, headers=headers, json=payload, timeout=30)
    if response.status_code not in (200, 204):
        raise RuntimeError(
            f"DB update failed for modelo={modelo}, page={source_page}: {response.status_code} {response.text}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Upload extracted TCL images to Supabase Storage")
    parser.add_argument("--source-document", required=True, help="PDF source document name in DB")
    parser.add_argument("--images-dir", required=True, help="Local images directory")
    parser.add_argument("--bucket", default="productos-tcl", help="Supabase Storage bucket")
    parser.add_argument("--prefix", default="tcl-catalog", help="Remote folder prefix in bucket")
    parser.add_argument("--dotenv", default="catalogo a buscar imagenes/.env", help="Optional .env path")
    args = parser.parse_args()

    read_env_file(Path(args.dotenv))

    project_ref = os.getenv("SUPABASE_PROJECT_REF", "sdmnjxhkrfkilgfiglbl")
    service_role_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
    if not service_role_key:
        raise RuntimeError("Missing SUPABASE_SERVICE_ROLE_KEY in environment or .env file")

    query_url = f"https://{project_ref}.supabase.co/rest/v1/productos_tcl"
    query_headers = {
        "Authorization": f"Bearer {service_role_key}",
        "apikey": service_role_key,
    }
    query_params = {
        "select": "modelo,source_page,image_path,status",
        "source_document": f"eq.{args.source_document}",
        "image_path": "not.is.null",
        "status": "eq.ok",
    }

    result = requests.get(query_url, headers=query_headers, params=query_params, timeout=30)
    if result.status_code != 200:
        raise RuntimeError(f"Could not read rows from productos_tcl: {result.status_code} {result.text}")

    rows = result.json()
    images_dir = Path(args.images_dir)

    uploaded = 0
    skipped = 0
    failures = 0

    for row in rows:
        image_name = (row.get("image_path") or "").strip()
        modelo = row.get("modelo") or ""
        source_page = int(row.get("source_page") or 0)

        if not image_name:
            skipped += 1
            continue

        local_file = images_dir / image_name
        if not local_file.exists():
            skipped += 1
            continue

        remote_path = f"{args.prefix}/{args.source_document}/{image_name}"
        try:
            public_url = upload_file(
                file_path=local_file,
                bucket=args.bucket,
                remote_path=remote_path,
                project_ref=project_ref,
                service_role_key=service_role_key,
            )
            update_row_urls(
                project_ref=project_ref,
                service_role_key=service_role_key,
                source_document=args.source_document,
                modelo=modelo,
                source_page=source_page,
                public_url=public_url,
                image_path=remote_path,
            )
            uploaded += 1
        except Exception as error:
            failures += 1
            print(f"[ERROR] {modelo} page={source_page}: {error}")

    print(f"Rows fetched: {len(rows)}")
    print(f"Uploaded: {uploaded}")
    print(f"Skipped: {skipped}")
    print(f"Failures: {failures}")


if __name__ == "__main__":
    main()
