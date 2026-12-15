import sys
import importlib.util
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "sde_package", HERE / "scripts" / "package.py"
)
pkg = importlib.util.module_from_spec(spec)

sys.modules["sde_package"] = pkg
spec.loader.exec_module(pkg)


def rewrite_zip(src: Path, dst: Path, edit):
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w") as zout:
        for info in zin.infolist():
            data = edit(info.filename, zin.read(info))
            if data is not None:
                zout.writestr(info.filename, data)


class Packaging(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="sde-pkg-test-"))
        cls.manifest = pkg.build(cls.tmp / "a")
        cls.archive = cls.tmp / "a" / cls.manifest["archive"]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def reseal(self, name, edit):
        out = self.tmp / name
        out.mkdir(exist_ok=True)
        archive = out / self.archive.name
        rewrite_zip(self.archive, archive, edit)
        (out / (archive.name + ".sha256")).write_text(
            f"{pkg.sha256_bytes(archive.read_bytes())}  {archive.name}\n"
        )
        return archive

    def test_build_is_reproducible_and_checksum_matches(self):
        again = pkg.build(self.tmp / "b")
        self.assertEqual(again["sha256"], self.manifest["sha256"])
        self.assertEqual(
            self.archive.read_bytes(), (self.tmp / "b" / self.archive.name).read_bytes()
        )
        self.assertEqual(
            pkg.sha256_bytes(self.archive.read_bytes()), self.manifest["sha256"]
        )
        self.assertIn(self.manifest["version"], self.archive.name)

    def test_layout_has_no_dev_files(self):
        with zipfile.ZipFile(self.archive) as z:
            names = z.namelist()
        self.assertEqual(names, sorted(names))
        self.assertIn("sentio-document-editor/plugin.yaml", names)
        self.assertIn(
            "sentio-document-editor/skills/sentio-document-editor/SKILL.md", names
        )
        self.assertFalse(
            [
                n
                for n in names
                if "/tests/" in n or "__pycache__" in n or n.endswith(".pyc")
            ]
        )

    def test_clean_staging_verifies(self):
        result = pkg.verify(self.archive)
        self.assertEqual(result["version"], self.manifest["version"])
        self.assertEqual(len(result["tools"]), 4)
        self.assertEqual(result["caps"]["version"], 1)
        self.assertIn("sentio.document.review", result["rpc"])

    def test_tampered_archive_fails_checksum(self):
        bad = self.tmp / "tamper"
        bad.mkdir()
        target = bad / self.archive.name
        target.write_bytes(self.archive.read_bytes() + b"x")
        (bad / (target.name + ".sha256")).write_text(
            (self.archive.parent / (self.archive.name + ".sha256")).read_text()
        )
        with self.assertRaisesRegex(pkg.PackageError, "SHA-256"):
            pkg.verify(target)

    def test_missing_checksum_file(self):
        lone = self.tmp / "lone"
        lone.mkdir()
        shutil.copy(self.archive, lone)
        with self.assertRaisesRegex(pkg.PackageError, "checksum file"):
            pkg.verify(lone / self.archive.name)

    def test_missing_skill_fails(self):
        bad = self.reseal("noskill", lambda n, d: None if n.endswith("SKILL.md") else d)
        with self.assertRaisesRegex(pkg.PackageError, "missing skills"):
            pkg.verify(bad)

    def test_version_mismatch_fails(self):
        bad = self.reseal(
            "vers",
            lambda n, d: (
                d.replace(b"PLUGIN_VERSION = ", b'PLUGIN_VERSION = "9.9.9"  # ')
                if n.endswith("__init__.py")
                else d
            ),
        )
        with self.assertRaisesRegex(pkg.PackageError, "differ"):
            pkg.verify(bad)

    def test_traversal_and_dev_files_rejected(self):
        out = self.tmp / "trav"
        out.mkdir()
        archive = out / self.archive.name
        shutil.copy(self.archive, archive)
        with zipfile.ZipFile(archive, "a") as z:
            z.writestr("sentio-document-editor/../evil.py", "x")
        (out / (archive.name + ".sha256")).write_text(
            f"{pkg.sha256_bytes(archive.read_bytes())}  x\n"
        )
        with self.assertRaisesRegex(pkg.PackageError, "unsafe"):
            pkg.verify(archive)
        archive2 = self.reseal("dev", lambda n, d: d)
        with zipfile.ZipFile(archive2, "a") as z:
            z.writestr("sentio-document-editor/__pycache__/x.pyc", "x")
        (archive2.parent / (archive2.name + ".sha256")).write_text(
            f"{pkg.sha256_bytes(archive2.read_bytes())}  x\n"
        )
        with self.assertRaisesRegex(pkg.PackageError, "development file"):
            pkg.verify(archive2)

    def test_broken_plugin_fails_registration(self):
        bad = self.reseal(
            "broken",
            lambda n, d: (
                d.replace(b"def register(ctx)", b"def register_(ctx)")
                if n.endswith("/__init__.py")
                else d
            ),
        )
        with self.assertRaisesRegex(pkg.PackageError, "failed to register"):
            pkg.verify(bad)


if __name__ == "__main__":
    unittest.main()
