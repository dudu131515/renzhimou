from datetime import timedelta
import logging
from uuid import uuid4

from django.db import transaction
from django.utils.timezone import now

from adc.knowledge.embeddings import embed_passages, encode_vector
from adc.knowledge.locking import lock_document_group
from adc.knowledge.models import KnowledgeChunk, KnowledgeDocument
from adc.knowledge.parsing import ParseProblem, parse_document


logger = logging.getLogger(__name__)
Status = KnowledgeDocument.Status
PROCESSING_LEASE = timedelta(minutes=15)


def next_document():
    with transaction.atomic(using="runtime"):
        documents = KnowledgeDocument.objects
        documents.filter(status=Status.PROCESSING, changed_at__lt=now() - PROCESSING_LEASE).update(
            status=Status.PENDING, progress=0, processing_token=None, changed_at=now(),
        )
        document = documents.select_for_update(skip_locked=True).filter(status=Status.PENDING).order_by("created_at").first()
        if document:
            document.processing_token = uuid4()
            document.status, document.progress = Status.PROCESSING, 12
            document.save(update_fields=["processing_token", "status", "progress", "changed_at"])
    return document


def working(document):
    return KnowledgeDocument.objects.filter(pk=document.pk, status=Status.PROCESSING, processing_token=document.processing_token)


def index_document(document):
    sections = parse_document(bytes(document.original), document.filename)
    if not working(document).update(progress=45, changed_at=now()):
        return
    vectors = embed_passages(["\n".join(filter(None, (document.title, section.heading, section.text))) for section in sections])
    chunks = []
    for position, (section, vector) in enumerate(zip(sections, vectors, strict=True), 1):
        chunks.append(KnowledgeChunk(
            document=document, position=position, text=section.text, heading=section.heading,
            location_kind=section.kind, location_number=section.number, embedding=encode_vector(vector),
        ))
        if position % 16 == 0 and not working(document).update(progress=45 + position * 50 // len(sections), changed_at=now()):
            return
    with transaction.atomic(using="runtime"):
        lock_document_group(document.document_group)
        group = KnowledgeDocument.objects.defer("original").select_for_update().filter(document_group=document.document_group)
        versions = list(group.order_by("-version"))
        if not any(row.pk == document.pk and row.status == Status.PROCESSING and row.processing_token == document.processing_token
                   for row in versions):
            return
        if versions[0].version > document.version:
            working(document).update(
                status=Status.READY if document.is_current and document.chunk_count else Status.DISABLED,
                progress=100 if document.chunk_count else 0, processing_token=None, changed_at=now(),
            )
            return
        group_values = KnowledgeDocument.objects.filter(document_group=document.document_group)
        group_values.filter(is_current=True).exclude(pk=document.pk).update(
            status=Status.DISABLED, is_current=False, changed_at=now(),
        )
        document.chunks.all().delete()
        KnowledgeChunk.objects.bulk_create(chunks, batch_size=100)
        working(document).update(
            status=Status.READY, progress=100, chunk_count=len(chunks), is_current=True,
            processing_token=None, error="", changed_at=now(),
        )


def process_next():
    document = next_document()
    if document is None:
        return False
    try:
        index_document(document)
    except ParseProblem as error:
        working(document).update(status=Status.FAILED, error=str(error)[:240], processing_token=None, changed_at=now())
    except Exception as error:
        logger.error("Knowledge ingestion %s failed with %s", document.pk, type(error).__name__)
        working(document).update(
            status=Status.FAILED, error="文字已交给入库服务，但索引未完成。请检查向量模型后重新解析。",
            processing_token=None, changed_at=now(),
        )
    return True
