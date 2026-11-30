from hashlib import sha256
from pathlib import PurePosixPath

from django.db import IntegrityError, transaction
from django.db.models import Count
from django.urls import path
from rest_framework import serializers
from rest_framework.decorators import api_view

from adc.common.http import ApiProblem, success, translate_integrity_error
from adc.common.serializers import values
from adc.identity.models import Clinic
from adc.knowledge.locking import lock_document_group
from adc.knowledge.models import KnowledgeDocument
from adc.knowledge.permissions import for_management, management_scope, validate_document_clinics
from adc.knowledge.search import source_for


MAX_FILE_BYTES = 12 * 1024 * 1024
FILE_SUFFIXES = {".pdf", ".docx", ".pptx", ".txt", ".md"}
QUEUED = {KnowledgeDocument.Status.PENDING, KnowledgeDocument.Status.PROCESSING}
PAGE_SIZE = 24
DUPLICATE = {"adc_kb_scope_digest_unique": ("DUPLICATE_KNOWLEDGE_FILE", "同一适用范围已有相同文件。")}


class Metadata(serializers.Serializer):
    title = serializers.CharField(max_length=180)
    category = serializers.ChoiceField(choices=KnowledgeDocument.Category.values)
    clinic_ids = serializers.JSONField(required=False)
    version_note = serializers.CharField(max_length=500, required=False, allow_blank=True)

    def validate_clinic_ids(self, value):
        if not isinstance(value, list) or len(value) > 100 or any(type(item) is not int or not 0 < item < 2**63 for item in value):
            raise serializers.ValidationError("请选择适用门店。")
        return value


class Upload(Metadata):
    title = serializers.CharField(max_length=180, required=False, allow_blank=True)
    file = serializers.FileField(max_length=255)


class PageQuery(serializers.Serializer):
    page = serializers.IntegerField(min_value=1, max_value=1000, default=1)


def fingerprint(ids):
    return sha256(",".join(map(str, ids)).encode("ascii")).hexdigest()


def documents_for(scope):
    return for_management(KnowledgeDocument.objects.defer("original"), scope)


def get_document(query, document_id):
    document = query.filter(pk=document_id).first()
    if document is None:
        raise ApiProblem(404, "NOT_FOUND", "找不到可访问的知识文件。")
    return document


def present(document):
    return {
        "id": str(document.pk), "document_group": str(document.document_group), "version": document.version,
        "title": document.title, "filename": document.filename, "category": document.category,
        "clinic_ids": document.clinic_ids, "version_note": document.version_note,
        "size": document.size, "status": document.status, "progress": document.progress,
        "error": document.error, "chunk_count": document.chunk_count, "is_current": document.is_current,
        "created_at": document.created_at.isoformat(), "changed_at": document.changed_at.isoformat(),
    }


def guard_idle(document):
    if document.status in QUEUED:
        raise ApiProblem(409, "KNOWLEDGE_PROCESSING", "当前版本正在处理，请稍后再维护。")


def locked_group(scope, document_id):
    document = get_document(documents_for(scope), document_id)
    lock_document_group(document.document_group)
    versions = list(KnowledgeDocument.objects.defer("original").select_for_update()
                    .filter(document_group=document.document_group).order_by("-version"))
    editable_ids = set(documents_for(scope).filter(document_group=document.document_group).values_list("pk", flat=True))
    if document.pk not in editable_ids:
        raise ApiProblem(404, "NOT_FOUND", "找不到可访问的知识文件。")
    return next(version for version in versions if version.pk == document.pk), versions, editable_ids


def accept_upload(request, scope, document_id=None):
    data = values(Upload, request.data)
    file = data.pop("file")
    filename = PurePosixPath(file.name.replace("\\", "/")).name
    if PurePosixPath(filename).suffix.lower() not in FILE_SUFFIXES:
        raise ApiProblem(400, "VALIDATION_ERROR", "请选择 PDF、DOCX、PPTX、TXT 或 MD 文件。")
    if not 0 < file.size <= MAX_FILE_BYTES:
        raise ApiProblem(400, "VALIDATION_ERROR", "单个文件应在 12 MB 以内，且不能为空。")
    payload = file.read(MAX_FILE_BYTES + 1)
    if len(payload) != file.size:
        raise ApiProblem(400, "VALIDATION_ERROR", "文件不完整，请重新上传。")
    clinic_ids = validate_document_clinics(data.get("clinic_ids", []), scope)
    data.update(
        clinic_ids=clinic_ids, scope_key=fingerprint(clinic_ids), original=payload,
        sha256=sha256(payload).hexdigest(), filename=filename, size=file.size,
        title=data.get("title") or PurePosixPath(filename).stem[:180], created_by=request.user.account_id,
    )
    try:
        with transaction.atomic(using="runtime"):
            if document_id:
                document, versions, editable_ids = locked_group(scope, document_id)
                if versions[0].pk not in editable_ids or any(row.is_current and row.pk not in editable_ids for row in versions):
                    raise ApiProblem(403, "PERMISSION_DENIED", "无法维护该文件的最新版本。")
                for version in versions:
                    guard_idle(version)
                data.update(document_group=document.document_group, version=versions[0].version + 1)
            return KnowledgeDocument.objects.create(**data)
    except IntegrityError as error:
        raise translate_integrity_error(error, DUPLICATE) from None


@api_view(["GET", "POST"])
def documents(request):
    scope = management_scope(request.user)
    if request.method == "POST":
        return success(present(accept_upload(request, scope)), status_code=202)
    page = values(PageQuery, request.query_params)["page"]
    query = documents_for(scope)
    counts = {row["status"]: row["amount"] for row in query.values("status").annotate(amount=Count("id"))}
    clinics = Clinic.objects.filter(status="ACTIVE")
    if scope is not None:
        clinics = clinics.filter(pk__in=scope)
    return success({
        "overview": {"total": sum(counts.values()), "ready": counts.get("READY", 0),
                     "processing": counts.get("PENDING", 0) + counts.get("PROCESSING", 0), "failed": counts.get("FAILED", 0)},
        "documents": [present(document) for document in query.order_by("-created_at", "-pk")[(page - 1) * PAGE_SIZE:page * PAGE_SIZE]],
        "clinic_options": [{"id": clinic.pk, "name": clinic.clinic_name} for clinic in clinics.order_by("clinic_name")],
        "can_share_all": scope is None, "page": page, "page_size": PAGE_SIZE,
    })


@api_view(["GET", "PATCH", "DELETE"])
def document_detail(request, document_id):
    scope = management_scope(request.user)
    if request.method == "GET":
        document = get_document(documents_for(scope), document_id)
        page = values(PageQuery, request.query_params)["page"]
        chunks = document.chunks.order_by("position").values("id", "text", "heading", "location_kind", "location_number")
        return success({**present(document), "chunks": list(chunks[(page - 1) * PAGE_SIZE:page * PAGE_SIZE]),
                        "chunk_page": page, "chunk_page_size": PAGE_SIZE})
    try:
        with transaction.atomic(using="runtime"):
            document, _, _ = locked_group(scope, document_id)
            guard_idle(document)
            if request.method == "DELETE":
                document.delete()
                return success(status_code=204)
            fields = values(Metadata, request.data, partial=True)
            if "clinic_ids" in fields:
                fields["clinic_ids"] = validate_document_clinics(fields["clinic_ids"], scope)
                fields["scope_key"] = fingerprint(fields["clinic_ids"])
            for field, value in fields.items():
                setattr(document, field, value)
            document.save(update_fields=[*fields, "changed_at"])
            return success(present(document))
    except IntegrityError as error:
        raise translate_integrity_error(error, DUPLICATE) from None


@api_view(["POST"])
def new_version(request, document_id):
    return success(present(accept_upload(request, management_scope(request.user), document_id)), status_code=202)


@api_view(["POST"])
def change_status(request, document_id, *, reparse):
    scope = management_scope(request.user)
    with transaction.atomic(using="runtime"):
        document, versions, _ = locked_group(scope, document_id)
        if reparse:
            if document.pk != versions[0].pk or any(version.status in QUEUED for version in versions):
                raise ApiProblem(409, "KNOWLEDGE_PROCESSING", "只能重新解析最新且未在处理中的版本。")
            document.status, document.progress = KnowledgeDocument.Status.PENDING, 0
        else:
            document.status, document.progress = KnowledgeDocument.Status.DISABLED, 0
            document.is_current = False
        document.error = ""
        document.processing_token = None
        document.save(update_fields=["status", "progress", "is_current", "error", "processing_token", "changed_at"])
    return success(present(document), status_code=202 if reparse else 200)


@api_view(["GET"])
def knowledge_source(request, chunk_id):
    return success(source_for(request.user, chunk_id))


urlpatterns = [
    path("chunks/<int:chunk_id>", knowledge_source),
    path("documents", documents),
    path("documents/<uuid:document_id>", document_detail),
    path("documents/<uuid:document_id>/versions", new_version),
    path("documents/<uuid:document_id>/reparse", change_status, {"reparse": True}),
    path("documents/<uuid:document_id>/disable", change_status, {"reparse": False}),
]
