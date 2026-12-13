import json
import unittest
from unittest.mock import Mock

from app import i18n, server
from app.providers import aliyun
from app.scheduler import Scheduler


class EnglishTests(unittest.TestCase):
    def test_dashboard_shares_widget_translations(self):
        page = server.index().body.decode("utf-8")
        catalog, _ = json.JSONDecoder().raw_decode(page.split("const DYN_EN_EXACT = ", 1)[1])
        self.assertEqual(catalog, i18n.EXACT_EN)
        self.assertIn("Sign In Again / Switch Account", catalog[aliyun._LOGIN_HELP])
        self.assertIn("Token Plan", catalog[aliyun._LOGIN_HELP])

    def test_dynamic_provider_messages(self):
        messages = [
            aliyun._LOGIN_HELP,
            "请先安装或更新百炼 CLI（npm i -g bailian-cli）。" + aliyun._LOGIN_HELP,
            "暂未查到 Token Plan、免费额度",
            "未能读取 Coding Plan、免费额度。请稍后刷新，或到百炼控制台查看。",
            "Token Plan · 1 月", "Token Plan · 24 小时", "Coding Plan · 本月",
            "5h 80% · 本周 60%", "剩 20.5% · 2030-05-01 到期",
            "Antigravity CLI 查询失败（退出码 1）", "充值 10 · 赠送 2",
            "Agent Plan 额度暂未查到 · Coding Plan 额度暂未查到",
        ]
        for message in messages:
            with self.subTest(message=message):
                self.assertNotRegex(i18n.tr_text(message, "en"), "[一-龥]")
                self.assertEqual(i18n.tr_text(message, "zh"), message)
        self.assertEqual(i18n.tr_text("自定义名称", "en"), "自定义名称")

    def test_quota_notification_uses_provider_and_window_in_selected_language(self):
        scheduler = Scheduler()
        self.addCleanup(scheduler.stop)
        scheduler.notify = Mock()
        result = {"id": "sample", "name": "阿里百炼", "provider": "aliyun",
                  "windows": [{"label": "Token Plan · 1 月", "used": 95}]}
        scheduler._maybe_alert(result, "en")
        scheduler.notify.assert_called_once_with(
            "Alibaba Bailian · Token Plan · 1 month · 95% used", "Alibaba Bailian")
