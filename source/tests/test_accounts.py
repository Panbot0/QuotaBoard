import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import accounts, config, server
from app.secretbox import SecretBox


class AccountTests(unittest.TestCase):
    def test_history_switches_with_profile_and_removal_cleans_owned_files(self):
        from app import store

        row = server.save_account(server.AccountBody(provider="grok"))
        aid = row["id"]
        old = accounts.profile_path(row)
        old.mkdir(parents=True)
        with patch.object(store, "history", return_value=[]) as read:
            server.history(aid)
            original_key = read.call_args.args[0]
            profile_id = aid + "-" + "a" * 32
            config.update(lambda cfg: cfg["accounts"][0].update(profile_id=profile_id))
            server.history(aid)
            self.assertNotEqual(read.call_args.args[0], original_key)
        current = config.DATA / "accounts" / profile_id
        current.mkdir()
        unrelated = config.DATA / "accounts" / ("b" * 32)
        unrelated.mkdir()
        server.delete_account(aid)
        self.assertFalse(old.exists())
        self.assertFalse(current.exists())
        self.assertTrue(unrelated.is_dir())

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(config, "DATA", root))
        self.enterContext(patch.object(config, "CONFIG_PATH", root / "config.json"))
        self.enterContext(patch.object(config, "BOX", SecretBox(root / "secrets.bin")))
        self.enterContext(patch.object(config, "_migrate_once", side_effect=AssertionError(
            "New accounts must not read the machine-wide legacy keyring")))
        self.refresh = self.enterContext(patch.object(server.scheduler, "invalidate"))

    def test_fresh_install_starts_empty_and_migrates_old_order(self):
        self.assertEqual(accounts.ordered(config.load()), [])
        config.save({"order": ["volc", "deepseek"], "enabled": {"volc": True, "deepseek": False}})
        rows = accounts.ordered(config.load())
        self.assertEqual([row["id"] for row in rows[:2]], ["volc", "deepseek"])
        self.assertFalse(rows[1]["enabled"])
        self.assertTrue(rows[0]["legacy"])

    def test_removing_legacy_card_clears_its_app_owned_key(self):
        config.save({"order": ["deepseek"]})
        config.BOX.set("deepseek_api_key", "test-only-old-key")
        config.BOX.set("volc_ak", "test-only-unrelated-key")
        server.delete_account("deepseek")
        self.assertEqual(config.BOX.get("deepseek_api_key"), "")
        self.assertEqual(config.BOX.get("volc_ak"), "test-only-unrelated-key")

    def test_failed_account_save_keeps_old_credentials_and_history(self):
        old = server.save_account(server.AccountBody(
            provider="deepseek", credentials={"deepseek_api_key": "old-test-key"}))
        with patch.object(config, "save", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                server.edit_account(old["id"], server.AccountBody(
                    provider="deepseek", credentials={"deepseek_api_key": "new-test-key"}))
        row = config.load()["accounts"][0]
        self.assertEqual(accounts.credentials(row)["deepseek_api_key"], "old-test-key")
        self.assertEqual(accounts.history_key(row, row["id"]), row["id"])

    def test_matching_providers_keep_distinct_keys_order_and_history_ids(self):
        make = lambda name, key: server.save_account(server.AccountBody(
            provider="deepseek", name=name, credentials={"deepseek_api_key": key}))
        first = make("Workspace A", "fixture-a")
        second = make("Workspace B", "fixture-b")
        self.assertNotEqual(first["id"], second["id"])
        self.assertNotIn("credentials", first)
        rows = accounts.ordered(config.load())
        self.assertEqual([accounts.fetch_config(config.load(), row)["credentials"]["deepseek_api_key"]
                          for row in rows], ["fixture-a", "fixture-b"])
        self.assertNotIn("fixture-a", config.CONFIG_PATH.read_text(encoding="utf-8"))
        wanted = [second["id"], first["id"]]
        server.set_order(server.OrderBody(order=wanted))
        self.assertEqual([row["id"] for row in accounts.ordered(config.load())], wanted)
        server.delete_account(first["id"])
        self.assertEqual(config.BOX.get(first["id"]), "")
        self.assertEqual([row["id"] for row in accounts.ordered(config.load())], wanted[:1])

    def test_names_prefer_custom_then_provider_identity(self):
        legacy = {"name": "本机账号", "legacy": True, "identity": "person@example.test"}
        self.assertEqual(accounts.display_name(legacy), "person@example.test")
        self.assertEqual(accounts.display_name(legacy | {"name": "Work"}), "Work")
        self.assertEqual(accounts.display_name({"name": ""}), "")

    def test_oauth_account_can_start_with_automatic_username(self):
        row = server.save_account(server.AccountBody(provider="codex", name=""))
        self.assertEqual(row["name"], "")

    def test_deepseek_name_can_be_set_without_returning_a_key(self):
        row = server.save_account(server.AccountBody(provider="deepseek", name="",
                                  credentials={"deepseek_api_key": "fixture-key"}))
        result = server.edit_account(row["id"], server.AccountBody(provider="deepseek", name="Work"))
        self.assertEqual(accounts.display_name(result), "Work")
        self.assertNotIn("credentials", result)

    def test_account_switch_moves_the_profile_only_after_success(self):
        from unittest.mock import Mock

        row = server.save_account(server.AccountBody(provider="gemini"))
        with patch.object(server, "_LOGINS", {}):
            failed = Mock(**{"wait.return_value": 1})
            server._LOGINS[row["id"]] = (failed, None)
            server._finish_login(row["id"], failed, "failed")
            self.assertNotIn("profile_id", config.load()["accounts"][0])
            success = Mock(**{"wait.return_value": 0})
            server._LOGINS[row["id"]] = (success, None)
            server._finish_login(row["id"], success, "new-profile")
            saved = config.load()["accounts"][0]
            self.assertEqual(accounts.profile_path(saved), config.DATA / "accounts" / "new-profile")
            self.assertEqual(server.login_status(row["id"])["exit_code"], 0)

    def test_cancelled_grok_attempt_cannot_replace_the_next_login(self):
        from unittest.mock import Mock

        aid = server.save_account(server.AccountBody(provider="grok"))["id"]
        cancelled = Mock(**{"wait.return_value": 0})
        next_attempt = Mock(**{"wait.side_effect": OSError("save failed")})
        with patch.object(server, "_LOGINS", {aid: (cancelled, None)}):
            server.cancel_login(aid)
            cancelled.terminate.assert_called_once_with()
            self.assertFalse(server.login_status(aid)["running"])
            server._LOGINS[aid] = (next_attempt, None)
            server._finish_login(aid, cancelled, "cancelled-profile")
            self.assertTrue(server.login_status(aid)["running"])
            self.assertNotIn("profile_id", config.load()["accounts"][0])
            server._finish_login(aid, next_attempt, "failed-profile")
            self.assertEqual(server.login_status(aid), {"running": False, "exit_code": 1})

    def test_volc_plan_cards_keep_independent_order_with_shared_credentials(self):
        from app import accounts

        cfg = {"accounts": [{"id": "volc", "provider": "volc"},
                            {"id": "gemini", "provider": "gemini"}],
               "order": ["volc:coding-plan", "gemini", "volc"]}
        data = {"volc": {"id": "volc", "ok": True, "plan": "Agent Plan Medium",
                         "windows": [{"label": "本周额度", "used": 85}],
                         "coding_plan": {"plan": "Coding Plan", "windows": [{"label": "本月额度", "used": 0}]}}}
        cards = accounts.ordered_cards(cfg, data)
        self.assertEqual([c["id"] for c in cards], ["volc:coding-plan", "gemini", "volc"])
        self.assertEqual([c["account_id"] for c in cards], ["volc", "gemini", "volc"])
        self.assertEqual(cards[0]["result"]["windows"][0]["used"], 0)
        self.assertEqual(cards[2]["result"]["windows"][0]["used"], 85)
