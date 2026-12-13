import json
import urllib.request
import urllib.error

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"
# Server-side refusal fallback: if Claude's safety classifiers decline a
# request, the API re-runs it on Anthropic's recommended fallback model
# (picked by refusal category) instead of returning the refusal.
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class ApiError(Exception):
    pass


class NetworkError(Exception):
    pass


def create_message(api_key, model, system, messages, tools, max_tokens=16000, timeout=120, on_text=None):
    """One Messages API call. With on_text, the reply is streamed: on_text(i, s)
    is called with each piece of text as it arrives (i: the content block it
    belongs to), and the same complete response dict is returned at the end."""
    # Current models think before answering and thinking counts toward
    # max_tokens, so 1024 cut replies off; requests also take longer.
    body = {
        "model": model,
        "max_tokens": max_tokens,
        "system": system,
        "messages": messages,
        "tools": tools,
        "fallbacks": "default",
    }
    if on_text:
        body["stream"] = True

    req = urllib.request.Request(
        API_URL, data=json.dumps(body).encode("utf-8"), method="POST",
        headers={
            "content-type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": API_VERSION,
            "anthropic-beta": FALLBACK_BETA,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if on_text:
                return read_stream(resp, on_text)
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        raise ApiError(f"HTTP {e.code}: {detail}")
    except urllib.error.URLError as e:
        raise NetworkError(str(e.reason))
    except (TimeoutError, OSError) as e:
        raise NetworkError("request timed out" if isinstance(e, TimeoutError) else str(e))


def sse_events(lines):
    """Server-sent events from an iterable of byte lines: yields each
    event's data, parsed as JSON."""
    data = []
    for raw in lines:
        line = raw.decode("utf-8").rstrip("\r\n")
        if not line:
            if data:
                yield json.loads("\n".join(data))
                data = []
        elif line.startswith("data:"):
            data.append(line[5:].lstrip(" "))
    if data:
        yield json.loads("\n".join(data))


def read_stream(lines, on_text):
    """Rebuilds the complete Messages response from its stream, block by block,
    exactly as the non-streaming call would have returned it (thinking blocks
    with their signatures, tool_use inputs parsed), calling on_text as text
    arrives."""
    msg, partial_json = {"content": []}, {}
    for ev in sse_events(lines):
        kind = ev.get("type")
        if kind == "message_start":
            msg = dict(ev.get("message") or {})
            msg["content"] = list(msg.get("content") or [])
        elif kind == "content_block_start":
            i = ev["index"]
            while len(msg["content"]) <= i:
                msg["content"].append(None)
            msg["content"][i] = dict(ev["content_block"])
        elif kind == "content_block_delta":
            i, d = ev["index"], ev["delta"]
            block = msg["content"][i]
            t = d.get("type")
            if t == "text_delta":
                block["text"] = block.get("text", "") + d["text"]
                on_text(i, d["text"])
            elif t == "input_json_delta":
                partial_json[i] = partial_json.get(i, "") + d.get("partial_json", "")
            elif t == "thinking_delta":
                block["thinking"] = block.get("thinking", "") + d["thinking"]
            elif t == "signature_delta":
                block["signature"] = d["signature"]
            elif t == "citations_delta":
                block.setdefault("citations", []).append(d["citation"])
        elif kind == "content_block_stop":
            i = ev["index"]
            if i in partial_json:
                raw = partial_json.pop(i)
                try:
                    msg["content"][i]["input"] = json.loads(raw) if raw else {}
                except ValueError:
                    raise ApiError(f"the reply's tool call was cut off: {raw[:200]}")
        elif kind == "message_delta":
            msg.update(ev.get("delta") or {})
            if ev.get("usage"):
                msg["usage"] = {**(msg.get("usage") or {}), **ev["usage"]}
        elif kind == "error":
            err = ev.get("error") or {}
            raise ApiError(f"{err.get('type', 'error')}: {err.get('message', '')}")
        elif kind == "message_stop":
            break
    msg["content"] = [b for b in msg["content"] if b is not None]
    return msg
