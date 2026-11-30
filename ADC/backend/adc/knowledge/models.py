from uuid import uuid4

from django.db import models


class KnowledgeDocument(models.Model):
    class Category(models.TextChoices):
        RULES = "RULES", "业务规则"
        MANAGEMENT = "MANAGEMENT", "经营管理制度"
        WORKFLOW = "WORKFLOW", "业务操作流程"
        METRICS = "METRICS", "经营指标定义"
        REFERENCE = "REFERENCE", "培训与参考资料"
        OTHER = "OTHER", "其他"

    class Status(models.TextChoices):
        PENDING = "PENDING", "待处理"
        PROCESSING = "PROCESSING", "解析中"
        READY = "READY", "已入库"
        FAILED = "FAILED", "解析失败"
        DISABLED = "DISABLED", "已停用"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    document_group = models.UUIDField(default=uuid4, editable=False)
    version = models.PositiveIntegerField(default=1)
    title = models.CharField(max_length=180)
    filename = models.CharField(max_length=255)
    category = models.CharField(max_length=16, choices=Category.choices)
    clinic_ids = models.JSONField(default=list)
    scope_key = models.CharField(max_length=64)
    version_note = models.CharField(max_length=500, blank=True)
    original = models.BinaryField(editable=False)
    sha256 = models.CharField(max_length=64)
    size = models.PositiveIntegerField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    progress = models.PositiveSmallIntegerField(default=0)
    error = models.CharField(max_length=240, blank=True)
    chunk_count = models.PositiveIntegerField(default=0)
    is_current = models.BooleanField(default=False)
    processing_token = models.UUIDField(null=True, editable=False)
    created_by = models.PositiveBigIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    changed_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "adc_knowledge_document"
        constraints = [
            models.UniqueConstraint(fields=("document_group", "version"), name="adc_kb_group_version_unique"),
            models.UniqueConstraint(fields=("document_group",), condition=models.Q(is_current=True), name="adc_kb_one_current"),
            models.UniqueConstraint(fields=("scope_key", "sha256"), name="adc_kb_scope_digest_unique"),
        ]
        indexes = [models.Index(fields=("status", "created_at"), name="adc_kb_status_created_idx")]


class KnowledgeChunk(models.Model):
    document = models.ForeignKey(KnowledgeDocument, on_delete=models.CASCADE, related_name="chunks")
    position = models.PositiveIntegerField()
    text = models.TextField()
    heading = models.CharField(max_length=180, blank=True)
    location_kind = models.CharField(max_length=12, blank=True)
    location_number = models.PositiveIntegerField(null=True)
    embedding = models.BinaryField(editable=False)

    class Meta:
        db_table = "adc_knowledge_chunk"
        constraints = [models.UniqueConstraint(fields=("document", "position"), name="adc_kb_chunk_position_unique")]
