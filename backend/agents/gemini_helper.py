"""Shared Google Gemini / Vertex AI helper with structured JSON output and safe fallback."""

import json
import os

from config import Config


def is_gemini_configured() -> bool:
    return bool(Config.GEMINI_API_KEY or Config.GOOGLE_GENAI_USE_VERTEXAI)


def get_genai_client():
    """Return an initialized google.genai.Client when credentials are configured, else None."""
    if not is_gemini_configured():
        return None
    try:
        from google import genai

        if Config.GOOGLE_GENAI_USE_VERTEXAI:
            return genai.Client(
                vertexai=True,
                project=Config.GOOGLE_CLOUD_PROJECT or os.getenv("GOOGLE_CLOUD_PROJECT"),
                location=Config.GOOGLE_CLOUD_LOCATION or "us-central1",
            )
        return genai.Client(api_key=Config.GEMINI_API_KEY)
    except Exception:
        return None


def ask_gemini_json(system_instruction: str, prompt: str) -> tuple[dict | None, str]:
    """Call Gemini for structured JSON reasoning; returns (parsed_dict_or_None, model_label)."""
    client = get_genai_client()
    if client is None:
        return None, "local-deterministic-engine"

    try:
        from google.genai import types

        response = client.models.generate_content(
            model=Config.GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                response_mime_type="application/json",
                temperature=0.1,
            ),
        )
        raw_text = (response.text or "").strip()
        parsed = json.loads(raw_text)
        if isinstance(parsed, dict):
            return parsed, Config.GEMINI_MODEL
    except Exception:
        pass
    return None, "local-deterministic-engine"
