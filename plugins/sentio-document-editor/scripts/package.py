#!/usr/bin/env python3
"""Reproducible package build and verification for sentio-document-editor.

    python plugins/sentio-document-editor/scripts/package.py build  --out DIR
    python plugins/sentio-document-editor/scripts/package.py verify ARCHIVE [--sha256 FILE]

`build` writes `sentio-document-editor-<version>.zip`, a `.sha256` file and a `.manifest.json`.
The zip is deterministic: sorted entries, fixed timestamps and modes, no tests or caches.
`verify` checks the checksum, archive safety, layout and version, then loads the extracted plugin
with a fake context in a separate interpreter. It never touches a Hermes profile.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re

# Only invoke known executables with argument lists and no shell.
import subprocess  # nosec B404
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

NAME = "sentio-document-editor"
ROOT = Path(__file__).resolve().parents[1]
FIXED_TIME = (2026, 1, 1, 0, 0, 0)
INCLUDE_FILES = [
    "plugin.yaml",
    "__init__.py",
    "contract.py",
    "grants.py",
    "reviewer.py",
    "rpc.py",
    "tools.py",
    "README.md",
]
INCLUDE_DIRS = ["contract", "skills"]
REQUIRED = [
    "plugin.yaml",
    "__init__.py",
    f"skills/{NAME}/SKILL.md",
    "contract/v1/capabilities.response.json",
    "contract/v1/review.request.json",
    "contract/v1/review.response.json",
]
SKIP_PARTS = {"__pycache__", ".pytest_cache"}


class PackageError(Exception):
    pass


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def manifest_version(text: str) -> str:
    m = re.search(
        r"^version:\s*['\"]?([0-9]+\.[0-9]+\.[0-9]+)['\"]?\s*$", text, re.MULTILINE
    )
    if not m:
        raise PackageError("plugin.yaml has no semantic version")
    return m.group(1)


def init_version(text: str) -> str:
    m = re.search(r'^PLUGIN_VERSION\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not m:
        raise PackageError("__init__.py has no PLUGIN_VERSION")
    return m.group(1)


def check_versions(root: Path) -> str:
    version = manifest_version((root / "plugin.yaml").read_text(encoding="utf-8"))
    if init_version((root / "__init__.py").read_text(encoding="utf-8")) != version:
        raise PackageError("plugin.yaml version and __init__.PLUGIN_VERSION differ")
    return version


def collect(root: Path) -> list[str]:
    rels = list(INCLUDE_FILES)
    for d in INCLUDE_DIRS:
        rels += [
            p.relative_to(root).as_posix()
            for p in (root / d).rglob("*")
            if p.is_file() and not SKIP_PARTS & set(p.parts) and p.suffix != ".pyc"
        ]
    missing = [r for r in rels if not (root / r).is_file()]
    if missing:
        raise PackageError(f"missing source files: {missing}")
    return sorted(rels)


def build(out: Path, root: Path = ROOT) -> dict:
    version = check_versions(root)
    files = collect(root)
    out.mkdir(parents=True, exist_ok=True)
    archive = out / f"{NAME}-{version}.zip"
    entries = {}
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for rel in files:
            # Normalise line endings so a Windows checkout and a Linux checkout produce the same bytes.
            data = (root / rel).read_bytes().replace(b"\r\n", b"\n")
            info = zipfile.ZipInfo(f"{NAME}/{rel}", FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, data, compresslevel=9)
            entries[rel] = sha256_bytes(data)
    digest = sha256_bytes(archive.read_bytes())
    (out / f"{archive.name}.sha256").write_text(
        f"{digest}  {archive.name}\n", encoding="utf-8", newline="\n"
    )
    manifest = {
        "name": NAME,
        "version": version,
        "archive": archive.name,
        "sha256": digest,
        "files": entries,
    }
    (out / f"{NAME}-{version}.manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return manifest


PROBE = r"""
import importlib.util, json, sys
from pathlib import Path
root = Path(sys.argv[1])
spec = importlib.util.spec_from_file_location("sde_pkg", root / "__init__.py", submodule_search_locations=[str(root)])
mod = importlib.util.module_from_spec(spec); sys.modules["sde_pkg"] = mod; spec.loader.exec_module(mod)
class Ctx:
    profile_name = "probe"; llm = None
    def __init__(s): s.tools, s.rpc, s.hooks, s.skills = {}, {}, {}, {}
    def register_tool(s, name, **kw): s.tools[name] = kw
    def register_rpc(s, name, h): s.rpc[name] = h
    def register_hook(s, name, cb): s.hooks[name] = cb
    def register_skill(s, name, path, description=""): s.skills[name] = Path(path)
ctx = Ctx(); mod.register(ctx)
caps = ctx.rpc["sentio.document.capabilities"]({"version": 1}, session_id="probe")
print(json.dumps({"version": mod.PLUGIN_VERSION, "tools": sorted(ctx.tools), "rpc": sorted(ctx.rpc),
                  "skill": all(p.is_file() for p in ctx.skills.values()) and bool(ctx.skills), "caps": caps}))
"""


def verify(archive: Path, checksum_file: Path | None = None) -> dict:
    data = archive.read_bytes()
    sidecar = checksum_file or archive.with_name(archive.name + ".sha256")
    if not sidecar.is_file():
        raise PackageError("checksum file not found")
    expected = sidecar.read_text(encoding="utf-8").split()[0].lower()
    if sha256_bytes(data) != expected:
        raise PackageError("SHA-256 mismatch")
    with tempfile.TemporaryDirectory(prefix="sde-verify-") as tmp:
        dest = Path(tmp).resolve() / "extract"
        dest.mkdir()
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                p = PurePosixPath(info.filename)
                if (
                    p.is_absolute()
                    or ".." in p.parts
                    or "\\" in info.filename
                    or p.parts[:1] != (NAME,)
                ):
                    raise PackageError(f"unsafe or misplaced entry: {info.filename}")
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    raise PackageError(f"symlink entry: {info.filename}")
                if (
                    SKIP_PARTS & set(p.parts)
                    or p.suffix == ".pyc"
                    or "tests" in p.parts
                ):
                    raise PackageError(f"development file in package: {info.filename}")
            z.extractall(dest)
        plugin = dest / NAME
        for rel in REQUIRED:
            if not (plugin / rel).is_file():
                raise PackageError(f"missing {rel}")
        version = check_versions(plugin)
        if version not in archive.name:
            raise PackageError("archive name does not carry the plugin version")
        run = subprocess.run(  # nosec B603
            [sys.executable, "-I", "-c", PROBE, str(plugin)],
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
            cwd=tmp,
        )
        if run.returncode != 0:
            raise PackageError(
                f"plugin failed to register: {run.stderr.strip().splitlines()[-1:]}"
            )
        probe = json.loads(run.stdout)
        if (
            probe["version"] != version
            or len(probe["tools"]) != 4
            or not probe["skill"]
        ):
            raise PackageError(f"unexpected registration: {probe}")
        if probe["caps"].get("version") != 1 or "review" not in probe["caps"]:
            raise PackageError("capabilities response breaks contract v1")
        return {"version": version, "sha256": expected, **probe}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--out", type=Path, required=True)
    v = sub.add_parser("verify")
    v.add_argument("archive", type=Path)
    v.add_argument("--sha256", type=Path)
    a = ap.parse_args(argv)
    try:
        result = build(a.out) if a.cmd == "build" else verify(a.archive, a.sha256)
    except (PackageError, zipfile.BadZipFile, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(json.dumps({k: v for k, v in result.items() if k != "files"}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
