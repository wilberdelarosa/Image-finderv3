import json
import os
import sys
from typing import Any

from dotenv import load_dotenv
from groq import Groq


def _load_env() -> None:
    # Mantener consistente con main.py (ruta hardcodeada del .env original).
    env_path = r"c:\Users\wilbe\Downloads\image finder\catalogo a buscar imagenes\.env"
    print(f"Cargando configuración desde: {env_path}")
    load_dotenv(dotenv_path=env_path)


def _pick_model(client: Groq) -> str:
    priority = [
        "llama-3.3-70b-versatile",
        "qwen/qwen3-32b",
        "openai/gpt-oss-120b",
        "openai/gpt-oss-20b",
        "llama-3.1-8b-instant",
        "meta-llama/llama-4-maverick-17b-128e-instruct",
        "meta-llama/llama-4-scout-17b-16e-instruct",
        "moonshotai/kimi-k2-instruct",
        "groq/compound-mini",
    ]

    models = client.models.list().data
    model_ids = [m.id for m in models]
    for model in priority:
        if model in model_ids:
            return model
    return model_ids[0] if model_ids else "llama-3.3-70b-versatile"


def run_test() -> int:
    _load_env()
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        print("❌ GROQ_API_KEY no está configurada en el .env")
        return 2

    client = Groq(api_key=api_key)

    try:
        models = client.models.list().data
        print(f"✅ Groq conectado. Modelos disponibles: {len(models)}")
    except Exception as e:
        print(f"❌ No se pudo listar modelos en Groq: {e}")
        return 3

    model = _pick_model(client)
    print(f"✅ Usando modelo: {model}")

    # Texto de ejemplo (similar al catálogo TCL) para validar parseo JSON.
    product_text = (
        "MODELO: 55C655 TV QLED 55\" UHD 4K\n"
        "GOOGLE TV, HDR, 120Hz DLG\n"
        "Puertos HDMI, USB\n"
    )

    prompt = (
        "Devuelve SOLO JSON (sin markdown, sin texto extra) con esta forma:\n"
        "{\"nombre\": \"...\", \"descripcion\": \"...\"}\n\n"
        "Reglas:\n"
        "- NO inventes datos que no estén en el texto\n"
        "- Si hay modelo/resolución/tecnología, inclúyelos\n\n"
        f"TEXTO:\n\"\"\"{product_text}\"\"\""
    )

    try:
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
        )
    except Exception as e:
        print(f"❌ Falló el chat completion de Groq: {e}")
        return 4

    content: Any = resp.choices[0].message.content
    if not isinstance(content, str):
        content = str(content)

    raw = content.strip()
    print("\n--- RAW ---")
    print(raw)
    print("--- END RAW ---\n")

    # Parse defensivo
    cleaned = raw
    if cleaned.startswith("```json"):
        cleaned = cleaned[7:]
    if cleaned.startswith("```"):
        cleaned = cleaned[3:]
    if cleaned.endswith("```"):
        cleaned = cleaned[:-3]
    cleaned = cleaned.strip()

    try:
        data = json.loads(cleaned)
    except Exception as e:
        print(f"❌ Groq respondió pero NO fue JSON parseable: {e}")
        return 5

    nombre = (data.get("nombre") or "").strip()
    descripcion = (data.get("descripcion") or "").strip()

    if not nombre or not descripcion:
        print("⚠️ JSON válido pero faltan campos 'nombre' o 'descripcion'")
        print("nombre=", nombre)
        print("descripcion=", descripcion)
        return 6

    print("✅ TEST OK")
    print("nombre=", nombre)
    print("descripcion=", descripcion)
    return 0


if __name__ == "__main__":
    raise SystemExit(run_test())
