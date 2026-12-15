"""Loopback fake OpenAI-compatible model for the live Hermes checks. No network beyond 127.0.0.1, no paid calls.

    python fake_model.py <port> <log.jsonl>

Every request body is appended to the log. The user message picks the behaviour by synthetic marker:
SYNTH-SLOW sleeps 8 s (cancellation), SYNTH-MULTI two disjoint quotes, SYNTH-AMBIG an ambiguous quote,
SYNTH-OVERLAP overlapping quotes, SYNTH-NOJSON prose, anything else one proposal on section "a".
"""

import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT, LOG = int(sys.argv[1]), sys.argv[2]


def prop(original, replacement, section="a"):
    return {
        "sectionId": section,
        "original": original,
        "replacement": replacement,
        "reason": "synthetic",
    }


def answer(user: str) -> str:
    if "SYNTH-NOJSON" in user:
        return "I cannot do that."
    if "SYNTH-AMBIG" in user:
        return json.dumps({"proposals": [prop("60 days", "30 days")]})
    if "SYNTH-OVERLAP" in user:
        return json.dumps(
            {
                "proposals": [
                    prop("shall pay within", "must pay within"),
                    prop("pay within 60", "pay within 30"),
                ]
            }
        )
    if "SYNTH-MULTI" in user:
        return json.dumps(
            {
                "proposals": [
                    prop("Bidder", "The Bidder"),
                    prop("within 60 days", "within 30 days"),
                ]
            }
        )
    return json.dumps({"proposals": [prop("within 60 days", "within 30 days")]})


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        body = json.dumps({"data": [{"id": "fake-model", "object": "model"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        req = json.loads(
            self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}"
        )
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(
                json.dumps({"t": time.time(), "path": self.path, "body": req}) + "\n"
            )
        msgs = req.get("messages") or []
        user = "".join(
            m.get("content")
            if isinstance(m.get("content"), str)
            else json.dumps(m.get("content"))
            for m in msgs
            if m.get("role") == "user"
        )
        if "SYNTH-SLOW" in user:
            time.sleep(8)
        text = answer(user)
        out = {
            "id": "x",
            "object": "chat.completion",
            "model": "fake-model",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": text},
                }
            ],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }
        body = json.dumps(out).encode()
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass


ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
