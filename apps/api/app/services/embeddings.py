"""Embedding provider configuration and bounded batch response validation."""
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import math

import httpx

ENDPOINTS = {
    "openrouter": "https://openrouter.ai/api/v1/embeddings",
    "openai": "https://api.openai.com/v1/embeddings",
}


@dataclass(frozen=True)
class EmbeddingConfig:
    provider: str = "openrouter"
    model: str = "openai/text-embedding-3-small"
    dimensions: int = 1536
    version: str = "openrouter-v1"

    def __post_init__(self):
        if (self.provider not in ENDPOINTS or not 1 <= len(self.model) <= 200
                or not 1 <= self.dimensions <= 2000 or not 1 <= len(self.version) <= 100):
            raise ValueError("Invalid embedding configuration")

    @property
    def key(self):
        return self.provider,self.model,self.dimensions,self.version

    @classmethod
    def from_settings(cls, settings):
        return cls(settings.embedding_provider,settings.embedding_model,
                   settings.embedding_dimensions,settings.embedding_version)

    def credential(self, settings):
        return settings.openrouter_api_key if self.provider == "openrouter" else settings.openai_api_key


class PartialEmbeddingBatch(ValueError):
    """Validated vectors are safe to checkpoint even if other entries failed."""
    def __init__(self, vectors):
        super().__init__("Incomplete embedding batch")
        self.vectors = vectors


def retry_after_seconds(response):
    value = response.headers.get("Retry-After","").strip()
    if value.isascii() and value.isdecimal():
        return min(int(value[:10]),3600)
    try:
        deadline = parsedate_to_datetime(value)
        if deadline.tzinfo is not None:
            return max(0,min(3600,math.ceil((deadline-datetime.now(timezone.utc)).total_seconds())))
    except (ValueError, TypeError, OverflowError):
        pass
    return 0


def request_embeddings(client, key, texts, config=EmbeddingConfig()):
    response = client.post(ENDPOINTS[config.provider],
        headers={"Authorization":f"Bearer {key}"},
        json={"model":config.model,"dimensions":config.dimensions,"input":texts})
    response.raise_for_status()
    payload = response.json()
    rows = payload.get("data") if isinstance(payload,dict) else None
    aliases = {config.model}
    if config.provider=="openrouter" and config.model.startswith("openai/"):
        aliases.add(config.model.removeprefix("openai/"))
    if not isinstance(rows,list) or payload.get("model") not in aliases:
        raise PartialEmbeddingBatch({})
    vectors,seen = {},set()
    for row in rows:
        if not isinstance(row,dict):
            continue
        index,vector = row.get("index"),row.get("embedding")
        if type(index) is not int or not 0 <= index < len(texts):
            continue
        if index in seen:
            vectors.pop(index,None)
            continue
        seen.add(index)
        if (isinstance(vector,list) and len(vector)==config.dimensions
                and all(type(value) in (float,int) and math.isfinite(value) for value in vector)
                and any(vector)):
            vectors[index]=vector
    if len(vectors)!=len(texts):
        raise PartialEmbeddingBatch(vectors)
    return [vectors[index] for index in range(len(texts))]


def group_input_texts(rows):
    """Map each distinct exact input string to all matching chunks."""
    grouped = {}
    for chunk_id,text in rows:
        grouped.setdefault(text,[]).append(chunk_id)
    return grouped
