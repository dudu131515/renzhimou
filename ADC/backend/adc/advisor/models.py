from uuid import uuid4

from django.core.serializers.json import DjangoJSONEncoder
from django.db import models


class AssistantConversation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    account_id = models.PositiveBigIntegerField()
    scope_fingerprint = models.CharField(max_length=64)
    title = models.CharField(max_length=90)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "adc_assistant_conversation"
        indexes = [models.Index(fields=("account_id", "scope_fingerprint", "-updated_at"),
                                name="adc_advisor_owner_latest")]


class AssistantMessage(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING"
        READY = "READY"
        FAILED = "FAILED"

    conversation = models.ForeignKey(AssistantConversation, on_delete=models.CASCADE, related_name="messages")
    turn_id = models.UUIDField()
    role = models.CharField(max_length=10, choices=[("user", "用户"), ("assistant", "经营顾问")])
    content = models.TextField(blank=True)
    result = models.JSONField(default=dict, encoder=DjangoJSONEncoder)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.READY)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "adc_assistant_message"
        constraints = [models.UniqueConstraint(fields=("conversation", "turn_id", "role"), name="adc_advisor_turn_role")]
        indexes = [models.Index(fields=("conversation", "id"), name="adc_advisor_message_order")]
