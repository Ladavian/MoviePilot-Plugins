import importlib.util
import sys
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace as NS
from unittest.mock import Mock, patch

root = Path(__file__).resolve().parents[3] / 'plugins.v3/douyinheat'
spec = importlib.util.spec_from_file_location("douyinheat", root / "__init__.py")
mod = importlib.util.module_from_spec(spec)
stubs = {name: ModuleType(name) for name in (
    "apscheduler.triggers.cron", "app.sdk.plugin", "app.sdk.media", "app.sdk.logging",
    "app.schemas.types", "app.chain.subscribe", "app.chain.download")}
stubs["app.sdk.plugin"]._PluginBase = object
stubs["app.sdk.media"].MetaInfo = lambda title: NS(begin_season=None)
stubs["app.schemas.types"].MediaType = NS(TV="tv", MOVIE="movie")
stubs["app.sdk.logging"].logger = Mock()
stubs["apscheduler.triggers.cron"].CronTrigger = Mock()
stubs["app.chain.subscribe"].SubscribeChain = Mock()
stubs["app.chain.download"].DownloadChain = Mock()
with patch.dict(sys.modules, dict(stubs, douyinheat=mod)):
    spec.loader.exec_module(mod)


class Chart(unittest.TestCase):
    def setUp(self):
        self.p = mod.DouyinHeat()
        store = {}
        self.p.get_data = store.get
        self.p.save_data = store.__setitem__
        self.p.init_plugin(dict(enabled=True, auto=True, limit=1, tv=False))
        self.p.chain = NS(recognize_media=lambda meta: NS(
            title="测试", type=meta.type, year="2025", media_id="9", media_source="tmdb"))
        self.sub = Mock()
        self.sub.exists.return_value = False
        self.sub.add.return_value = (12, "")
        mod.SubscribeChain.return_value = self.sub
        mod.DownloadChain.return_value.get_no_exists_info.return_value = (False, {})
        mod.client_token = Mock(return_value="fake")
        mod.request = Mock(return_value={"list": [
            dict(name="测试", release_date="2025-01-01", hot=h)
            for h in ["999999", "1e6", "NaN"]]})

    def test_preview(self):
        self.assertEqual([r["status"] for r in self.p.preview()["rows"]], ["符合订阅", "未达标"])
        self.sub.add.assert_not_called()

    def test_duplicate(self):
        self.p.run()
        self.assertEqual(self.p.run()["rows"][0]["status"], "曾添加")
        self.sub.add.assert_called_once()

    def test_inventory(self):
        mod.DownloadChain.return_value.get_no_exists_info.return_value = (True, {})
        self.assertEqual(self.p.run()["rows"][0]["status"], "已入库")
        self.sub.exists.return_value = True
        self.assertEqual(self.p.run()["rows"][0]["status"], "已订阅")
        self.sub.add.assert_not_called()

    def test_limit(self):
        self.p._cfg.update(tv=True)
        self.assertEqual(self.p.run()["rows"][2]["status"], "达到本轮上限")
        self.sub.add.assert_called_once()

    def test_off(self):
        self.p._cfg.update(auto=False)
        self.p.run()
        self.p.stop_service()
        self.p.run()
        self.sub.add.assert_not_called()

    def test_bad_identity(self):
        mod.request.return_value["list"][1]["release_date"] = "2026"
        self.assertEqual(self.p.run()["rows"][0]["status"], "类型或年份不符")
        self.sub.add.assert_not_called()

    def test_sidebar_and_switches(self):
        self.assertEqual(self.p.get_render_mode(), ("vue", "dist/assets"))
        self.assertEqual(self.p.get_sidebar_nav()[0]["section"], "discovery")
        self.p.init_plugin({"enabled": True, "daily": False})
        self.assertFalse(self.p.get_service())
        self.assertTrue(self.p.get_sidebar_nav())
        self.p.stop_service()
        self.assertFalse(self.p.get_sidebar_nav())
        form, defaults = self.p.get_form()
        self.assertFalse(defaults["enabled"])
        self.assertEqual(form[0]["content"][0]["props"]["model"], "enabled")
        self.p.preview()
        mod.request.assert_not_called()

    def test_history_survives_preview(self):
        self.p.run()
        result = self.p.preview()
        self.assertEqual(len(result["history"]), 1)
        self.assertEqual(result["history"][0]["hot"], 1000000)
        self.assertNotIn("secret", result)

    def test_daily_subscription(self):
        self.p._cfg.update(use_day=True, day_min=100)
        data = mod.request.return_value
        data["list"] = [dict(id="123", name="测试", release_date="2025-01-01", hot=100)]
        data["active_time"] = "2025-01-06 14:00:00"
        self.assertEqual(self.p.run()["day"], [])
        self.sub.add.assert_not_called()
        data["active_time"] = "2025-01-07 14:00:00"
        data["list"][0]["hot"] = 200
        self.assertEqual(self.p.run()["day"][0]["status"], "已添加")
        self.assertEqual(self.p.preview()["day"][0]["hot"], 100)
        self.sub.add.assert_called_once()

    def test_no_week_reset_or_missing_days(self):
        daily_chart = mod.daily_chart
        for day in ("2025-01-06", "2025-01-07"):
            chart, _ = daily_chart([dict(time=day, source_id="1", hot=300)],
                                   {"2025-01-05": {"1": 100}}, 100)
            self.assertFalse(chart)
