import ast
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from runpy import run_path

ROOT = Path(__file__).resolve().parents[3]
PLUGIN = ROOT / "plugins.v3/douyinheat"
with patch.dict(sys.modules, {
    "app.schemas.types": SimpleNamespace(MediaType=SimpleNamespace(TV="tv", MOVIE="movie")),
    "app.sdk.network": SimpleNamespace(RequestUtils=Mock()),
}):
    api = SimpleNamespace(**run_path(str(PLUGIN / "billboard.py")))


class RankTest(unittest.TestCase):
    def test_scores(self):
        self.assertEqual(api.format_score(53326964), "5332.7万")
        self.assertEqual(api.format_score("NaN"), "—")
        self.assertEqual(api.format_score(-1), "—")

    def test_charts(self):
        response = api.RequestUtils.return_value.get_res.return_value
        response.json.return_value = {"status_code": 0, "data": [
            {"score": 10000, "item_info": {"nickname": "测试片"}}, {}]}
        self.assertEqual(len(api.CHARTS), 4)
        for chart in api.CHARTS:
            for period in (0, 1, 2):
                board = api.fetch_billboard(chart, period)
                self.assertEqual(board["count"], 1)
                self.assertEqual(board["items"][0]["score_text"], "1.0万")
                params = api.RequestUtils.return_value.get_res.call_args.kwargs["params"]
                self.assertEqual(params["billboard_type"], period)
                self.assertEqual(params["chart_key"], chart)

    def test_bad_input(self):
        with self.assertRaises(api.BillboardError):
            api.fetch_billboard("unknown")
        with self.assertRaises(api.BillboardError):
            api.fetch_billboard(next(iter(api.CHARTS)), 3)

    def test_manifest(self):
        manifest = json.loads((ROOT / "package.v3.json").read_text())["DouyinHeat"]
        tree = ast.parse((PLUGIN / "__init__.py").read_text())
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "DouyinHeat")
        version = next(n.value.value for n in cls.body if isinstance(n, ast.Assign)
                       and n.targets[0].id == "plugin_version")
        self.assertEqual(manifest["version"], version)
        self.assertEqual(next(iter(manifest["history"])), "v" + version)
        entry = (PLUGIN / "dist/assets/remoteEntry.js").read_text()
        for page in ("./Config", "./Page", "./AppPage"):
            self.assertIn(page, entry)
