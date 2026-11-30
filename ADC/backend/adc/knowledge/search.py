from collections import Counter
from heapq import nlargest
import re
from unicodedata import normalize

from adc.common.http import ApiProblem
from adc.knowledge.embeddings import embed_query, encode_vector
from adc.knowledge.models import KnowledgeChunk, KnowledgeDocument
from adc.knowledge.permissions import for_reading


MIN_SIMILARITY = 0.45
SAFE_TEXT = re.compile(
    r"(?<!\d)1[3-9](?:[ -]?\d){9}(?!\d)|(?<!\d)\d{17}[\dXx](?!\d)|"
    r"sk-[A-Za-z0-9_-]{12,}|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|"
    r"(?:(?:患者|病人)(?:姓名|住址|编号)|病历号|身份证号|预约编号)\s*[:：=]\s*[^\s，。；、,;]+|"
    r"(?:主诉|现病史|既往史|过敏史|过敏药物|诊疗记录)\s*[:：=]\s*[^\n。；;]+",
    re.IGNORECASE,
)


def safe_excerpt(text):
    return SAFE_TEXT.sub("[已省略个人资料或凭据]", normalize("NFKC", text))


def available_chunks(principal, clinics=None, category=None):
    documents = for_reading(KnowledgeDocument.objects.filter(
        is_current=True, status=KnowledgeDocument.Status.READY,
    ), principal, clinics)
    if category is not None:
        documents = documents.filter(category=category)
    return KnowledgeChunk.objects.filter(document_id__in=documents.values("id"))


def visible_chunk_ids(principal, ids):
    if not ids:
        return set()
    return set(available_chunks(principal).filter(pk__in=ids).values_list("pk", flat=True))


def source_data(chunk, *, for_model=False):
    document = chunk.document
    clean = safe_excerpt if for_model else str
    return {
        "id": f"kb-{chunk.pk}", "chunk_id": chunk.pk, "title": clean(document.title),
        "filename": clean(document.filename), "category": document.category, "version": f"V{document.version}",
        "reference": f"/advisor/knowledge/chunks/{chunk.pk}", "summary": clean(chunk.text),
        "heading": clean(chunk.heading), "location_kind": chunk.location_kind, "location_number": chunk.location_number,
        "clinic_ids": document.clinic_ids,
    }


def source_for(principal, chunk_id):
    chunk = available_chunks(principal).select_related("document").defer(
        "embedding", "document__original",
    ).filter(pk=chunk_id).first()
    if chunk is None:
        raise ApiProblem(404, "NOT_FOUND", "该知识来源已不可访问或已从知识库中下线。")
    return source_data(chunk)


def matching_vectors(query, candidates):
    import numpy as np

    target = np.frombuffer(encode_vector(embed_query(query)), dtype="<f4")
    for chunk_id, document_id, packed in candidates.values_list("id", "document_id", "embedding").iterator(chunk_size=128):
        if len(packed) != target.nbytes:
            continue
        score = float(np.dot(np.frombuffer(packed, dtype="<f4"), target))
        if score >= MIN_SIMILARITY:
            yield (score, chunk_id, document_id)


def retrieve_uploaded(principal, query, *, clinics=None, category=None, limit=5):
    query = safe_excerpt(query).strip()[:400]
    candidates = available_chunks(principal, clinics, category)
    if not query or not candidates.exists():
        return []
    ranked = nlargest(limit * 5, matching_vectors(query, candidates))
    counts = Counter()
    choice = []
    for _, chunk_id, document_id in ranked:
        if counts[document_id] < 2:
            choice.append(chunk_id)
            counts[document_id] += 1
        if len(choice) >= limit:
            break
    chunks = candidates.filter(pk__in=choice).select_related("document").defer("embedding", "document__original").in_bulk()
    return [source_data(chunks[chunk_id], for_model=True) for chunk_id in choice if chunk_id in chunks]
