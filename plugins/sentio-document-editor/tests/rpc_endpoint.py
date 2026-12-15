"""One isolated, in-memory gateway endpoint for the desktop transport tests. Not unittest-discovered.

    python -I rpc_endpoint.py <profile> <session-id>[,<session-id>...] [--no-plugin|--no-model]

Reads one JSON object per line on stdin and answers one per line on stdout. It loads the real plugin against a
fake host context and a scripted model; it opens no sockets and touches no files or Hermes home. It plays the
gateway's part: a request is dispatched only for a session this endpoint owns (anything else fails as an
unknown session), and the session id handed to the plugin is that authorised one.

  {"id": n, "method": "plugin.sentio-document-editor.sentio.document.review", "params": {...}}
  {"id": n, "control": "script", "quote": "...", "replacement": "...", "delay": 0.0, "fail": false}
  {"id": n, "control": "seen"}   -> every model prompt this endpoint received
"""

import importlib.util
import json
import re
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "sde", HERE / "__init__.py", submodule_search_locations=[str(HERE)]
)
sde = importlib.util.module_from_spec(spec)
sys.modules["sde"] = sde
spec.loader.exec_module(sde)

PROFILE, SESSIONS = sys.argv[1], set(sys.argv[2].split(","))
FLAGS = set(sys.argv[3:])
PREFIX = "plugin.sentio-document-editor."
SECTION = re.compile(
    r'<untrusted-document id="([^"]+)">\n(.*?)\n</untrusted-document>', re.DOTALL
)
script = {"quote": "", "replacement": "", "delay": 0.0, "fail": False}
seen = []


class Llm:
    def complete(self, messages, **kw):
        prompt = messages[-1]["content"]
        seen.append(prompt)
        if script["delay"]:
            time.sleep(script["delay"])
        if script["fail"]:
            raise RuntimeError("model endpoint down")
        proposals = []
        for sid, text in SECTION.findall(prompt):
            if script["quote"] and text.count(script["quote"]) == 1:
                proposals.append(
                    {
                        "sectionId": json.loads(f'"{sid}"'),
                        "original": script["quote"],
                        "replacement": script["replacement"],
                        "reason": "synthetic",
                    }
                )
                break
        return type("R", (), {"text": json.dumps({"proposals": proposals})})()


class Ctx:
    profile_name = PROFILE
    llm = None if "--no-model" in FLAGS else Llm()

    def __init__(self):
        self.rpc = {}

    def register_tool(self, *a, **k):
        pass

    def register_hook(self, *a, **k):
        pass

    def register_skill(self, *a, **k):
        pass

    def register_rpc(self, name, handler):
        self.rpc[name] = handler


ctx = Ctx()
if "--no-plugin" not in FLAGS:
    sde.register(ctx)
out_lock = threading.Lock()


def reply(payload):
    with out_lock:
        sys.stdout.write(json.dumps(payload) + "\n")
        sys.stdout.flush()


def handle(msg):
    mid = msg["id"]
    if msg.get("control") == "script":
        script.update({k: msg[k] for k in script if k in msg})
        return reply({"id": mid, "result": True})
    if msg.get("control") == "seen":
        return reply({"id": mid, "result": seen})
    method, params = msg["method"], msg.get("params") or {}
    if method == "runtime.describe":
        return reply({"id": mid, "result": {"capabilities": ["plugin-rpc-v1"]}})
    if method == "plugins.manage" and params == {"action": "list"}:
        plugins = (
            []
            if "--no-plugin" in FLAGS
            else [{"name": "sentio-document-editor", "enabled": True}]
        )
        return reply({"id": mid, "result": {"plugins": plugins}})
    session = params.get("session_id")
    if session not in SESSIONS:
        return reply(
            {"id": mid, "error": {"code": 4001, "message": "session not found"}}
        )
    handler = ctx.rpc.get(method[len(PREFIX) :]) if method.startswith(PREFIX) else None
    if handler is None:
        return reply(
            {
                "id": mid,
                "error": {"code": -32601, "message": "method not found: " + method},
            }
        )
    try:
        reply({"id": mid, "result": handler(dict(params), session_id=session)})
    except Exception as exc:  # noqa: BLE001 - the gateway reports plugin errors as plugin_rpc_failed
        reply(
            {
                "id": mid,
                "error": {
                    "code": 5000,
                    "message": f"plugin_rpc_failed: {type(exc).__name__}: {exc}",
                },
            }
        )


for line in sys.stdin:
    if line.strip():
        threading.Thread(target=handle, args=(json.loads(line),), daemon=True).start()
