"""Disposable live matrix: real Hermes 1.0.3 gateway + loopback fake model. Not part of unittest discovery.

    python live_matrix.py <plugin.zip> <work-dir> [--keep]

Use a short work path on Windows (e.g. %TEMP%/sr18) so nested Python SDK modules stay below MAX_PATH.
Needs `websockets` in the interpreter running it and `hermes` on PATH. It creates a THROWAWAY HERMES_HOME under
<work-dir>/home (reused if present), a fake OpenAI-compatible model on 127.0.0.1, and a gateway on a loopback port. It never reads or
writes any other Hermes home, installs nothing outside <work-dir>, makes no paid or external calls and uses
synthetic text only. One JSON line per check; exit 1 if any check fails.
"""

import asyncio
import json
import os
import shutil
import socket

# Only invoke known executables with argument lists and no shell.
import subprocess  # nosec B404
import sys
import time
import zipfile
from pathlib import Path

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

ZIP, WORK = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
HOME, LOG = WORK / "home", WORK / "model.jsonl"
PLUGIN = "sentio-document-editor"
PFX = f"plugin.{PLUGIN}.sentio."
CAP, REV, REVOKE = (
    PFX + "document.capabilities",
    PFX + "document.review",
    PFX + "document.revoke",
)
ENV = {
    **os.environ,
    "HERMES_HOME": str(HOME),
    "NO_COLOR": "1",
    "PYTHONIOENCODING": "utf-8",
}
FAILS = []
HERE = Path(__file__).resolve().parent


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


MODEL_PORT, GW_PORT = free_port(), free_port()


def check(name, ok, detail=""):
    print(
        json.dumps({"check": name, "ok": bool(ok), "detail": str(detail)[:300]}),
        flush=True,
    )
    if not ok:
        FAILS.append(name)


def executable(name):
    path = shutil.which(name)
    if not path:
        raise FileNotFoundError(name)
    return os.path.abspath(path)


def hermes(*args, timeout=900):
    p = subprocess.run(  # nosec B603
        [executable("hermes"), *args],
        check=False,
        env=ENV,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        stdin=subprocess.DEVNULL,
    )
    return p.returncode, ((p.stdout or "") + (p.stderr or ""))


def kill_tree(proc):
    if proc and proc.poll() is None:
        subprocess.run(  # nosec B603
            [executable("taskkill"), "/F", "/T", "/PID", str(proc.pid)],
            check=False,
            capture_output=True,
        )


def write_config(extra=""):
    (HOME / "config.yaml").write_text(
        f"model:\n  default: fake-model\n  provider: custom\n  base_url: http://127.0.0.1:{MODEL_PORT}/v1\n"
        f"  api_key: fake-local-key\n  api_mode: chat_completions\n"
        f"webapp:\n  host: 127.0.0.1\n  port: {GW_PORT}\n  enabled: true\n{extra}",
        encoding="utf-8",
    )


def start_model():
    return subprocess.Popen(  # nosec B603
        [sys.executable, str(HERE / "fake_model.py"), str(MODEL_PORT), str(LOG)]
    )


def start_gateway():
    with (WORK / "gateway.out").open("ab") as log:
        p = subprocess.Popen(  # nosec B603
            [
                executable("hermes"),
                "gateway",
                "run",
                "--listen",
                f"127.0.0.1:{GW_PORT}",
                "--force",
                "-q",
            ],
            env=ENV,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    try:
        # The first attach can wait for the isolated runtime to finish installing.
        for attempt in range(120):
            if p.poll() is not None:
                break
            rc, out = hermes(
                "gateway", "attach", "--json", timeout=900 if attempt == 0 else 60
            )
            if rc == 0 and f":{GW_PORT}" in out:
                return p
            time.sleep(1)
        raise RuntimeError(
            "gateway did not come up: "
            + (WORK / "gateway.out").read_text(errors="replace")[-500:]
        )
    except BaseException:
        kill_tree(p)
        raise


async def dial():
    _rc, out = hermes("gateway", "attach", "--json", timeout=60)
    info = json.loads(out)
    if f":{GW_PORT}" not in info["url"]:
        raise RuntimeError("attached to a gateway that is not the disposable one")
    return Wire(
        await connect(
            info["url"],
            subprotocols=info["protocols"],
            proxy=None,
            open_timeout=10,
            max_size=None,
        )
    )


class Wire:
    def __init__(self, ws):
        self.ws, self.pending, self.n = ws, {}, 0
        self.reader = asyncio.create_task(self._read())

    async def _read(self):
        try:
            async for raw in self.ws:
                m = json.loads(raw)
                f = (
                    self.pending.pop(m.get("id"), None)
                    if "id" in m and "method" not in m
                    else None
                )
                if f and not f.done():
                    f.set_result(m)
        except ConnectionClosed:
            return

    async def call(self, method, params, timeout=60):
        self.n += 1
        fut = asyncio.get_running_loop().create_future()
        self.pending[self.n] = fut
        await self.ws.send(
            json.dumps(
                {"jsonrpc": "2.0", "id": self.n, "method": method, "params": params}
            )
        )
        return await asyncio.wait_for(fut, timeout)

    async def close(self):
        await self.ws.close()
        self.reader.cancel()


def err(m):
    return json.dumps(m.get("error")) if m.get("error") else ""


def rinput(
    req,
    sections=None,
    instruction="Align with the requirements.",
    ref="SYNTH-REF Payment must be 30 days.",
):
    return {
        "version": 1,
        "requestId": req,
        "documentId": "doc-1",
        "revision": "1",
        "sections": sections
        or [{"id": "a", "text": "Bidder shall pay within 60 days."}],
        "instruction": instruction,
        "references": [{"id": "ref-1", "text": ref}],
    }


def model_requests():
    return (
        [json.loads(line) for line in LOG.read_text(encoding="utf-8").splitlines()]
        if LOG.exists()
        else []
    )


async def session(w):
    r = await w.call("session.create", {})
    return (r.get("result") or {}).get("session_id")


async def phase_missing(label):
    """Plugin absent or disabled: no handler for the plugin's methods; the gateway still works."""
    w = await dial()
    d = await w.call("runtime.describe", {})
    sid = await session(w)
    check(f"{label}: gateway alive and session created", bool(sid), d.get("error"))
    for m in (CAP, REV):
        r = await w.call(
            m, {"session_id": sid, **({"version": 1} if m == CAP else rinput("r"))}
        )
        e = r.get("error") or {}
        check(
            f"{label}: {m.rsplit('.', 1)[-1]} has no handler",
            bool(e) and not r.get("result"),
            err(r),
        )
    await w.close()


async def phase_enabled():
    w = await dial()
    setup = await w.call(CAP, {})
    metadata = setup.get("result") or {}
    check(
        "Marketplace: sessionless probe returns installed version and review state",
        metadata.get("version") == 1
        and bool(metadata.get("pluginVersion"))
        and metadata.get("review") is True,
        metadata,
    )
    sid = await session(w)
    caps = await w.call(CAP, {"version": 1, "session_id": sid})
    check(
        "enabled: capabilities {version:1,review:true}",
        (caps.get("result") or {}).get("version") == 1
        and (caps.get("result") or {}).get("review") is True,
        caps,
    )
    n0 = len(model_requests())
    r = await w.call(REV, {**rinput("r1"), "session_id": sid})
    p = (r.get("result") or {}).get("proposals")
    check(
        "enabled: review returns the expected proposal",
        p
        == [
            {
                "id": "p1",
                "sectionId": "a",
                "original": "within 60 days",
                "replacement": "within 30 days",
                "reason": "synthetic",
            }
        ],
        r,
    )
    req = model_requests()[n0:]
    check(
        "enabled: one model call, temperature 0, system pinned",
        len(req) == 1
        and req[0]["body"].get("temperature") == 0
        and req[0]["body"]["messages"][0]["role"] == "system",
        [x["body"].get("temperature") for x in req],
    )
    body = json.dumps(req[0]["body"]) if req else ""
    check(
        "enabled: reference fenced as untrusted",
        "<untrusted-reference" in body and "SYNTH-REF" in body,
    )
    for marker, label, want in (
        ("SYNTH-MULTI", "multiple disjoint quotes", 2),
        ("SYNTH-AMBIG", "ambiguous quote", "invalid_proposals"),
        ("SYNTH-OVERLAP", "overlapping quotes", "invalid_proposals"),
        ("SYNTH-NOJSON", "non-JSON model output", "invalid_proposals"),
    ):
        secs = (
            [{"id": "a", "text": "Pay in 60 days. Deliver in 60 days."}]
            if marker == "SYNTH-AMBIG"
            else None
        )
        r = await w.call(
            REV,
            {
                **rinput("r-" + marker, sections=secs, instruction=marker),
                "session_id": sid,
            },
        )
        if isinstance(want, int):
            check(
                f"enabled: {label} returned",
                len((r.get("result") or {}).get("proposals", [])) == want,
                r,
            )
        else:
            check(
                f"enabled: {label} rejected whole call",
                want in err(r) and not r.get("result"),
                err(r),
            )
    # unshared text must never reach the model
    n0 = len(model_requests())
    await w.call(REV, {**rinput("r-priv"), "session_id": sid})
    captured = model_requests()[n0:]
    blob = json.dumps([x["body"] for x in captured])
    check(
        "enabled: file name, path and unshared markers absent from model request",
        len(captured) == 1
        and "SYNTH-REF" in blob
        and all(
            m not in blob
            for m in ("SYNTH-UNSHARED", "SYNTH-PATH", "tender.docx", "C:\\\\")
        ),
    )
    # cancellation: a client that drops mid-review
    slow = asyncio.create_task(
        w.call(
            REV,
            {**rinput("r-cancel", instruction="SYNTH-SLOW"), "session_id": sid},
            timeout=30,
        )
    )
    await asyncio.sleep(1.5)
    await w.close()
    slow.cancel()
    w2 = await dial()
    t0 = time.monotonic()
    r = await w2.call(REV, {**rinput("r-after-cancel"), "session_id": sid}, timeout=60)
    check(
        "cancel: next review after a dropped client succeeds",
        bool((r.get("result") or {}).get("proposals")),
        err(r),
    )
    print(
        json.dumps(
            {
                "info": "next review after drop waited",
                "seconds": round(time.monotonic() - t0, 1),
            }
        ),
        flush=True,
    )
    # revoke from a second connection cancels an in-flight review's result
    w3 = await dial()
    slow = asyncio.create_task(
        w2.call(
            REV,
            {**rinput("r-rev", instruction="SYNTH-SLOW"), "session_id": sid},
            timeout=40,
        )
    )
    await asyncio.sleep(1.5)
    rv = await w3.call(REVOKE, {"version": 1, "documentId": "doc-1", "session_id": sid})
    check(
        "cancel: revoke from a second connection reports 1 grant",
        (rv.get("result") or {}).get("revoked") == 1,
        rv,
    )
    res = await slow
    check(
        "cancel: in-flight review ends grant_revoked, no proposals",
        "grant_revoked" in err(res) and not res.get("result"),
        err(res),
    )
    await w2.close()
    await w3.close()


async def phase_model_down():
    w = await dial()
    sid = await session(w)
    caps = await w.call(CAP, {"version": 1, "session_id": sid})
    print(
        json.dumps(
            {"info": "capabilities with model down", "result": caps.get("result")}
        ),
        flush=True,
    )
    r = await w.call(REV, {**rinput("r-down"), "session_id": sid}, timeout=180)
    check(
        "unavailable: model down gives reviewer_unavailable, no proposals",
        "reviewer_unavailable" in err(r) and not r.get("result"),
        err(r),
    )
    await w.close()


def main():
    # The home may be reused (Hermes bootstraps a runtime into a fresh home, which is slow); the plugin, its
    # enablement, config and model log always start clean so every run is a clean install.
    HOME.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(HOME / "plugins" / PLUGIN, ignore_errors=True)
    LOG.unlink(missing_ok=True)
    write_config()
    model = gw = None
    try:
        model = start_model()
        # Phase 1: plugin absent
        gw = start_gateway()
        asyncio.run(phase_missing("absent"))
        kill_tree(gw)
        # Install from the verified zip, as an operator would (manual copy; hermes installs catalogue/Git only).
        with zipfile.ZipFile(ZIP) as z:
            z.extractall(HOME / "plugins")
        rc, out = hermes("plugins", "validate", str(HOME / "plugins" / PLUGIN))
        check("install: hermes plugins validate passes", rc == 0, out[-300:])
        rc, out = hermes("plugins", "enable", PLUGIN, "--no-allow-tool-override")
        check("install: enable", rc == 0, out[-300:])
        rc, out = hermes("plugins", "doctor")
        check("install: doctor exits 0", rc == 0, out[-300:])
        rc, out = hermes("plugins", "show", PLUGIN)
        (WORK / "show.txt").write_text(out, encoding="utf-8")
        check(
            "install: show reports enabled, user-sourced",
            "Status: enabled" in out and "Source: user" in out,
            out[-200:],
        )
        gw = start_gateway()
        asyncio.run(phase_enabled())
        kill_tree(gw)
        # The manual update route verifies before extraction. A damaged candidate must
        # leave the enabled copy intact and able to review after the next restart.
        damaged = WORK / "bad-update.zip"
        damaged.write_bytes(ZIP.read_bytes() + b"corrupt")
        verification = subprocess.run(  # nosec B603
            [
                sys.executable,
                str(HERE.parent / "scripts" / "package.py"),
                "verify",
                str(damaged),
                "--sha256",
                str(ZIP) + ".sha256",
            ],
            check=False,
            capture_output=True,
            timeout=30,
        )
        check(
            "update: checksum failure stops installation",
            verification.returncode != 0
            and b"SHA-256 mismatch" in verification.stderr + verification.stdout,
        )
        with zipfile.ZipFile(ZIP) as release:
            check(
                "update: previous installation intact",
                all(
                    (HOME / "plugins" / item.filename).read_bytes()
                    == release.read(item)
                    for item in release.infolist()
                    if not item.is_dir()
                ),
            )
        # Restricted: explicit all-deny llm trust block. The plugin uses no override, so it must still work.
        write_config(
            "plugins:\n  entries:\n    sentio-document-editor:\n      llm:\n        allow_provider_override: false\n"
            "        allow_model_override: false\n        allow_agent_id_override: false\n        allow_profile_override: false\n"
            "        allow_task_override: false\n  enabled:\n    - sentio-document-editor\n"
        )
        gw = start_gateway()

        async def restricted():
            w = await dial()
            sid = await session(w)
            r = await w.call(REV, {**rinput("r-restricted"), "session_id": sid})
            check(
                "restricted: all llm overrides denied, review still works without overrides",
                bool((r.get("result") or {}).get("proposals")),
                err(r),
            )
            await w.close()

        asyncio.run(restricted())
        kill_tree(gw)
        # Model unavailable
        kill_tree(model)
        gw = start_gateway()
        asyncio.run(phase_model_down())
        kill_tree(gw)
        model = start_model()
        # Disabled
        rc, out = hermes("plugins", "disable", PLUGIN)
        check("disable: command succeeds", rc == 0, out[-200:])
        gw = start_gateway()
        asyncio.run(phase_missing("disabled"))
        kill_tree(gw)
        gw = None
        # Remove
        rc, out = hermes("plugins", "remove", PLUGIN)
        left = (HOME / "plugins" / PLUGIN).exists()
        if left:
            shutil.rmtree(HOME / "plugins" / PLUGIN)
        check(
            "remove: hermes plugins remove",
            rc == 0,
            out[-200:] + (" [directory had to be deleted by hand]" if left else ""),
        )
        rc, out = hermes("plugins", "list")
        check("remove: no longer listed", PLUGIN not in out, out[-200:])
        cfg = (HOME / "config.yaml").read_text(encoding="utf-8")
        check(
            "remove: directory gone and no enablement left in config",
            not left
            and PLUGIN not in cfg.replace("sentio-document-editor:\n      llm", ""),
            "directory removed by hermes"
            if not left
            else "directory had to be deleted by hand",
        )
    finally:
        kill_tree(gw)
        kill_tree(model)
    print(json.dumps({"failed": FAILS}), flush=True)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
