"""Talks to the local Ollama server (Qwen)."""
import json

import requests

from ..config import settings


def chat_json(system, user_payload, schema, temperature=0.2, max_tokens=700):
    """Send one chat turn and return the parsed JSON object Qwen replies with."""
    payload = {
        "model": settings.ollama_model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
        ],
        "stream": False,
        "think": False,
        "format": schema,
        "options": {"temperature": temperature, "num_predict": max_tokens},
    }
    try:
        response = requests.post(settings.ollama_url, json=payload, timeout=180)
        response.raise_for_status()
        content = response.json().get("message", {}).get("content", "")
    except requests.exceptions.RequestException as error:
        raise RuntimeError(f"Ollama request failed: {error}") from error
    try:
        return json.loads(content)
    except ValueError as error:
        raise ValueError("Qwen did not return valid JSON.") from error
