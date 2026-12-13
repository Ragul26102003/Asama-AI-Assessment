"""Embedding generation providers (Sentence Transformers & OpenAI-compatible APIs)."""

import asyncio
import math
from functools import lru_cache
from typing import Protocol

import httpx

from backend.app.core.config.settings import Settings, is_configured_value


class EmbeddingProviderError(RuntimeError):
    """Raised when embedding generation fails or violates dimension constraints."""


def l2_normalize(vector: list[float]) -> list[float]:
    """Normalize a vector to unit L2 norm for cosine similarity."""
    norm = math.sqrt(sum(v * v for v in vector))
    if norm == 0.0:
        return vector
    return [v / norm for v in vector]


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Compute cosine similarity between two equal-length vectors."""
    if len(vec_a) != len(vec_b) or not vec_a:
        raise ValueError(
            f"Vector dimension mismatch: {len(vec_a)} vs {len(vec_b)}"
        )
    dot = sum(a * b for a, b in zip(vec_a, vec_b, strict=True))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return max(-1.0, min(1.0, dot / (norm_a * norm_b)))


class BaseEmbeddingProvider(Protocol):
    """Protocol for text embedding providers."""

    async def embed_text(self, text: str) -> list[float]:
        """Generate a normalized embedding vector matching configured dimension."""


@lru_cache(maxsize=2)
def _load_sentence_transformer(model_name: str, device: str):
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(model_name, device=device)


class ConfiguredEmbeddingProvider:
    """Embedding provider supporting Sentence Transformers and OpenAI-compatible APIs."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _validate_dimension(self, vector: list[float]) -> list[float]:
        expected = self.settings.embedding_dimension
        if len(vector) != expected:
            raise EmbeddingProviderError(
                f"Embedding dimension mismatch: expected {expected}, got {len(vector)}. "
                f"Ensure EMBEDDING_MODEL matches EMBEDDING_DIMENSION={expected}."
            )
        return l2_normalize([float(x) for x in vector])

    async def embed_text(self, text: str) -> list[float]:
        cleaned = text.strip()
        if not cleaned:
            raise EmbeddingProviderError("Cannot generate embedding for empty text.")

        provider = self.settings.embedding_provider.lower()
        if provider == "openai":
            return await self._embed_openai(cleaned)
        if provider == "sentence_transformers":
            return await self._embed_sentence_transformers(cleaned)
        raise EmbeddingProviderError(f"Unsupported EMBEDDING_PROVIDER '{provider}'.")

    async def _embed_sentence_transformers(self, text: str) -> list[float]:
        def _encode() -> list[float]:
            model = _load_sentence_transformer(
                self.settings.embedding_model_name,
                self.settings.embedding_device,
            )
            vec = model.encode(text, normalize_embeddings=True)
            return vec.tolist()

        try:
            raw_vector = await asyncio.to_thread(_encode)
        except Exception as exc:
            raise EmbeddingProviderError(
                f"SentenceTransformers embedding failed for '{self.settings.embedding_model_name}': {exc}"
            ) from exc
        return self._validate_dimension(raw_vector)

    async def _embed_openai(self, text: str) -> list[float]:
        if not is_configured_value(self.settings.openai_api_key):
            raise EmbeddingProviderError(
                "OPENAI_API_KEY must be configured when EMBEDDING_PROVIDER=openai."
            )

        payload: dict[str, object] = {
            "input": text,
            "model": self.settings.embedding_model_name,
        }
        if "text-embedding-3" in self.settings.embedding_model_name:
            payload["dimensions"] = self.settings.embedding_dimension

        headers = {
            "Authorization": f"Bearer {self.settings.openai_api_key}",
            "Content-Type": "application/json",
        }
        try:
            async with httpx.AsyncClient(timeout=self.settings.ai_request_timeout_seconds) as client:
                response = await client.post(
                    f"{self.settings.openai_base_url.rstrip('/')}/embeddings",
                    headers=headers,
                    json=payload,
                )
                response.raise_for_status()
                data = response.json()
                raw_vector = data["data"][0]["embedding"]
        except (httpx.HTTPError, KeyError, IndexError, TypeError) as exc:
            raise EmbeddingProviderError(f"OpenAI embedding request failed: {exc}") from exc

        return self._validate_dimension(raw_vector)
