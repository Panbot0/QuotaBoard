import unittest
from unittest.mock import patch

from app.providers import aliyun, volc


class BailianTests(unittest.TestCase):
    def test_temporary_failure_preserves_authenticated_profile(self):
        def query(*args, **kwargs):
            if args[0] == "auth":
                return {"console": {"source": "config"}}
            raise RuntimeError("temporary service unavailable")
        with patch.object(aliyun, "_resolve_cmd", return_value=["bl"]), patch.object(
            aliyun, "cli_json", side_effect=query
        ):
            result = aliyun.fetch({})
        self.assertTrue(result.configured)
        self.assertFalse(result.ok)
        self.assertTrue(result.error)

    def test_preserves_all_official_windows_and_uses_each_plans_units(self):
        outputs = {
            "token-plan": {"hasQuotaData": True, "per5HourPercentage": 0.01,
                           "per1WeekPercentage": 0.32,
                           "per1MonthPercentage": 1, "per1WeekResetTime": 1800000000000},
            "coding-plan": {"perBillMonth": {"percentage": 0.25, "resetTime": 1800000000000}},
            "summary": {"freeTier": []},
        }
        with patch.object(aliyun, "_resolve_cmd", return_value=["bl"]), patch.object(
            aliyun, "cli_json", side_effect=lambda *args, **kw: outputs[args[1]]
        ):
            result = aliyun.fetch({})
        self.assertEqual([w["used"] for w in result.windows], [1, 32, 100, 25])
        self.assertEqual(result.windows[1]["reset_at"], 1800000000)
        self.assertEqual(result.plan, "Token Plan · Coding Plan")

    def test_successful_coding_plan_survives_token_plan_failure(self):
        def query(*args, **kwargs):
            if args[0] == "auth":
                return {"console": {"method": "aliyun"}}
            if args[1] == "token-plan":
                raise RuntimeError("request failed")
            if args[1] == "coding-plan": return {"perWeek": {"percentage": 0.5}}
            return {}
        with patch.object(aliyun, "_resolve_cmd", return_value=["bl"]), patch.object(
            aliyun, "cli_json", side_effect=query
        ):
            self.assertTrue(aliyun.fetch({}).ok)

    def test_model_key_does_not_count_as_a_console_login(self):
        def query(*args, **kwargs):
            if args[0] == "auth": return {"authenticated": True, "api_key": {"masked": "…"}}
            raise RuntimeError("Query failed")
        with patch.object(aliyun, "_resolve_cmd", return_value=["bl"]), patch.object(
            aliyun, "cli_json", side_effect=query
        ):
            self.assertFalse(aliyun.fetch({}).configured)


class VolcTests(unittest.TestCase):
    def test_iam_identity_prefers_email_and_falls_back_to_trn(self):
        identity = {"Trn": "trn:iam::123:user/alex", "AccountId": 123}
        with patch.object(volc, "_call", side_effect=[
            identity, {"User": {"UserName": "alex", "Email": "alex@example.test"}}
        ]) as call:
            self.assertEqual(volc.account_name("fixture-ak", "fixture-sk"), "alex@example.test")
            self.assertEqual(call.call_args.args[:2], ("GetUser", {"UserName": "alex"}))
        with patch.object(volc, "_call", side_effect=[identity, RuntimeError("denied")]):
            self.assertEqual(volc.account_name("fixture-ak", "fixture-sk"), "alex")


    def test_agent_plan_uses_fractional_afp_and_omits_daily_window(self):
        windows = volc._subscription_windows({
            "AFPFiveHour": {"Quota": "7000", "Used": "0", "ResetTime": -1},
            "AFPDaily": {"Quota": "19000", "Used": "0", "ResetTime": 1810000800000},
            "AFPWeekly": {"Quota": "15000", "Used": "8123.4567", "ResetTime": 1810000000000},
            "AFPMonthly": {"Quota": "26000", "Used": "26000", "ResetTime": 1810002000000},
        })
        self.assertEqual(len(windows), 3)
        self.assertIsNone(windows[0]["reset_at"])
        self.assertEqual(windows[1]["available_afp"], "6876.5433")
        self.assertEqual(windows[1]["reset_at"], 1810000000)
        self.assertEqual(windows[2]["used"], 100)

    def test_coding_plan_preserves_zero_and_seconds_without_fabricating_counts(self):
        windows = volc._coding_windows({"QuotaUsage": [
            {"Level": "monthly", "Percent": 0, "ResetTimestamp": 1810002001},
            {"Level": "session", "Percent": "5.1234", "ResetTimestamp": -1},
            {"Level": "weekly", "Percent": None, "ResetTimestamp": 1810000000},
        ]})
        self.assertEqual([w["used"] for w in windows], [5.12, 0.0])
        self.assertIsNone(windows[0]["reset_at"])
        self.assertEqual(windows[1]["reset_at"], 1810002001)
        self.assertNotIn("available_afp", windows[1])
