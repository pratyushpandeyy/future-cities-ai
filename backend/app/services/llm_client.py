from __future__ import annotations

import json
import logging
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None

if load_dotenv:
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")

logger = logging.getLogger(__name__)

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"


def resolve_active_llm_provider() -> tuple[str | None, str | None, str | None]:
    """Return (provider, api_key, model_name) for the active LLM configuration.

    Priority:
      1. Explicit LLM_PROVIDER='gemini' or 'openai' if its corresponding key is set
      2. GEMINI_API_KEY (or GOOGLE_API_KEY) -> Google Gemini API
      3. OPENAI_API_KEY -> OpenAI API
      4. (None, None, None) when no LLM key is configured
    """

    preferred = (os.getenv("LLM_PROVIDER") or "").strip().lower()
    gemini_key = (
        os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or ""
    ).strip()
    openai_key = (os.getenv("OPENAI_API_KEY") or "").strip()

    gemini_model = (
        os.getenv("GEMINI_EXPLANATION_MODEL")
        or os.getenv("GEMINI_MODEL")
        or DEFAULT_GEMINI_MODEL
    ).strip()
    openai_model = (
        os.getenv("OPENAI_EXPLANATION_MODEL")
        or os.getenv("OPENAI_MODEL")
        or DEFAULT_OPENAI_MODEL
    ).strip()

    if preferred == "gemini" and gemini_key:
        return "gemini", gemini_key, gemini_model
    if preferred == "openai" and openai_key:
        return "openai", openai_key, openai_model

    if gemini_key:
        return "gemini", gemini_key, gemini_model
    if openai_key:
        return "openai", openai_key, openai_model

    return None, None, None


def is_llm_configured() -> bool:
    provider, api_key, _model = resolve_active_llm_provider()
    return bool(provider and api_key)


def generate_structured_json(
    *,
    system_instruction: str,
    user_prompt: str,
    temperature: float = 0.2,
    max_output_tokens: int = 800,
    timeout_seconds: float = 15.0,
) -> tuple[dict[str, Any], str]:
    """Call the configured LLM provider and return (parsed_json_dict, source_label)."""

    provider, api_key, model = resolve_active_llm_provider()
    if not provider or not api_key or not model:
        raise RuntimeError("No LLM API key (GEMINI_API_KEY or OPENAI_API_KEY) is configured.")

    if provider == "gemini":
        parsed = call_gemini_json(
            api_key=api_key,
            model=model,
            system_instruction=system_instruction,
            user_prompt=user_prompt,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            timeout_seconds=timeout_seconds,
        )
        return parsed, f"llm:gemini/{model}"

    if provider == "openai":
        parsed = call_openai_json(
            api_key=api_key,
            model=model,
            system_instruction=system_instruction,
            user_prompt=user_prompt,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            timeout_seconds=timeout_seconds,
        )
        return parsed, f"llm:openai/{model}"

    raise ValueError(f"Unsupported LLM provider: {provider}")


def call_gemini_json(
    *,
    api_key: str,
    model: str,
    system_instruction: str,
    user_prompt: str,
    temperature: float,
    max_output_tokens: int,
    timeout_seconds: float,
) -> dict[str, Any]:
    encoded_model = urllib.parse.quote(model, safe="-_.")
    encoded_key = urllib.parse.quote(api_key, safe="")
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{encoded_model}:generateContent?key={encoded_key}"
    )
    request_body = {
        "systemInstruction": {
            "parts": [{"text": system_instruction}],
        },
        "contents": [
            {
                "role": "user",
                "parts": [{"text": user_prompt}],
            },
        ],
        "generationConfig": {
            "temperature": temperature,
            "maxOutputTokens": max_output_tokens,
            "responseMimeType": "application/json",
        },
    }
    request = urllib.request.Request(
        url,
        data=json.dumps(request_body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
        response_body = json.loads(response.read().decode("utf-8"))

    raw_text = extract_gemini_text(response_body)
    return parse_json_object(raw_text)


def call_openai_json(
    *,
    api_key: str,
    model: str,
    system_instruction: str,
    user_prompt: str,
    temperature: float,
    max_output_tokens: int,
    timeout_seconds: float,
) -> dict[str, Any]:
    request_body = {
        "model": model,
        "instructions": system_instruction,
        "input": user_prompt,
        "temperature": temperature,
        "max_output_tokens": max_output_tokens,
    }
    request = urllib.request.Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(request_body).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
        response_body = json.loads(response.read().decode("utf-8"))

    raw_text = extract_openai_text(response_body)
    return parse_json_object(raw_text)


def extract_gemini_text(response_body: dict[str, Any]) -> str:
    candidates = response_body.get("candidates")
    if isinstance(candidates, list):
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            content = candidate.get("content")
            if not isinstance(content, dict):
                continue
            parts = content.get("parts")
            if not isinstance(parts, list):
                continue
            for part in parts:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    return part["text"]

    raise ValueError("Gemini response did not contain candidate text output.")


def extract_openai_text(response_body: dict[str, Any]) -> str:
    output_text = response_body.get("output_text")
    if isinstance(output_text, str) and output_text.strip():
        return output_text

    for item in response_body.get("output", []):
        if not isinstance(item, dict):
            continue
        for content in item.get("content", []):
            if isinstance(content, dict) and isinstance(content.get("text"), str):
                return content["text"]

    choices = response_body.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0]
        if isinstance(first, dict):
            msg = first.get("message")
            if isinstance(msg, dict) and isinstance(msg.get("content"), str):
                return msg["content"]

    raise ValueError("OpenAI response did not include text output.")


def parse_json_object(raw_text: str) -> dict[str, Any]:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
        cleaned = cleaned.strip()

    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError("Expected a JSON object from LLM response.")
    return parsed
