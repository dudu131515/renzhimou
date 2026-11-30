from functools import lru_cache
from math import isfinite, sqrt
from struct import pack


MODEL_NAME = "BAAI/bge-small-zh-v1.5"


@lru_cache(maxsize=1)
def embedding_model():
    from fastembed import TextEmbedding

    return TextEmbedding(MODEL_NAME, threads=1)


def embed_passages(texts):
    return embedding_model().embed(texts, batch_size=16)


def embed_query(text):
    return next(iter(embedding_model().query_embed(text)))


def encode_vector(values):
    vector = [float(value) for value in values]
    if not vector or not all(isfinite(value) for value in vector):
        raise ValueError("invalid embedding")
    norm = sqrt(sum(value * value for value in vector))
    if not norm:
        raise ValueError("empty embedding")
    return pack(f"<{len(vector)}f", *(value / norm for value in vector))
