import hashlib
import logging
import math
import re

logger = logging.getLogger(__name__)

EMBEDDING_DIM = 768


def chunk_text(text: str, max_words: int = 350, overlap_words: int = 50) -> list[str]:
    """Split text into overlapping chunks (~300-500 tokens)."""
    words = text.split()
    if not words:
        return []
    if len(words) <= max_words:
        return [" ".join(words)]

    chunks: list[str] = []
    step = max(1, max_words - overlap_words)
    for start in range(0, len(words), step):
        slice_words = words[start : start + max_words]
        chunks.append(" ".join(slice_words))
        if start + max_words >= len(words):
            break
    return chunks


def _deterministic_hash_embedding(text: str, dim: int = EMBEDDING_DIM) -> list[float]:
    """
    Lightweight deterministic bag-of-ngrams embedding fallback (768-dim, unit-normalized)
    when Gemini API key is not configured or in offline test runs.
    """
    vec = [0.0] * dim
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    if not tokens:
        return vec
    for tok in tokens:
        digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "little") % dim
        sign = 1.0 if (digest[4] % 2 == 0) else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [round(v / norm, 6) for v in vec]


def embed_text(
    text: str,
    api_key: str = "",
    model: str = "text-embedding-004",
    llm_enabled: bool = True,
) -> list[float]:
    """Generate a 768-dim embedding via Gemini API, or deterministic fallback if offline."""
    if llm_enabled and api_key:
        try:
            from google import genai

            client = genai.Client(api_key=api_key)
            res = client.models.embed_content(model=model, contents=text[:8000])
            if res and getattr(res, "embeddings", None):
                values = list(res.embeddings[0].values)
                if len(values) == EMBEDDING_DIM:
                    return values
        except Exception as exc:
            logger.warning("Gemini embedding failed, using local fallback: %s", exc)

    return _deterministic_hash_embedding(text)


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)
