"""Thin client for OpenAI-compatible endpoints (Groq first, Gemini as backup).

Both providers have a free tier that needs no credit card. Everything goes through
plain HTTPS so there is no vendor SDK to pin.
"""

from __future__ import annotations

import io
import json
import os
import re
import time
import wave
from dataclasses import dataclass, field
from typing import TypeVar

import requests
from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)

GROQ_BASE = "https://api.groq.com/openai/v1"
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/openai"

# Tried in order; whatever the account actually exposes wins.
# gpt-oss-20b was dropped: its Arabic was too poor to teach from (garbled words, wrong vocabulary).
GROQ_CHAT_MODELS = ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"]
# Short English checks (whose line is this?) run on a model of their own: Groq's free tier gives each model its own daily
# request allowance (100 a day per key at the time of writing), so the conversation's model keeps its requests.
GROQ_CHECK_MODEL = "openai/gpt-oss-20b"
GROQ_SUGGEST_MODEL = "qwen/qwen3.8-27b"  # the learner's suggested lines: likewise kept off the conversation's model
MAX_WAIT = 30.0
# Live testing: when Gemini is overloaded it either answers 503 at once or hangs for minutes. A backup that hangs is
# worse than none, so give up on it sooner than on Groq.
GEMINI_TIMEOUT = 20.0
# A model that just said it is overloaded (or hung) is skipped for a while, so the next turn doesn't wait on it again.
# Shared by everyone using this server process, which is the point: one learner's wait spares the others.
COOLDOWN = 120.0
_cooling: dict[str, float] = {}


def _cool(p: "Provider", model: str) -> None:
    _cooling[f"{p.name}/{model}"] = time.monotonic() + COOLDOWN


def _ordered(p: "Provider") -> list[str]:
    """The provider's models, those cooling down moved to the end (still tried if nothing else answers)."""
    now = time.monotonic()
    hot = [m for m in p.models if _cooling.get(f"{p.name}/{m}", 0) > now]
    return [m for m in p.models if m not in hot] + hot  # seconds worth waiting for the best model when the free tier says "try again in N s"
GEMINI_CHAT_HINTS = ["flash"]  # picks the newest non-lite "flash" model the key can see
STT_MODELS = ["whisper-large-v3", "whisper-large-v3-turbo"]
TTS_MODEL = "canopylabs/orpheus-arabic-saudi"
TTS_MAX_CHARS = 190
TERMS_URL = "https://console.groq.com/playground?model=canopylabs%2Forpheus-arabic-saudi"


class ServiceError(Exception):
    """Something the person using the app should read. str(exc) is a short code; `detail` is the provider's message."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.detail = detail


def _error_message(r) -> str:
    try:
        err = r.json().get("error", {})
        return str(err.get("message") or err)[:300] if isinstance(err, dict) else str(err)[:300]
    except Exception:  # noqa: BLE001 - any non-JSON body
        return (getattr(r, "text", "") or "")[:300]


def _retry_after(r) -> str:
    """Seconds the provider asks us to wait, as text ("" if it didn't say)."""
    value = (getattr(r, "headers", None) or {}).get("retry-after", "")
    try:
        return str(float(value))
    except (TypeError, ValueError):
        found = re.search(r"try again in ([\d.]+)s", getattr(r, "text", "") or "")
        return found.group(1) if found else ""


@dataclass
class Provider:
    name: str
    base: str
    key: str
    models: list[str] = field(default_factory=list)

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.key}"}


def _secret(name: str) -> str:
    try:
        import streamlit as st

        value = st.secrets.get(name, "")
    except Exception:  # no secrets file
        value = ""
    return str(value or os.environ.get(name, "") or "").strip()


def list_models(base: str, key: str, timeout: float = 8.0) -> list[str]:
    try:
        r = requests.get(f"{base}/models", headers={"Authorization": f"Bearer {key}"}, timeout=timeout)
        r.raise_for_status()
        return [m.get("id", "") for m in r.json().get("data", []) if isinstance(m, dict)]
    except (requests.RequestException, ValueError, AttributeError, TypeError):
        return []


def pick_groq_models(available: list[str]) -> list[str]:
    if not available:
        return list(GROQ_CHAT_MODELS)
    chosen = [m for m in GROQ_CHAT_MODELS if m in available]
    return chosen or list(GROQ_CHAT_MODELS)


def pick_gemini_models(available: list[str]) -> list[str]:
    ids = [m.removeprefix("models/") for m in available]
    flash = [m for m in ids if any(h in m for h in GEMINI_CHAT_HINTS)
             and not re.search(r"lite|image|tts|audio|live|embedding|thinking-exp", m)]

    def version(m: str) -> tuple:
        nums = re.findall(r"\d+(?:\.\d+)?", m)
        return tuple(float(n) for n in nums[:1]) + (("preview" not in m and "exp" not in m),)

    flash.sort(key=version, reverse=True)
    # Last resort: live testing found the main Flash models overloaded ("high demand") while Flash-Lite answered at once.
    lite = sorted((m for m in ids if re.search(r"flash-lite", m) and not re.search(r"image|tts|audio|live", m)),
                  key=version, reverse=True)
    return (flash[:2] or ["gemini-flash-latest"]) + lite[:1]


def prefer(chain: list[Provider], model: str) -> list[Provider]:
    """The same providers, with `model` tried first on Groq (each Groq model has its own daily allowance)."""
    return [Provider(p.name, p.base, p.key, [model, *[m for m in p.models if m != model]])
            if p.name == "Groq" else p for p in chain]


def check_chain(chain: list[Provider]) -> list[Provider]:
    return prefer(chain, GROQ_CHECK_MODEL)


def suggest_chain(chain: list[Provider]) -> list[Provider]:
    return prefer(chain, GROQ_SUGGEST_MODEL)


def providers(groq_key: str = "", gemini_key: str = "") -> list[Provider]:
    """Build the provider chain from explicit keys, then secrets/env."""
    out: list[Provider] = []
    gk = groq_key or _secret("GROQ_API_KEY")
    if gk:
        out.append(Provider("Groq", GROQ_BASE, gk, pick_groq_models(list_models(GROQ_BASE, gk))))
    mk = gemini_key or _secret("GEMINI_API_KEY")
    if mk:
        out.append(Provider("Gemini", GEMINI_BASE, mk, pick_gemini_models(list_models(GEMINI_BASE, mk))))
    return out


# ---------------------------------------------------------------- chat


def _strict_schema(model: type[BaseModel]) -> dict:
    """Pydantic schema -> strict JSON schema (all fields required, no extras, inlined refs)."""
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def fix(node):
        if isinstance(node, dict):
            if "$ref" in node:
                return fix(dict(defs[node["$ref"].split("/")[-1]]))
            # Drop the "title"/"default" keywords, but never a field that happens to be called "title".
            props = {k: fix(v) for k, v in node.get("properties", {}).items()}
            node = {k: fix(v) for k, v in node.items() if k not in ("title", "default", "properties")}
            if props:
                node["properties"] = props
            if node.get("type") == "object":
                node["additionalProperties"] = False
                node["required"] = list(node.get("properties", {}))
            return node
        if isinstance(node, list):
            return [fix(n) for n in node]
        return node

    return fix(schema)


def _extract_json(text: str) -> str:
    text = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if fence:
        return fence.group(1)
    start, end = text.find("{"), text.rfind("}")
    return text[start : end + 1] if start != -1 and end > start else text


def _post_chat(p: Provider, model: str, messages: list[dict], schema: type[BaseModel], strict: bool, timeout: float,
               effort: str = "low") -> str:
    # The free tier counts requested tokens against a per-minute budget, so ask only for what a turn needs.
    body: dict = {"model": model, "messages": messages, "temperature": 0.4, "max_tokens": 2500}
    if strict:
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": schema.__name__, "schema": _strict_schema(schema), "strict": True},
        }
    else:
        body["response_format"] = {"type": "json_object"}
    if p.name == "Groq" and model.startswith("openai/gpt-oss"):
        body["reasoning_effort"] = effort
    elif p.name == "Gemini":
        body["reasoning_effort"] = "low"  # it is the backup: answer quickly rather than think at length
        timeout = min(timeout, GEMINI_TIMEOUT)
    r = requests.post(f"{p.base}/chat/completions", headers=p.headers, json=body, timeout=timeout)
    if r.status_code == 429:
        raise ServiceError("rate_limited", _retry_after(r))
    if r.status_code in (401, 403):
        raise ServiceError("bad_key")
    if r.status_code in (500, 502, 503, 504):
        raise ServiceError("busy", _error_message(r))  # e.g. Gemini's "high demand": this model, not the request
    if r.status_code >= 400:
        raise ServiceError(f"http_{r.status_code}", _error_message(r))
    try:
        return r.json()["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, ValueError, TypeError) as exc:
        raise ServiceError("bad_response") from exc


def chat_json(chain: list[Provider], system: str, messages: list[dict], schema: type[T], timeout: float = 45.0,
              max_wait: float = MAX_WAIT, effort: str = "low") -> tuple[T, str]:
    """Ask for a reply matching `schema`. Walks providers/models until one succeeds.

    Returns (parsed object, "provider · model"). On a rate limit it waits up to `max_wait` seconds once for the same
    model before trying the next one. `effort` is the reasoning effort for models that take one.
    """
    if not chain:
        raise ServiceError("no_key")
    hint = (
        "\n\nRespond with a single JSON object that matches this schema exactly, no prose:\n"
        + json.dumps(_strict_schema(schema), ensure_ascii=False)
    )
    last = ServiceError("bad_response")
    for p in chain:
        give_up_provider = False
        for model in _ordered(p):
            waited = False
            strict_modes = [True, False]
            while strict_modes:
                strict = strict_modes[0]  # strict schema first, then JSON mode + schema in prompt
                sys_msg = system if strict else system + hint
                try:
                    raw = _post_chat(p, model, [{"role": "system", "content": sys_msg}, *messages], schema, strict, timeout, effort)
                    return schema.model_validate_json(_extract_json(raw)), f"{p.name} · {model}"
                except requests.Timeout:
                    last = ServiceError("busy", "timed out")
                    _cool(p, model)
                    break  # an overloaded model can hang: try the next one rather than wait again
                except requests.RequestException:
                    last, give_up_provider = ServiceError("network"), True
                    break
                except ServiceError as exc:
                    last = exc
                    if str(exc) == "bad_key":
                        give_up_provider = True
                        break
                    if str(exc) == "busy":
                        _cool(p, model)
                        break  # the other JSON mode would meet the same overloaded model
                    if str(exc) == "rate_limited":
                        wait = float(exc.detail or 0)
                        if not waited and 0 < wait <= max_wait:  # a short pause beats a weaker model
                            waited = True
                            time.sleep(wait + 0.3)
                            continue
                        break  # try the next model
                except (ValidationError, ValueError):
                    last = ServiceError("bad_response")
                strict_modes.pop(0)
            if give_up_provider:
                break
    raise last


# ---------------------------------------------------------------- speech


def transcribe(chain: list[Provider], audio: bytes, filename: str = "speech.wav", timeout: float = 40.0) -> str:
    groq = next((p for p in chain if p.name == "Groq"), None)
    if not groq:
        raise ServiceError("no_stt")
    last: Exception = ServiceError("stt_failed")
    for model in STT_MODELS:
        try:
            r = requests.post(
                f"{groq.base}/audio/transcriptions",
                headers=groq.headers,
                files={"file": (filename, audio, "audio/wav")},
                data={"model": model, "language": "ar", "response_format": "json", "temperature": "0"},
                timeout=timeout,
            )
            if r.status_code == 429:
                last = ServiceError("rate_limited")
                continue
            if r.status_code in (401, 403):
                raise ServiceError("bad_key", _error_message(r))
            r.raise_for_status()
            return str(r.json().get("text") or "").strip()
        except (requests.RequestException, ValueError, AttributeError, TypeError):
            last = ServiceError("stt_failed")
    raise last


def chunk_for_tts(text: str, limit: int = TTS_MAX_CHARS) -> list[str]:
    parts = re.split(r"(?<=[.!؟?،,؛])\s+", (text or "").strip())
    chunks: list[str] = []
    cur = ""
    for part in parts:
        while len(part) > limit:  # very long clause: cut at a space
            cut = part.rfind(" ", 0, limit)
            cut = cut if cut > 0 else limit
            chunks.append(part[:cut].strip())
            part = part[cut:].strip()
        if len(cur) + len(part) + 1 <= limit:
            cur = f"{cur} {part}".strip()
        else:
            if cur:
                chunks.append(cur)
            cur = part
    if cur:
        chunks.append(cur)
    return [c for c in chunks if c]


def join_wavs(blobs: list[bytes]) -> bytes:
    if len(blobs) == 1:
        return blobs[0]
    out = io.BytesIO()
    params = None
    with wave.open(out, "wb") as w:
        for b in blobs:
            with wave.open(io.BytesIO(b), "rb") as r:
                if params is None:
                    params = r.getparams()
                    w.setparams(params)
                w.writeframes(r.readframes(r.getnframes()))
    return out.getvalue()


def speak(chain: list[Provider], text: str, voice: str, timeout: float = 30.0) -> bytes:
    """Saudi-Arabic speech for `text` (WAV bytes). Raises ServiceError if unavailable."""
    groq = next((p for p in chain if p.name == "Groq"), None)
    if not groq:
        raise ServiceError("no_tts", "The Saudi voice needs a Groq key.")
    blobs = []
    for chunk in chunk_for_tts(text):
        try:
            r = requests.post(
                f"{groq.base}/audio/speech",
                headers=groq.headers,
                json={"model": TTS_MODEL, "input": chunk, "voice": voice.lower(), "response_format": "wav"},
                timeout=timeout,
            )
        except requests.RequestException as exc:
            raise ServiceError("tts_failed", "Couldn't reach Groq's speech service.") from exc
        if r.status_code >= 400:
            msg = _error_message(r)
            if "terms" in msg.lower():
                raise ServiceError("tts_terms", TERMS_URL)
            if r.status_code == 429:
                raise ServiceError("tts_busy", "Groq's speech service is busy for a moment.")
            # 400/401/403/404 won't fix themselves by trying again with the same key
            code = "tts_off" if r.status_code in (400, 401, 403, 404) else "tts_failed"
            raise ServiceError(code, f"Groq said ({r.status_code}): {msg}")
        if not r.content.startswith(b"RIFF"):
            raise ServiceError("tts_failed", "Groq's speech service returned something that isn't audio.")
        blobs.append(r.content)
    if not blobs:
        raise ServiceError("tts_failed", "There was nothing to read aloud.")
    try:
        return join_wavs(blobs)
    except (wave.Error, EOFError, ValueError) as exc:
        raise ServiceError("tts_failed", "The Saudi voice came back in a form that couldn't be played.") from exc
