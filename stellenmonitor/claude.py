"""Die einzige Stelle, die mit Claude spricht."""
from __future__ import annotations

import json
import os
import sys

import anthropic


class ClaudeFehler(Exception):
    pass


def vorhanden() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())


def _schema(knoten: dict) -> dict:
    """Jedes Objekt geschlossen, alle Felder Pflicht: so verlangt es die Schnittstelle."""
    if knoten.get("type") == "object":
        return {**knoten, "properties": {k: _schema(v) for k, v in knoten["properties"].items()},
                "required": list(knoten["properties"]), "additionalProperties": False}
    if knoten.get("type") == "array":
        return {**knoten, "items": _schema(knoten["items"])}
    return knoten


def frage(prompt: str, felder: dict, c: dict) -> dict:
    """Eine Frage, ein JSON-Objekt mit genau diesen Feldern."""
    modell = c["claude"]["modell"]
    # Lehnt ein Modell ab, springt ein anderes ein; Haiku kennt das nicht.
    ersatz = {} if "haiku" in modell else {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
    try:
        antwort = anthropic.Anthropic(timeout=300).beta.messages.create(
            model=modell, max_tokens=16000, **ersatz,
            output_config={"effort": c["claude"]["aufwand"],
                           "format": {"type": "json_schema",
                                      "schema": _schema({"type": "object", "properties": felder})}},
            messages=[{"role": "user", "content": prompt}])
    except anthropic.AuthenticationError as e:
        raise ClaudeFehler("der API-Schlüssel wurde nicht angenommen") from e
    except anthropic.APIStatusError as e:
        raise ClaudeFehler(f"HTTP {e.status_code}: {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise ClaudeFehler("keine Verbindung") from e
    except (anthropic.AnthropicError, TypeError) as e:      # TypeError: so meldet das SDK einen fehlenden Schlüssel
        raise ClaudeFehler(str(e)) from e
    if antwort.stop_reason != "end_turn":
        raise ClaudeFehler(f"Antwort nicht brauchbar ({antwort.stop_reason})")
    print(f"Claude: {antwort.usage.input_tokens} Token hin, {antwort.usage.output_tokens} zurück", file=sys.stderr)
    try:
        return json.loads("".join(b.text for b in antwort.content if b.type == "text"))
    except ValueError as e:
        raise ClaudeFehler("die Antwort war kein JSON") from e
