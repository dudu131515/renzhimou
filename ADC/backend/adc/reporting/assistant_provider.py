import json
from time import monotonic
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.conf import settings


ENDPOINT = "https://api.deepseek.com/chat/completions"
MAX_RESPONSE_BYTES = 64 * 1024
MAX_STREAM_BYTES = 1024 * 1024
MAX_REQUEST_BYTES = 72 * 1024
MAX_ADVISOR_REQUEST_BYTES = 192 * 1024
REQUEST_TIMEOUT = 12


class InvalidModel(ValueError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, new_url):
        return None


def open_completion(payload, deadline, maximum=MAX_REQUEST_BYTES):
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError
    body = json_text(payload).encode()
    if len(body) > maximum:
        raise InvalidModel("request context exceeds size limit")
    request = Request(
        ENDPOINT, data=body, method="POST",
        headers={"Authorization": f"Bearer {settings.ADC_DEEPSEEK_API_KEY}", "Content-Type": "application/json"},
    )
    return build_opener(NoRedirect()).open(request, timeout=min(REQUEST_TIMEOUT, remaining))


def json_text(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def read_completion(messages, tools, choice, deadline, *, answer_tokens=512):
    payload = {
        "model": settings.ADC_DEEPSEEK_MODEL, "messages": messages,
        "thinking": {"type": "disabled"}, "tools": tools, "tool_choice": choice,
        "response_format": {"type": "json_object"}, "max_tokens": answer_tokens,
    }
    with open_completion(payload, deadline) as response:
        raw = bytearray()
        while monotonic() < deadline:
            part = response.read1(8192)
            if not part:
                return json.loads(raw)
            raw.extend(part)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise InvalidModel
    raise TimeoutError


def stream_completion(messages, tools, choice, deadline):
    payload = {
        "model": settings.ADC_DEEPSEEK_MODEL, "messages": messages, "stream": True,
        "thinking": {"type": "disabled"}, "tools": tools, "tool_choice": choice, "max_tokens": 1600,
    }
    with open_completion(payload, deadline, MAX_ADVISOR_REQUEST_BYTES) as response:
        received = 0
        while monotonic() < deadline:
            line = response.readline(MAX_RESPONSE_BYTES + 1)
            if not line:
                raise InvalidModel("stream ended before final event")
            received += len(line)
            if len(line) > MAX_RESPONSE_BYTES or received > MAX_STREAM_BYTES:
                raise InvalidModel("stream exceeded size limit")
            if not line.startswith(b"data:"):
                continue
            data = line[5:].strip()
            if data == b"[DONE]":
                return
            yield json.loads(data)
    raise TimeoutError
