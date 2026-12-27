"""Send benchmark fixtures to one explicitly chosen loopback model server."""

import base64
import http.client
import json
import math
import re
import time

_PATH = "/v1/chat/completions"
_ENDPOINT = re.compile(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})" + _PATH)
_TIMEOUT = 30
_RESPONSE_LIMIT = 1024 * 1024
_INPUT_LIMIT = 8 * 1024 * 1024


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def _finite(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError
    return number


def _parse(text):
    return json.loads(text, object_pairs_hook=_unique, parse_constant=_finite, parse_float=_finite)


def _media(value, prefix):
    if not isinstance(value, str) or not value.startswith(prefix) or len(value) > _INPUT_LIMIT:
        raise ValueError
    data = value[len(prefix):]
    if not data:
        raise ValueError
    base64.b64decode(data, validate=True)
    return data


def _payload(model, item):
    if not isinstance(model, str) or not 1 <= len(model) <= 256 or not model.strip():
        raise ValueError
    if not isinstance(item, dict):
        raise ValueError
    prompt = item.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > _INPUT_LIMIT:
        raise ValueError
    content = prompt
    if "image" in item or "audio" in item:
        content = [{"type": "text", "text": prompt}]
        if "image" in item:
            _media(item["image"], "data:image/png;base64,")
            content.append({"type": "image_url", "image_url": {"url": item["image"]}})
        if "audio" in item:
            data = _media(item["audio"], "data:audio/wav;base64,")
            content.append({"type": "input_audio", "input_audio": {"data": data, "format": "wav"}})
    body = {
        "model": model,
        "messages": [{"role": "user", "content": content}],
        "stream": False,
        "temperature": 0,
        "max_tokens": 1024,
    }
    encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
    if len(encoded) > _INPUT_LIMIT:
        raise ValueError
    return encoded


def _post(port, body):
    # Direct connection. No URL handlers, redirect processing, proxy lookup or credentials.
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=_TIMEOUT)
    end = time.monotonic() + _TIMEOUT
    try:
        conn.request("POST", _PATH, body, {"Content-Type": "application/json", "Connection": "close"})
        with conn.getresponse() as response:
            if response.status != 200 or (response.length or 0) > _RESPONSE_LIMIT:
                raise ValueError
            data = bytearray()
            while True:
                if time.monotonic() >= end:
                    raise TimeoutError
                chunk = response.read1(min(65536, _RESPONSE_LIMIT + 1 - len(data)))
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > _RESPONSE_LIMIT:
                    raise ValueError
            if response.length:
                raise ValueError
            return data.decode("utf-8")
    finally:
        conn.close()


def generate(endpoint: str, model: str, item: dict) -> object:
    """Return one JSON value. Only a text answer is accepted, never an action."""
    match = _ENDPOINT.fullmatch(endpoint) if isinstance(endpoint, str) else None
    if not match or int(match[1]) > 65535:
        raise ValueError("invalid loopback endpoint")
    try:
        body = _payload(model, item)
    except (ValueError, TypeError, RecursionError):
        raise ValueError("invalid local model request") from None
    try:
        raw = _post(int(match[1]), body)
    except (OSError, ValueError, http.client.HTTPException):
        raise ValueError("local model unavailable") from None
    try:
        response = _parse(raw)
        if not isinstance(response, dict) or "error" in response:
            raise ValueError
        choice = response["choices"][0]
        if not isinstance(choice, dict) or choice.get("finish_reason") not in (None, "stop"):
            raise ValueError
        message = choice["message"]
        if not isinstance(message, dict) or message.get("tool_calls") or message.get("function_call"):
            raise ValueError
        content = message["content"]
        if not isinstance(content, str):
            raise ValueError
        return _parse(content)
    except (KeyError, IndexError, TypeError, ValueError, RecursionError):
        raise ValueError("invalid local model response") from None
