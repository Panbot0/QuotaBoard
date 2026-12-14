import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from app import scheduler as scheduler_module
from app.providers import gemini


def usage_output(*groups, **extra):
    return json.dumps({
        "status": "SUCCESS", "conversation_id": "", "num_turns": 0,
        "command": {"name": "usage", "data": {"groups": groups}},
    } | extra)


class GeminiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        install = root / "agy/bin"
        install.mkdir(parents=True)
        self.cli = install / ("agy.exe" if os.name == "nt" else "agy")
        self.cli.touch()
        self.enterContext(patch.dict(os.environ, {"LOCALAPPDATA": self.temp.name, "APPDATA": self.temp.name}))
        self.enterContext(patch.object(Path, "home", return_value=root))
        self.enterContext(patch("os.get_exec_path", return_value=[]))

    def mock_cli(self, stdout="", stderr="", returncode=0):
        return self.enterContext(patch.object(
            gemini.subprocess, "run",
            return_value=subprocess.CompletedProcess([], returncode, stdout, stderr),
        ))

    def test_official_cli_refresh_preserves_window_labels(self):
        run = self.mock_cli(usage_output(
            {"buckets": [{"id": "3p-5h", "window": "5h", "remaining_fraction": 0.75}]},
            {"buckets": [
                {"id": "gemini-weekly", "window": "weekly", "remaining_fraction": 1,
                 "reset_time": "1970-01-01T00:00:00Z"},
                {"id": "gemini-5h", "window": "5h", "remaining_fraction": 0,
                 "reset_time": "2030-01-01T00:00:00Z"},
                {"id": "gemini-disabled", "window": "5h", "disabled": True},
            ]},
        ))
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-placeholder"}):
            result = gemini.fetch({})
        self.assertTrue(result.ok)
        self.assertEqual([(w["label"], w["used"], w["reset_at"]) for w in result.windows], [
            ("5 小时", 100, dt.datetime(2030, 1, 1, tzinfo=dt.timezone.utc).timestamp()),
            ("本周", 0, None),
        ])
        self.assertEqual(result.metrics, [{"label": "Claude / GPT 模型", "value": "5h 75%"}])
        args = run.call_args.args[0]
        self.assertEqual(Path(args[0]), self.cli)
        self.assertEqual(args[-2:], ["usage", "--json"])
        self.assertEqual(run.call_args.kwargs["timeout"], 25)
        self.assertEqual(run.call_args.kwargs["stdin"], subprocess.DEVNULL)
        self.assertNotIn("GEMINI_API_KEY", run.call_args.kwargs["env"])

    def test_signed_out_uses_local_instructions_without_echoing_cli_output(self):
        self.mock_cli(stderr="Authentication required: https://example.invalid/private", returncode=1)
        result = gemini.fetch({})
        self.assertFalse(result.configured)
        self.assertIn("登录", result.note)
        self.assertNotIn("https", result.note)

    def test_cli_missing_has_installation_instructions(self):
        self.cli.unlink()
        result = gemini.fetch({})
        self.assertFalse(result.configured)
        self.assertIn("1.5.22", result.note)

    def test_managed_runtime_keeps_local_and_separate_accounts_distinct(self):
        root = Path(self.temp.name)
        token = root / ".gemini/antigravity-acp/antigravity-oauth-token"
        token.parent.mkdir(parents=True)
        token.write_text('{"id_token_email":"local@example.test"}')
        for version in ("1.5.9", "1.5.29", "1.5.30"):
            path = root / "OpenBot/provider-runtimes/antigravity/win32-x64" / version / "bin/antigravity.exe"
            path.parent.mkdir(parents=True)
            path.touch()
        self.assertEqual(gemini._find_cli(), self.cli)
        self.cli.unlink()
        self.assertEqual(gemini._find_cli(), path)
        with gemini._query_home(path, None) as home:
            self.assertEqual(gemini._username(home), "local@example.test")
        self.assertFalse(home.exists())
        self.assertTrue(token.exists())
        with gemini._query_home(path, root / "other") as home:
            self.assertEqual(home, root / "other")
            self.assertEqual(gemini._username(home), "")

    def test_managed_runtime_allows_noncanonical_appdata_but_rejects_escaped_binary(self):
        self.cli.unlink()
        root = Path(self.temp.name)
        long_dir = root / "runneradmin-long-profile-dir"
        path = long_dir / "OpenBot/provider-runtimes/antigravity/win32-x64/1.5.30/bin/antigravity.exe"
        path.parent.mkdir(parents=True)
        path.touch()

        aliased = long_dir / "nested" / ".."
        aliased.parent.mkdir()
        with patch.dict(os.environ, {"APPDATA": str(aliased)}):
            found = gemini._find_cli()
            self.assertIsNotNone(found)
            self.assertEqual(found.resolve(), path.resolve())

        if os.name == "nt":
            import ctypes
            buf = ctypes.create_unicode_buffer(512)
            if ctypes.windll.kernel32.GetShortPathNameW(str(long_dir), buf, len(buf)):
                with patch.dict(os.environ, {"APPDATA": buf.value}):
                    found = gemini._find_cli()
                    self.assertIsNotNone(found)
                    self.assertEqual(found.resolve(), path.resolve())

        escaped = root / "outside/antigravity.exe"
        real_resolve = Path.resolve
        def fake_resolve(p, *args, **kwargs):
            return escaped if p.name == "antigravity.exe" else real_resolve(p, *args, **kwargs)
        with patch.dict(os.environ, {"APPDATA": str(long_dir)}), patch.object(Path, "resolve", fake_resolve):
            self.assertIsNone(gemini._find_cli())

    def test_invalid_or_unrelated_quota_does_not_show_gemini_as_full(self):
        self.mock_cli(usage_output({"buckets": [
            {"id": "3p-5h", "window": "5h", "remaining_fraction": 0.3},
            {"id": "gemini-weekly", "window": "weekly", "remaining_fraction": float("nan")},
        ]}))
        result = gemini.fetch({})
        self.assertFalse(result.ok)
        self.assertFalse(result.windows)
        self.assertTrue(result.error)

    def test_model_prompt_is_not_accepted_as_quota(self):
        self.mock_cli(usage_output({"buckets": [
            {"id": "gemini-5h", "window": "5h", "remaining_fraction": 1},
        ]}, num_turns=1))
        self.assertFalse(gemini.fetch({}).ok)

    def test_recent_success_does_not_run_a_second_cli_process(self):
        scheduler = scheduler_module.Scheduler()
        self.addCleanup(scheduler.stop)
        scheduler.results["gemini"] = {"ok": True, "fetched_at": scheduler_module.time.time()}
        with patch.object(scheduler_module.config, "load", return_value={"accounts": [{"id": "gemini", "provider": "gemini"}]}), \
                patch.object(scheduler._pool, "submit") as submit:
            self.assertEqual(scheduler.refresh("gemini"), [])
            submit.assert_not_called()
            scheduler.results["gemini"]["fetched_at"] -= 61
            self.assertEqual(scheduler.refresh("gemini"), ["gemini"])
            submit.assert_called_once()
