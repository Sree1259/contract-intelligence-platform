"""LLM + embedding provider.

Uses Google Gemini (google-genai SDK) when GOOGLE_API_KEY is set, otherwise a
deterministic mock so the whole platform runs offline. Every agent passes a
`fallback` callable, so a Gemini error (quota, malformed JSON) degrades to the
heuristic path instead of failing the analysis run.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
from typing import Any, Callable

from app.config import get_settings

log = logging.getLogger(__name__)

_WORD = re.compile(r"[a-z][a-z0-9\-]+")
_STOP = set(
    "the a an of to and or in on for by with is are be shall will may any all this that such "
    "its it as at from under upon than other each which party parties agreement".split()
)
# light normalisation so the mock embedding captures some synonymy
_SYNONYMS = {
    "terminate": "termination", "terminated": "termination", "terminates": "termination",
    "indemnify": "indemnification", "indemnity": "indemnification", "indemnifies": "indemnification",
    "liable": "liability", "liabilities": "liability",
    "confidential": "confidentiality", "nondisclosure": "confidentiality", "non-disclosure": "confidentiality",
    "pay": "payment", "payments": "payment", "fees": "payment", "fee": "payment", "invoice": "payment",
    "invoices": "payment", "paid": "payment",
    "renew": "renewal", "renews": "renewal", "renewed": "renewal",
    "law": "governing", "laws": "governing", "jurisdiction": "governing",
    "arbitration": "dispute", "disputes": "dispute",
    "warrants": "warranty", "warranties": "warranty",
    "intellectual": "ip", "copyright": "ip", "patent": "ip", "patents": "ip",
    "personal": "data", "gdpr": "data", "privacy": "data",
    "compete": "non-compete", "competing": "non-compete", "solicit": "non-solicit",
    "assign": "assignment", "assigns": "assignment",
}


def _tokens(text: str) -> list[str]:
    toks = [t for t in _WORD.findall(text.lower()) if t not in _STOP]
    return [_SYNONYMS.get(t, t) for t in toks]


def mock_embed(text: str, dim: int) -> list[float]:
    vec = [0.0] * dim
    toks = _tokens(text)
    feats = toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:])]
    for f in feats:
        h = int(hashlib.md5(f.encode()).hexdigest(), 16)
        idx = h % dim
        sign = 1.0 if (h >> 8) & 1 else -1.0
        vec[idx] += sign * (1.0 if "_" not in f else 0.5)
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


def _extract_json(text: str) -> Any:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?", "", text).rstrip("`").strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"(\{.*\}|\[.*\])", text, re.S)
        if m:
            return json.loads(m.group(1))
        raise


class LLMProvider:
    def __init__(self) -> None:
        s = get_settings()
        self.settings = s
        self.client = None
        want_gemini = s.llm_provider == "gemini" or (s.llm_provider == "auto" and s.google_api_key)
        if want_gemini and s.google_api_key:
            try:
                from google import genai

                self.client = genai.Client(api_key=s.google_api_key)
            except Exception as exc:  # pragma: no cover
                log.warning("Gemini client unavailable, using mock LLM: %s", exc)
        self.name = "gemini" if self.client else "mock"

    @property
    def is_mock(self) -> bool:
        return self.client is None

    # ------------------------------------------------------------ generation
    def generate_text(self, prompt: str, fallback: Callable[[], str], system: str | None = None) -> str:
        if self.is_mock:
            return fallback()
        try:
            from google.genai import types

            resp = self.client.models.generate_content(
                model=self.settings.gemini_model,
                contents=prompt,
                config=types.GenerateContentConfig(system_instruction=system, temperature=0.2),
            )
            return (resp.text or "").strip() or fallback()
        except Exception as exc:
            log.warning("Gemini generate_text failed, using fallback: %s", exc)
            return fallback()

    def generate_json(self, prompt: str, fallback: Callable[[], Any], system: str | None = None) -> Any:
        if self.is_mock:
            return fallback()
        try:
            from google.genai import types

            resp = self.client.models.generate_content(
                model=self.settings.gemini_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system,
                    temperature=0.1,
                    response_mime_type="application/json",
                ),
            )
            return _extract_json(resp.text or "")
        except Exception as exc:
            log.warning("Gemini generate_json failed, using fallback: %s", exc)
            return fallback()

    # ------------------------------------------------------------ embeddings
    def embed(self, texts: list[str]) -> list[list[float]]:
        dim = self.settings.embedding_dim
        if self.is_mock or not texts:
            return [mock_embed(t, dim) for t in texts]
        try:
            from google.genai import types

            out: list[list[float]] = []
            for i in range(0, len(texts), 50):
                batch = [t[:8000] for t in texts[i : i + 50]]
                resp = self.client.models.embed_content(
                    model=self.settings.gemini_embedding_model,
                    contents=batch,
                    config=types.EmbedContentConfig(output_dimensionality=dim),
                )
                out.extend([list(e.values) for e in resp.embeddings])
            return out
        except Exception as exc:
            log.warning("Gemini embedding failed, using mock embeddings: %s", exc)
            return [mock_embed(t, dim) for t in texts]


_provider: LLMProvider | None = None


def get_llm() -> LLMProvider:
    global _provider
    if _provider is None:
        _provider = LLMProvider()
    return _provider
