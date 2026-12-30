"""Exercise the offline installer in temporary directories only."""
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).absolute().parents[1] / "scripts"))
import install


class InstallTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.repo = self.work / "source"
        self.root = self.work / "技能 根目录"
        self.target = self.root / "site-radar"
        for name in install.FILES:
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            # Exercise the actual Python modules with synthetic non-code assets.
            data = (install.source_bytes(install.SOURCE, name)
                    if name.startswith("scripts/") else b"public fixture")
            path.write_bytes(data)

    def run_script(self, path, *args):
        return subprocess.run(
            [sys.executable, "-B", str(path), *map(str, args)],
            cwd=self.work, capture_output=True, encoding="utf-8", timeout=30,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONPATH": ""},
        )

    def run_install(self):
        return self.run_script(self.repo / "scripts/install.py", "--skills-dir", self.root, "--files-only")

    def test_default_starts_deployment_from_target_and_never_silently_uses_demo(self):
        for offline in (False, True):
            target = self.work / str(offline)
            extra = ["--offline"] if offline else []
            with patch.object(sys, "argv", ["install.py", "--skills-dir", str(target), *extra]), \
                    patch("install.subprocess.call", return_value=1) as runner:
                self.assertEqual(install.main(), 1)
                script = "demo.py" if offline else "deploy.py"
                runner.assert_called_once_with([sys.executable, "-B", str(target/"site-radar"/"scripts"/script)])

    def link_directory(self, path, destination):
        try:
            path.symlink_to(destination, target_is_directory=True)
        except OSError as exc:
            if getattr(exc, "winerror", None) != 1314:
                raise
            # Standard Windows users can create junctions without symlink privileges.
            import _winapi
            _winapi.CreateJunction(str(destination), str(path))

    def test_install_and_demo_from_unrelated_cwd(self):
        self.root.mkdir()
        for name in ("config.json", ".git/config", ".env", "scripts/extra.py",
                     "scripts/__pycache__/x.pyc", "docs/images/private.png"):
            extra = self.repo / name
            extra.parent.mkdir(parents=True, exist_ok=True)
            extra.write_bytes(b"private fixture")
        result = self.run_install()
        self.assertEqual(result.returncode, 0, result.stderr)
        actual = {p.relative_to(self.target).as_posix() for p in self.target.rglob("*") if p.is_file()}
        self.assertEqual(actual, set(install.FILES))
        self.assertFalse((self.target / ".git").exists())
        for name in actual:
            self.assertEqual((self.target / name).read_bytes(), (self.repo / name).read_bytes())
        demo = self.run_script(self.target / "scripts/demo.py")
        self.assertEqual(demo.returncode, 0, demo.stderr)
        self.assertIn("模拟提醒候选 1", demo.stdout)
        self.assertIn("复跑 | 清单 5 | 本轮新增 0", demo.stdout)

    def test_new_root_then_refuse_overwrite(self):
        result = self.run_install()
        self.assertEqual(result.returncode, 0, result.stderr)
        conf = self.target / "config.json"
        conf.write_bytes(b"keep")
        (self.repo / "SKILL.md").write_bytes(b"changed")
        self.assertNotEqual(self.run_install().returncode, 0)
        self.assertEqual(conf.read_bytes(), b"keep")
        self.assertEqual((self.target / "SKILL.md").read_bytes(), b"public fixture")

    def test_refuse_even_empty_existing_directory(self):
        self.target.mkdir(parents=True)
        self.assertNotEqual(self.run_install().returncode, 0)
        self.assertEqual(list(self.target.iterdir()), [])

    def test_missing_required_source_leaves_no_partial_install(self):
        (self.repo / "SKILL.md").unlink()
        self.assertNotEqual(self.run_install().returncode, 0)
        self.assertFalse(self.target.exists())

    def test_refuse_source_file_symlink(self):
        path = self.repo / "SKILL.md"
        path.unlink()
        try:
            path.symlink_to(self.repo / "README.md")
        except OSError as exc:
            if getattr(exc, "winerror", None) != 1314:
                raise
            # Simulate the lstat result when Windows forbids creating file links.
            lstat = Path.lstat
            def linked_stat(p):
                return SimpleNamespace(st_mode=stat.S_IFLNK) if p == path else lstat(p)
            with patch.object(Path, "lstat", linked_stat), self.assertRaisesRegex(ValueError, "符号链接"):
                install.source_bytes(self.repo, "SKILL.md")
        else:
            self.assertNotEqual(self.run_install().returncode, 0)
        self.assertFalse(self.target.exists())

    def test_refuse_source_directory_symlink(self):
        path = self.repo / "references"
        path.rename(self.work / "other")
        self.link_directory(path, self.work / "other")
        self.assertNotEqual(self.run_install().returncode, 0)
        self.assertFalse(self.target.exists())

    def test_refuse_linked_destination(self):
        other = self.work / "other"
        other.mkdir()
        self.link_directory(self.root, other)
        self.assertNotEqual(self.run_install().returncode, 0)
        self.assertEqual(list(other.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
