"""Local fixtures only. No Feishu sessions, user files or cloud tasks."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import deploy
import preflight


HELP = "Usage: lark-cli auth status [flags]\n  --json\n  --verify\n"
PRIVATE = "sensitive-fixture"


class PreflightTest(unittest.TestCase):
    def mock(self, *args, **kwargs):
        p = patch(*args, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "skill"
        self.mock("preflight.ROOT", root)
        for name in preflight.REQUIRED:
            file = root / name
            file.parent.mkdir(exist_ok=True, parents=True)
            file.write_text("fixture", encoding="utf8")
        self.state = Path(tmp.name) / PRIVATE
        self.which = self.mock("preflight.shutil.which", return_value="lark-cli")
        self.run = self.mock("preflight.subprocess.run", return_value=subprocess.CompletedProcess(
            [], 0, HELP, PRIVATE))
        self.identity = self.mock("deploy.identity", return_value="ou_" + PRIVATE)

    def invoke(self, *args, state=None):
        stream = io.StringIO()
        with patch.object(sys, "argv", ["preflight.py", "--state-dir", str(state or self.state), *args]), \
                redirect_stdout(stream):
            code = preflight.main()
        self.assertNotIn(PRIVATE, stream.getvalue())
        result = json.loads(stream.getvalue())
        self.assertEqual(code, 0 if result["status"] == "compatible" else 1)
        self.assertEqual(bool(result["issues"]), code != 0)
        return result

    def test_default_accepts_no_images_and_does_not_write_or_log_in(self):
        result = self.invoke()
        self.assertEqual(result["status"], "compatible")
        self.assertEqual(result["state_dir"], "parent_accessible")
        self.assertEqual(result["identity"], "not_checked")
        self.assertFalse(self.state.exists())
        self.identity.assert_not_called()
        self.run.assert_called_once()
        self.assertEqual(self.run.call_args.args[0], ["lark-cli", "auth", "status", "--help"])

    def test_cloud_marker_requires_host_checks_even_after_verification(self):
        result = self.invoke("--environment", "cloud", "--verify-identity")
        self.assertEqual(result["environment"], "cloud")
        self.assertEqual(result["identity"], "verified")
        self.identity.assert_called_once_with()
        for term in ("云电脑", "下次运行", "许可", "调度", "送达"):
            self.assertIn(term, "".join(result["host_checks"]))

    def test_missing_cli(self):
        self.which.return_value = None
        result = self.invoke("--verify-identity")
        self.assertEqual(result["auth_status"], "missing")
        self.assertEqual(result["identity"], "skipped")
        self.run.assert_not_called()
        self.identity.assert_not_called()

    def test_unsupported_auth_with_missing_or_similar_flags(self):
        for status, msg in [(1, "unknown command auth"), (0, "usage: lark-cli --json --verify"),
                            (0, HELP.replace("--verify", "--verify-extra")),
                            (0, HELP.replace("--json", "--jsonl"))]:
            with self.subTest(msg=msg):
                self.run.return_value = subprocess.CompletedProcess([], status, msg, PRIVATE)
                result = self.invoke("--environment", "cloud", "--verify-identity")
                self.assertEqual(result["status"], "blocked")
                self.assertEqual(result["auth_status"], "unsupported")
        self.identity.assert_not_called()

    def test_cli_timeout(self):
        self.run.side_effect = subprocess.TimeoutExpired(PRIVATE, 12)
        self.assertEqual(self.invoke()["auth_status"], "unavailable")

    def test_identity_error_redacted(self):
        self.identity.side_effect = [RuntimeError(PRIVATE), None]
        for _ in range(2):
            result = self.invoke("--verify-identity")
            self.assertEqual(result["status"], "blocked")
            self.assertEqual(result["identity"], "blocked")

    def test_incomplete_bundle_and_old_python(self):
        (preflight.ROOT / "scripts/plan.py").unlink()
        with patch.object(sys, "version_info", (3, 8, 0)):
            result = self.invoke("--verify-identity")
        self.assertEqual(result["status"], "blocked")
        self.assertIn("scripts/plan.py", result["missing_files"])
        self.assertIn("Python", "".join(result["issues"]))
        self.identity.assert_not_called()
        with patch.object(Path, "is_file", side_effect=PermissionError(PRIVATE)):
            self.assertEqual(self.invoke()["status"], "blocked")

    def test_state_path_invalid_or_inside_skill(self):
        self.state.write_text("fixture", encoding="utf8")
        for target in (self.state, preflight.ROOT / PRIVATE):
            self.assertEqual(self.invoke(state=target)["state_dir"], "blocked")


if __name__ == "__main__":
    unittest.main()
