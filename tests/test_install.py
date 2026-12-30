"""Exercise the offline installer in temporary directories only."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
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

    def test_real_install_preflights_installed_copy_then_deploys(self):
        for environment in ("local", "cloud"):
            root = self.work / environment
            scripts = root / "site-radar/scripts"
            state_args = ["--state-dir", str(self.work / "个人状态")] if environment == "cloud" else []
            opts = ["--environment", environment] if environment == "cloud" else []
            argv = ["install.py", "--skills-dir", str(root), *opts, *state_args]
            def check(cmd, **kwargs):
                self.assertTrue((scripts / "preflight.py").is_file())
                runner.assert_not_called()
                self.assertEqual(cmd, [sys.executable, "-B", str(scripts / "preflight.py"),
                                       "--environment", environment, *state_args])
                return subprocess.CompletedProcess(cmd, 0, '{"status":"compatible"}')
            with self.subTest(environment=environment), patch.object(sys, "argv", argv), \
                    patch("install.subprocess.run", side_effect=check) as preflight, \
                    patch("install.subprocess.call", return_value=1) as runner:
                self.assertEqual(install.main(), 1)
                preflight.assert_called_once()
                runner.assert_called_once_with([sys.executable, "-B", str(scripts / "deploy.py"), *state_args])

    def test_preflight_failure_keeps_copy_stops_deploy_and_returns_safe_json(self):
        for label, payload, code in (("blocked", '{"status":"blocked","auth_status":"missing"}', 4),
                                     ("broken", "private diagnostic", 0)):
            root = self.work / label
            argv = ["install.py", "--skills-dir", str(root), "--environment", "cloud", "--apply"]
            stdout, stderr = StringIO(), StringIO()
            result = subprocess.CompletedProcess([], code, payload, "private diagnostic")
            with self.subTest(label=label), patch.object(sys, "argv", argv), \
                    patch("install.subprocess.run", return_value=result), \
                    patch("install.subprocess.call") as runner, \
                    redirect_stdout(stdout), redirect_stderr(stderr):
                self.assertEqual(install.main(), code or 1)
                runner.assert_not_called()
                report = json.loads(stdout.getvalue())
                self.assertEqual(report["status"], "blocked")
                if code:
                    self.assertEqual(report["auth_status"], "missing")
                self.assertIn("文件已复制", stderr.getvalue())
                self.assertIn("无需重复安装", stderr.getvalue())
                self.assertNotIn("private diagnostic", stdout.getvalue() + stderr.getvalue())
                self.assertNotIn(str(root), stdout.getvalue() + stderr.getvalue())
                self.assertTrue((root / "site-radar/SKILL.md").is_file())

    def test_offline_and_files_only_skip_preflight(self):
        for mode in ("--offline", "--files-only"):
            root = self.work / mode
            argv = ["install.py", "--skills-dir", str(root), mode]
            with self.subTest(mode=mode), patch.object(sys, "argv", argv), \
                    patch("install.subprocess.run") as preflight, \
                    patch("install.subprocess.call", return_value=0) as runner:
                self.assertIn(install.main(), (None, 0))
                preflight.assert_not_called()
                if mode == "--offline":
                    runner.assert_called_once_with([sys.executable, "-B", str(root / "site-radar/scripts/demo.py")])
                else:
                    runner.assert_not_called()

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

    def test_community_package_without_images_installs_and_runs_offline(self):
        images = {"docs/images/panel.png", "docs/images/preferences.png"}
        for name in images:
            (self.repo / name).unlink()
        (self.repo / "docs/images").rmdir()
        result = self.run_script(self.repo / "scripts/install.py", "--skills-dir", self.root, "--offline")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("复跑 | 清单 5 | 本轮新增 0", result.stdout)
        actual = {p.relative_to(self.target).as_posix() for p in self.target.rglob("*") if p.is_file()}
        self.assertEqual(actual, set(install.FILES) - images)
        self.assertIn("scripts/preflight.py", actual)
        self.assertIn("tests/test_preflight.py", actual)

    def test_either_image_can_be_absent(self):
        with patch.object(install, "SOURCE", self.repo):
            for name in ("docs/images/panel.png", "docs/images/preferences.png"):
                with self.subTest(missing=name):
                    path = self.repo / name
                    path.unlink()
                    target = install.install(self.root / path.stem)
                    actual = {p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file()}
                    self.assertEqual(actual, set(install.FILES) - {name})
                    path.write_bytes(b"public fixture")

    def test_optional_images_still_reject_linked_directories(self):
        path = self.repo / "docs/images"
        other = self.work / "other"
        path.rename(other)
        self.link_directory(path, other)
        with patch.object(install, "SOURCE", self.repo), self.assertRaisesRegex(ValueError, "符号链接"):
            install.install(self.root)
        self.assertFalse(self.root.exists())

    def test_optional_images_still_require_read_access(self):
        original = install.source_bytes
        def read(source, name):
            if name == "docs/images/preferences.png":
                raise PermissionError(name)
            return original(source, name)
        with patch.object(install, "SOURCE", self.repo), patch.object(install, "source_bytes", read), \
                self.assertRaises(PermissionError):
            install.install(self.root)
        self.assertFalse(self.root.exists())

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
        for name in ("SKILL.md", "scripts/deploy.py", "scripts/preflight.py",
                     "tests/test_preflight.py", "references/tables.json", "docs/USER_GUIDE.md"):
            with self.subTest(missing=name):
                path = self.repo / name
                data = path.read_bytes()
                path.unlink()
                result = self.run_install()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(path.name, result.stderr)
                self.assertFalse(self.root.exists())
                path.write_bytes(data)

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
