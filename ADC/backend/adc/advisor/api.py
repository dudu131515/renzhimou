from datetime import timedelta
from hashlib import sha256

from django.db import transaction
from django.http import StreamingHttpResponse
from django.urls import path
from django.utils.timezone import now
from rest_framework import serializers
from rest_framework.decorators import api_view

from adc.advisor.models import AssistantConversation, AssistantMessage
from adc.common.http import ApiProblem, success
from adc.common.serializers import values
from adc.knowledge.permissions import require_staff
from adc.knowledge.search import safe_excerpt, visible_chunk_ids
from adc.reporting.advisor_agent import run_stream
from adc.reporting.assistant_provider import json_text


Status = AssistantMessage.Status
PAGE = 30
MESSAGE_PAGE = 80
INTERRUPTED = "本次回复已中断，可以继续提问。"
STALE_KNOWLEDGE = "这条回复查阅的知识资料已更换或不可访问，可继续提问以核对当前内容。"
HISTORY_BYTES = 12000


class Turn(serializers.Serializer):
    question = serializers.CharField(max_length=1600)
    turn_id = serializers.UUIDField()
    clinic_ids = serializers.ListField(child=serializers.IntegerField(min_value=1, max_value=2**63 - 1),
                                      required=False, allow_empty=False, max_length=30)


class Page(serializers.Serializer):
    page = serializers.IntegerField(min_value=1, max_value=1000, default=1)


class MessagePage(serializers.Serializer):
    before = serializers.IntegerField(min_value=1, required=False)


def scope_key(principal):
    keys = sorted((name, str(clinic)) for name, clinic in principal.grants)
    return sha256(json_text([principal.job_code, keys]).encode()).hexdigest()


def visible_conversations(principal):
    require_staff(principal)
    return AssistantConversation.objects.filter(account_id=principal.account_id, scope_fingerprint=scope_key(principal))


def get_conversation(query, conversation_id):
    record = query.filter(pk=conversation_id).first()
    if record is None:
        raise ApiProblem(404, "NOT_FOUND", "找不到可访问的对话。")
    return record


def show_conversation(conversation):
    return {"id": str(conversation.pk), "title": conversation.title, "created_at": conversation.created_at.isoformat(),
            "updated_at": conversation.updated_at.isoformat()}


def message_chunk_ids(message):
    return set(message.result.get("knowledge_chunk_ids", [])) | {
        source["chunk_id"] for source in message.result.get("sources", []) if "chunk_id" in source
    }


def knowledge_available(principal, messages):
    return visible_chunk_ids(principal, set().union(*(message_chunk_ids(row) for row in messages)))


def show_message(message, principal, allowed_knowledge=None):
    ids = message_chunk_ids(message)
    if allowed_knowledge is None:
        allowed_knowledge = visible_chunk_ids(principal, ids)
    stale = ids - allowed_knowledge
    result = {key: value for key, value in message.result.items() if key not in {"knowledge_chunk_ids", "follow_up_focus"}}
    if stale:
        result = {key: value for key, value in result.items() if key in {"periods", "mode", "as_of"}}
    return {"id": message.pk, "role": message.role, "content": STALE_KNOWLEDGE if stale else message.content,
            "result": result, "status": message.status, "created_at": message.created_at.isoformat()}


@api_view(["GET", "POST"])
def conversations(request):
    principal = request.user
    query = visible_conversations(principal)
    if request.method == "POST":
        new = AssistantConversation.objects.create(account_id=principal.account_id, scope_fingerprint=scope_key(principal), title="新对话")
        return success(show_conversation(new), status_code=201)
    page = values(Page, request.query_params)["page"]
    rows = list(query.order_by("-updated_at", "-pk")[(page - 1) * PAGE:page * PAGE + 1])
    return success({"conversations": [show_conversation(row) for row in rows[:PAGE]], "has_more": len(rows) > PAGE})


@api_view(["GET", "DELETE"])
def conversation_detail(request, conversation_id):
    query = visible_conversations(request.user)
    if request.method == "DELETE":
        with transaction.atomic(using="runtime"):
            conversation = get_conversation(query.select_for_update(), conversation_id)
            conversation.delete()
        return success(status_code=204)
    conversation = get_conversation(query, conversation_id)
    before = values(MessagePage, request.query_params).get("before")
    messages = conversation.messages.order_by("-id")
    if before:
        messages = messages.filter(pk__lt=before)
    rows = list(messages[:MESSAGE_PAGE + 1])
    knowledge = knowledge_available(request.user, rows[:MESSAGE_PAGE])
    return success({**show_conversation(conversation), "messages": [show_message(row, request.user, knowledge) for row in reversed(rows[:MESSAGE_PAGE])],
                    "has_older": len(rows) > MESSAGE_PAGE})


def history_for(conversation, principal):
    rows = list(conversation.messages.filter(status=Status.READY).order_by("-pk").only("role", "content", "result")[:12])
    knowledge = knowledge_available(principal, rows)
    history = []
    remaining = HISTORY_BYTES
    for row in rows:
        content = STALE_KNOWLEDGE if message_chunk_ids(row) - knowledge else row.content[:1500]
        if row.role == "assistant":
            scope = [{"date_from": period["date_from"], "date_to": period["date_to"], "scope": period["scope"]}
                     for period in row.result.get("periods", [])[:3]]
            if scope:
                content = "当时的报表范围（仅供定位，金额和结论要重新查询）：" + json_text(scope)
                hints = row.result.get("follow_up_focus", [])
                if hints and not (message_chunk_ids(row) - knowledge):
                    content += "\n当时查询的费用类别：" + json_text(hints)
        content = safe_excerpt(content)
        remaining -= len(content.encode())
        if remaining < 0:
            break
        history.append({"role": row.role, "content": content})
    if history and history[-1]["role"] == "assistant":
        history.pop()
    return list(reversed(history))


def reserve_turn(principal, conversation_id, fields):
    question = safe_excerpt(fields["question"])
    with transaction.atomic(using="runtime"):
        conversation = get_conversation(visible_conversations(principal).select_for_update(), conversation_id)
        own = conversation.messages.filter(turn_id=fields["turn_id"], role="user").first()
        if own:
            if own.content != question or own.result.get("clinic_ids") != fields.get("clinic_ids"):
                raise ApiProblem(409, "TURN_MISMATCH", "该消息标识已用于另一个问题。")
            response = conversation.messages.get(turn_id=fields["turn_id"], role="assistant")
            if response.status == Status.READY:
                return None, response
            raise ApiProblem(409, "TURN_EXISTS", "已收到该消息，请在对话中核对回复状态。")
        pending = conversation.messages.filter(status=Status.PENDING)
        pending.filter(created_at__lt=now() - timedelta(minutes=2)).update(status=Status.FAILED, content=INTERRUPTED)
        if pending.exists():
            raise ApiProblem(409, "TURN_IN_PROGRESS", "这条对话正在生成回复，请稍后继续。")
        history = history_for(conversation, principal)
        if not history:
            conversation.title = " ".join(question.split())[:48]
        conversation.save(update_fields=["title", "updated_at"])
        conversation.messages.create(turn_id=fields["turn_id"], role="user", content=question,
                                     result={"clinic_ids": fields.get("clinic_ids")})
        response = conversation.messages.create(turn_id=fields["turn_id"], role="assistant", status=Status.PENDING)
    return history, response


def generate(principal, fields, history, response):
    def line(event):
        return json_text(event) + "\n"

    if history is None:
        yield line({"type": "result", "message": show_message(response, principal)})
        return
    pending = AssistantMessage.objects.filter(pk=response.pk, status=Status.PENDING)
    yield line({"type": "start", "message_id": response.pk})
    try:
        for event in run_stream(principal, fields["question"], history, fields.get("clinic_ids")):
            if event["type"] != "result":
                yield line(event)
                continue
            result = event["result"]
            response.content = result.pop("content")
            response.status, response.result = Status.READY, result
            if pending.update(content=response.content, result=result, status=Status.READY):
                AssistantConversation.objects.filter(pk=response.conversation_id).update(updated_at=now())
                yield line({"type": "result", "message": show_message(response, principal)})
    except ApiProblem as error:
        pending.update(status=Status.FAILED, content=str(error.detail))
        yield line({"type": "error", "code": error.code, "message": str(error.detail)})
    finally:
        pending.update(status=Status.FAILED, content=INTERRUPTED)


@api_view(["POST"])
def conversation_turn(request, conversation_id):
    fields = values(Turn, request.data)
    scope = require_staff(request.user)
    if scope is not None and set(fields.get("clinic_ids", [])) - scope:
        raise ApiProblem(403, "PERMISSION_DENIED", "请求中包含没有访问权限的门店。")
    history, response = reserve_turn(request.user, conversation_id, fields)
    result = StreamingHttpResponse(generate(request.user, fields, history, response),
                                   content_type="application/x-ndjson; charset=utf-8")
    result["Cache-Control"] = "no-store"
    result["X-Accel-Buffering"] = "no"
    return result


urlpatterns = [
    path("conversations", conversations),
    path("conversations/<uuid:conversation_id>", conversation_detail),
    path("conversations/<uuid:conversation_id>/turns", conversation_turn),
]
