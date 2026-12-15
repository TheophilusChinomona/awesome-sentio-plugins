from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PLUGINS_DIR = ROOT / "plugins"


def test_expected_ecc_plugin_count():
    plugin_dirs = sorted(p for p in PLUGINS_DIR.glob("ecc-*") if p.is_dir())
    assert len(plugin_dirs) == 21


def test_every_plugin_has_manifest_and_init():
    plugin_dirs = sorted(p for p in PLUGINS_DIR.glob("ecc-*") if p.is_dir())
    for plugin_dir in plugin_dirs:
        assert (plugin_dir / "plugin.yaml").is_file(), f"missing plugin.yaml in {plugin_dir.name}"
        assert (plugin_dir / "__init__.py").is_file(), f"missing __init__.py in {plugin_dir.name}"


def test_every_plugin_has_skills_markdown_except_router():
    plugin_dirs = sorted(p for p in PLUGINS_DIR.glob("ecc-*") if p.is_dir())
    for plugin_dir in plugin_dirs:
        if plugin_dir.name == "ecc-auto-router":
            continue
        skills_dir = plugin_dir / "skills"
        assert skills_dir.is_dir(), f"missing skills/ directory in {plugin_dir.name}"
        assert any(skills_dir.glob("*.md")), f"no markdown skills in {plugin_dir.name}"


def test_required_workflows_exist_for_ci_cd():
    workflows_dir = ROOT / ".github" / "workflows"
    required = ["tests.yml", "lint.yml", "security.yml", "release.yml", "deploy-gate.yml"]
    for workflow in required:
        assert (workflows_dir / workflow).is_file(), f"missing workflow {workflow}"


DEPLOY_GATE = ROOT / ".github" / "workflows" / "deploy-gate.yml"


def test_deploy_gate_is_manual_read_only_smoke_only():
    text = DEPLOY_GATE.read_text(encoding="utf-8")
    assert "workflow_dispatch:" in text
    assert "contents: read" in text
    assert "persist-credentials: false" in text
    for forbidden in ("contents: write", "id-token: write", "pull_request_target", "write-all"):
        assert forbidden not in text, f"deploy-gate must not use {forbidden}"


def test_deploy_gate_does_not_interpolate_inputs_into_shell():
    lines = DEPLOY_GATE.read_text(encoding="utf-8").splitlines()
    in_run = False
    run_indent = 0
    for line in lines:
        stripped = line.strip()
        indent = len(line) - len(line.lstrip())
        if in_run and stripped and indent <= run_indent:
            in_run = False
        if in_run:
            assert "${{" not in line, f"expression interpolated in run script: {stripped}"
        if stripped.startswith("run:"):
            if "${{" in stripped:
                raise AssertionError(f"expression interpolated in run script: {stripped}")
            if stripped == "run: |" or stripped.startswith("run: |"):
                in_run = True
                run_indent = indent
