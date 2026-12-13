"""Run with: python3 common/tests/test_ai_stream.py

Nexa AI's faster replies:
- streaming: the Messages API's server-sent events and Nexa Mind's
  OpenAI-style chunks are put back together into exactly the response the
  non-streaming call returns, while the text is handed out as it arrives;
  Nexa Mind's socket is exercised through a fake service that sends its
  answer in pieces, with pauses, the way llama-server does;
- brief: tool results reach the model as short text, not indented JSON."""
import http.server, json, os, socket, socketserver, sys, tempfile, threading, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "nexa-ai"))
from nexa_ai import agent, brief, client, local_client, tools
from nexa_common import mind

failures = []
def check(label, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + label + (f"  [{detail}]" if detail and not cond else ""))
    if not cond: failures.append(label)

def sse(events):
    out = []
    for e in events:
        out += [f"event: {e['type']}\n".encode(), f"data: {json.dumps(e)}\n".encode(), b"\n"]
    return out

# ---- Messages API stream -> the same response dict
thinking_sig = "c2lnbmF0dXJl"
claude_events = [
    {"type": "message_start", "message": {"id": "msg_1", "type": "message", "role": "assistant",
                                          "model": "claude-opus-5-5", "content": [], "stop_reason": None,
                                          "usage": {"input_tokens": 50, "output_tokens": 1}}},
    {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": "", "signature": ""}},
    {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": ""}},
    {"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": thinking_sig}},
    {"type": "content_block_stop", "index": 0},
    {"type": "ping"},
    {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}},
    {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "Looking in "}},
    {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "Downloads."}},
    {"type": "content_block_stop", "index": 1},
    {"type": "content_block_start", "index": 2, "content_block": {"type": "tool_use", "id": "toolu_1", "name": "search_files", "input": {}}},
    {"type": "content_block_delta", "index": 2, "delta": {"type": "input_json_delta", "partial_json": ""}},
    {"type": "content_block_delta", "index": 2, "delta": {"type": "input_json_delta", "partial_json": '{"query": "inv'}},
    {"type": "content_block_delta", "index": 2, "delta": {"type": "input_json_delta", "partial_json": 'oice", "root": "~/Downloads"}'}},
    {"type": "content_block_stop", "index": 2},
    {"type": "message_delta", "delta": {"stop_reason": "tool_use", "stop_sequence": None}, "usage": {"output_tokens": 40}},
    {"type": "message_stop"},
]
pieces = []
msg = client.read_stream(sse(claude_events), lambda i, s: pieces.append((i, s)))
check("stream: text is handed out piece by piece, with its block",
      pieces == [(1, "Looking in "), (1, "Downloads.")], str(pieces))
check("stream: the rebuilt reply has every block, in order",
      [b["type"] for b in msg["content"]] == ["thinking", "text", "tool_use"], str(msg["content"]))
check("stream: thinking keeps its signature (it must go back unchanged)",
      msg["content"][0] == {"type": "thinking", "thinking": "", "signature": thinking_sig}, str(msg["content"][0]))
check("stream: the tool call's input is joined from its pieces and parsed",
      msg["content"][2]["input"] == {"query": "invoice", "root": "~/Downloads"}, str(msg["content"][2]))
check("stream: stop reason and usage come from message_delta",
      msg["stop_reason"] == "tool_use" and msg["usage"]["output_tokens"] == 40 and msg["usage"]["input_tokens"] == 50, str(msg))

# Lines split the way a socket delivers them: \r\n, data in pieces of events.
crlf = [l.replace(b"\n", b"\r\n") for l in sse(claude_events)]
check("stream: CRLF line endings read the same", client.read_stream(crlf, lambda i, s: None) == msg)

try:
    client.read_stream(sse([claude_events[0], {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}]),
                       lambda i, s: None)
    check("stream: an error event mid-stream is an ApiError", False)
except client.ApiError as e:
    check("stream: an error event mid-stream is an ApiError", "overloaded" in str(e).lower(), str(e))

refusal = client.read_stream(sse([
    claude_events[0],
    {"type": "message_delta", "delta": {"stop_reason": "refusal",
                                        "stop_details": {"type": "refusal", "category": "cyber", "explanation": "x"}}},
    {"type": "message_stop"}]), lambda i, s: None)
check("stream: a refusal's stop_details survive", refusal["stop_reason"] == "refusal" and refusal["stop_details"]["category"] == "cyber")

# ---- the request itself (urlopen faked)
sent = {}
class StreamResp:
    def __init__(self, lines): self.lines = lines
    def __iter__(self): return iter(self.lines)
    def read(self): raise AssertionError("a stream is read line by line")
    def __enter__(self): return self
    def __exit__(self, *a): return False
def fake_urlopen(req, timeout):
    sent["body"] = json.loads(req.data)
    sent["headers"] = {k.lower(): v for k, v in req.header_items()}
    return StreamResp(sse(claude_events))
real_urlopen = client.urllib.request.urlopen
client.urllib.request.urlopen = fake_urlopen
got = client.create_message("k", "claude-opus-5-5", "sys", [{"role": "user", "content": "x"}], [], on_text=lambda i, s: None)
check("request: streaming asks for a stream, fallbacks and beta unchanged",
      sent["body"].get("stream") is True and sent["body"].get("fallbacks") == "default"
      and sent["headers"].get("anthropic-beta") == client.FALLBACK_BETA, str(sent))
check("request: the streamed call returns the same reply", got == msg)
client.urllib.request.urlopen = real_urlopen

# ---- after a mid-stream refusal fallback, the declined attempt's thinking and tool calls are left out
mixed = [{"type": "thinking", "thinking": "", "signature": "a"}, {"type": "text", "text": "Part"},
         {"type": "tool_use", "id": "t0", "name": "delete_file", "input": {}},
         {"type": "fallback", "from": {"model": "claude-opus-5-5"}, "to": {"model": "claude-opus-4-8"}},
         {"type": "text", "text": "ial answer."}, {"type": "tool_use", "id": "t1", "name": "list_dir", "input": {}}]
echoed = agent._echo(mixed)
check("fallback: before the boundary only text stays; the boundary and what follows are kept",
      [b["type"] for b in echoed] == ["text", "fallback", "text", "tool_use"] and echoed[-1]["id"] == "t1", str(echoed))
check("fallback: replies without one are passed back untouched", agent._echo(mixed[:3]) == mixed[:3])

# ---- Nexa Mind (OpenAI-style) chunks -> one completion
def chunk(delta, finish=None):
    return {"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
llama_chunks = [
    chunk({"role": "assistant", "content": None}),
    chunk({"content": "Let me "}), chunk({"content": "check."}),
    chunk({"tool_calls": [{"index": 0, "id": "call_a", "type": "function", "function": {"name": "list_dir", "arguments": ""}}]}),
    chunk({"tool_calls": [{"index": 0, "function": {"arguments": '{"path": "~/Dow'}}]}),
    chunk({"tool_calls": [{"index": 0, "function": {"arguments": 'nloads"}'}}]}),
    chunk({"tool_calls": [{"index": 1, "id": "call_b", "type": "function", "function": {"name": "get_battery", "arguments": "{}"}}]}),
    chunk({}, "tool_calls"),
]
def llama_lines(chunks):
    out = []
    for c in chunks:
        out += [f"data: {json.dumps(c)}\n".encode(), b"\n"]
    return out + [b"data: [DONE]\n", b"\n"]
local_pieces = []
joined = local_client.join_stream(llama_lines(llama_chunks), lambda i, s: local_pieces.append(s))
resp = local_client.from_openai(joined)
check("local stream: text handed out as it comes", local_pieces == ["Let me ", "check."], str(local_pieces))
check("local stream: text and two tool calls rebuilt, arguments joined",
      resp["content"] == [{"type": "text", "text": "Let me check."},
                          {"type": "tool_use", "id": "call_a", "name": "list_dir", "input": {"path": "~/Downloads"}},
                          {"type": "tool_use", "id": "call_b", "name": "get_battery", "input": {}}]
      and resp["stop_reason"] == "tool_use", str(resp))
plain = local_client.from_openai(local_client.join_stream(llama_lines([chunk({"content": "Hi."}), chunk({}, "length")]), lambda i, s: None))
check("local stream: a reply cut at the length limit says so", plain["stop_reason"] == "max_tokens", str(plain))

# ---- through a socket, as nexa-mindd passes llama-server's answer on:
# chunked transfer encoding, pieces sent with pauses between them.
tmp = tempfile.mkdtemp()
sock_path = os.path.join(tmp, "mind.sock")
seen_bodies = []
class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        seen_bodies.append(body)
        if body["messages"][-1]["content"] == "break":
            err = json.dumps({"error": "no model installed"}).encode()
            self.send_response(409); self.send_header("Content-Length", str(len(err))); self.end_headers()
            self.wfile.write(err); return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        lines = llama_lines([chunk({"content": w}) for w in ("One ", "two ", "three.")] + [chunk({}, "stop")])
        for event in (b"".join(lines[i:i + 2]) for i in range(0, len(lines), 2)):
            self.wfile.write(b"%x\r\n%s\r\n" % (len(event), event)); self.wfile.flush()
            time.sleep(0.15)
        self.wfile.write(b"0\r\n\r\n")
class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    def get_request(self):
        conn, _ = self.socket.accept()
        return conn, ("local", 0)
srv = Server(sock_path, Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
mind.SOCKET = sock_path

arrivals = []
start = time.monotonic()
out = local_client.create_message(None, None, "sys", [{"role": "user", "content": "count"}], [],
                                  on_text=lambda i, s: arrivals.append((round(time.monotonic() - start, 2), s)))
check("socket: the request asks Nexa Mind for a stream", seen_bodies[-1].get("stream") is True, str(seen_bodies[-1]))
check("socket: the whole answer arrives", out["content"] == [{"type": "text", "text": "One two three."}], str(out))
check("socket: the first words show before the answer is finished (not all at the end)",
      len(arrivals) == 3 and arrivals[0][0] < 0.3 and arrivals[-1][0] - arrivals[0][0] >= 0.25, str(arrivals))
try:
    local_client.create_message(None, None, "sys", [{"role": "user", "content": "break"}], [], on_text=lambda i, s: None)
    check("socket: an error status is a clear ApiError", False)
except client.ApiError as e:
    check("socket: an error status is a clear ApiError", "no model installed" in str(e), str(e))
mind.SOCKET = os.path.join(tmp, "missing.sock")
try:
    local_client.create_message(None, None, "sys", [{"role": "user", "content": "x"}], [], on_text=lambda i, s: None)
    check("socket: Nexa Mind not running is a NetworkError", False)
except client.NetworkError as e:
    check("socket: Nexa Mind not running is a NetworkError", "reachable" in str(e), str(e))
srv.shutdown()

# ---- the agent loop, streaming
script = []
def fake_create(api_key, model, system, messages, specs, on_text=None, **kw):
    resp = script.pop(0)
    for i, b in enumerate(resp["content"]):
        if b["type"] == "text" and on_text:
            for w in b["text"].split(" "):
                on_text(i, w + " ")
    return resp
real_create = agent.client.create_message
agent.client.create_message = fake_create
real_search = tools.TOOLS["search_files"]["func"]
tools.TOOLS["search_files"]["func"] = lambda a: {"matches": ["~/Documents/a.pdf", "~/Documents/b.pdf"]}
script[:] = [
    {"content": [{"type": "text", "text": "Searching now."},
                 {"type": "tool_use", "id": "t1", "name": "search_files", "input": {}}], "stop_reason": "tool_use"},
    {"content": [{"type": "text", "text": "Found two."}, {"type": "text", "text": "Both PDFs."}], "stop_reason": "end_turn"},
]
events = []
msgs = agent.run("k", "m", "q", False, False, lambda *a: True, lambda *a, **k: None,
                 lambda k, p: events.append((k, p)), stream=True)
kinds = [k for k, _ in events]
check("agent: streamed text first, then its done text, then the tool",
      kinds[:3] == ["text_delta", "text_delta", "text_done"] and kinds[3] == "tool_call", str(kinds))
check("agent: no plain 'text' events while streaming (nothing shown twice)", "text" not in kinds, str(kinds))
second = "".join(p for k, p in events[kinds.index("tool_result"):] if k == "text_delta")
check("agent: two text blocks in one reply get a paragraph break", second == "Found two. \n\nBoth PDFs. ", repr(second))
check("agent: done texts are what gets spoken",
      [p for k, p in events if k == "text_done"] == ["Searching now.", "Found two.", "Both PDFs."])
check("agent: the model reads the brief form of the tool result",
      msgs[2]["content"][0]["content"] == "2 files match:\n~/Documents/: a.pdf, b.pdf", repr(msgs[2]["content"][0]["content"]))
agent.client.create_message = real_create
tools.TOOLS["search_files"]["func"] = real_search

# ---- brief: what the model reads
many = [f"~/Downloads/invoice-{i}.pdf" for i in range(40)] + ["~/Documents/invoice.pdf"]
b = brief.for_model("search_files", {"matches": many})
check("brief: a long search is cut, with the rest counted",
      b.startswith("41 files match (first 25 shown") and b.endswith("...and 16 more") and "invoice-24.pdf" in b and "invoice-25.pdf" not in b, b)
check("brief: names are grouped under their folder", b.count("~/Downloads/") == 1, b)
check("brief: nothing found", brief.for_model("search_files", {"matches": []}) == "No files match.")
ld = brief.for_model("list_dir", {"path": "~/Music", "entries": [
    {"name": "Album", "type": "folder", "size": 4096}, {"name": "song.mp3", "type": "file", "size": 5 * 1024 * 1024}]})
check("brief: a folder listing", ld == "~/Music: 1 folder, 1 file\nfolders: Album/\nfiles: song.mp3 (5.0 MB)", ld)
rt = brief.for_model("read_text_file", {"path": "~/n.txt", "text": 'say "hi"\n\tok', "truncated": True})
check("brief: file text is passed as the text itself (no escaping)", rt == '~/n.txt (only the start; the file is longer):\nsay "hi"\n\tok', rt)
rec = brief.for_model("recent_files", {"days": 7, "files": [
    {"path": "~/a/x.txt", "changed": "2 min ago"}, {"path": "~/a/y.txt", "changed": "2 min ago"},
    {"path": "~/b/z.txt", "changed": "3 days ago"}]})
check("brief: recent files grouped by when", rec == "Changed in the last 7 days, newest first:\n2 min ago:\n  ~/a/: x.txt, y.txt\n3 days ago:\n  ~/b/: z.txt", rec)
dup = brief.for_model("find_duplicates", {"reclaimable_bytes": 2048, "groups": [{"size": 1024, "files": ["~/a/p.jpg", "~/b/p.jpg"]}]})
check("brief: duplicates with the space they free", dup == "1 set of identical files; deleting the extra copies frees 2.0 KB:\n- 2 copies of 1.0 KB each:\n  ~/a/: p.jpg\n  ~/b/: p.jpg", dup)
odd = {"matches": "not a list"}
check("brief: an unexpected shape falls back to compact JSON, nothing lost",
      json.loads(brief.for_model("search_files", {"unexpected": 1})) == {"unexpected": 1}
      and isinstance(brief.for_model("search_files", odd), str))
plan = {"moves": [{"from": "~/D/a.pdf", "to": "~/D/Documents/a.pdf"}], "summary": "Move 1 file"}
check("brief: a tidy plan stays complete (apply_moves needs every move back)", json.loads(brief.for_model("organize_folder", plan)) == plan)
check("brief: other tools get compact JSON", brief.for_model("get_battery", {"percent": 80}) == '{"percent":80}')
check("brief: text results pass through", brief.for_model("x", "plain") == "plain")

print(f"\n{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
