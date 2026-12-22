import re
from datetime import datetime
from threading import Lock
from apscheduler.triggers.cron import CronTrigger
from app.sdk.plugin import _PluginBase
from app.sdk.media import MetaInfo
from app.sdk.logging import logger
from app.schemas.types import MediaType
from app.chain.subscribe import SubscribeChain
from app.chain.download import DownloadChain
from .ranking import topics, collect, charts


class DouyinHeat(_PluginBase):
    plugin_name = "影视热度榜"
    plugin_desc = "按抖音电影、电视剧热度筛选并添加 MoviePilot 订阅"
    plugin_icon = "https://raw.githubusercontent.com/Ladavian/MoviePilot-Plugins/main/icons/douyinheat.svg"
    plugin_version = "1.1.0"
    plugin_author = "Ladavian"
    author_url = "https://github.com/Ladavian"
    plugin_config_prefix = "douyinheat_"
    plugin_order = 30
    auth_level = 1
    _lock = Lock()
    _cfg = {}

    def init_plugin(self, config=None):
        self._cfg = {k:v for k,v in (config or {}).items() if k not in ("key", "secret", "day_min")}
        if config and ("key" in config or "secret" in config or "day_min" in config):
            self._cfg["auto"] = False
            self.update_config(self._cfg)

    def get_state(self):
        return self._cfg.get("enabled") is True

    @staticmethod
    def get_render_mode():
        return "vue", "dist/assets"

    @staticmethod
    def get_command():
        return []

    def get_form(self):
        defaults = dict(enabled=False, daily=True, use_day=False, auto=False, movie=True, tv=True,
                        movie_min=1000000, tv_min=1000000, hour=1, limit=3)
        fields = []
        for key, label in (("enabled", "启用插件"), ("daily", "每小时采集"), ("use_day", "按日榜订阅"), ("auto", "自动订阅"),
                           ("movie", "电影榜"), ("tv", "剧集榜"), ("movie_min", "电影最低热度"),
                           ("tv_min", "剧集最低热度"), ("limit", "单次新增上限"), ("hour", "执行小时（0–23）")):
            props = dict(model=key, label=label)
            switch = isinstance(defaults[key], bool)
            if not switch:
                props["type"] = "number"
            fields.append(dict(component="VSwitch" if switch else "VTextField", props=props))
        return [dict(component="VForm", content=fields)], {**defaults, **self._cfg}

    def get_sidebar_nav(self):
        if not self.get_state():
            return []
        return [dict(nav_key="main", title="抖音影视榜单", icon="mdi-chart-bar",
                     section="discovery", permission="admin", order=35)]

    def get_page(self):
        return []

    def stop_service(self):
        self._cfg = {}

    def get_service(self):
        if not self.get_state() or not self._cfg.get("daily", True):
            return []
        try:
            hour = int(self._cfg.get("hour", 1))
            if not 0 <= hour <= 23:
                raise ValueError
        except (ValueError, TypeError):
            logger.warning("影视热度榜 · 执行小时应为 0 至 23")
            return []
        others = ",".join(str(i) for i in range(24) if i != hour)
        return [dict(id="DouyinHeat.daily", name="影视热榜订阅检查",
                     trigger=CronTrigger(hour=hour, minute=5), func=self.run, kwargs={}),
                dict(id="DouyinHeat.sample", name="采集抖音热搜",
                     trigger=CronTrigger(hour=others, minute=5), func=self.sample, kwargs={})]

    def sample(self):
        self.run(preview=True, sample_only=True)

    def get_api(self):
        return [dict(path="/board", endpoint=self.board, methods=["GET"], auth="bear", response_model=dict, summary="上次榜单"),
                dict(path="/preview", endpoint=self.preview, methods=["POST"], auth="bear", response_model=dict, summary="仅预览抖音榜单")]

    def board(self):
        result = self.get_data("public_board") or {"rows": [], "errors": []}
        return dict(result, enabled=self.get_state(), configured=True,
                    history=self.get_data("history") or [])

    def preview(self):
        if not self.get_state():
            return dict(self.board(), errors=["请先开启插件并保存设置"])
        result = self.run(preview=True)
        return dict(self.board(), errors=result["errors"])

    def run(self, preview=False, sample_only=False):
        cfg = self._cfg
        if not preview and not self.get_state():
            return
        if not self._lock.acquire(False):
            return dict(self.board(), errors=["正在刷新，稍后查看"])
        result = dict(rows=[], day=[], use_day=cfg.get("use_day") is True, errors=[], time=datetime.now().strftime("%Y-%m-%d %H:%M"),
                      preview=preview or cfg.get("auto") is not True)
        try:
            data = topics()
            stamp = data["active_time"]
            result["source_time"] = stamp
            cached = self.get_data("public_source") or {}
            if cached.get("stamp") == stamp:
                fresh, failures = cached["rows"], 0
            else:
                fresh, failures = collect(data)
                if not failures:
                    self.save_data("public_source", dict(stamp=stamp, rows=fresh))
            if failures:
                result["errors"].append(f"{failures} 条话题的影视信息读取失败")
            weekly, today, samples = charts(self.get_data("public_samples") or {}, fresh, stamp, cfg)
            if self._cfg is cfg:
                self.save_data("public_samples", samples)
            done = self.get_data("added") or []
            limit = min(40, max(1, int(cfg.get("limit", 3))))
            count = 0
            for kind in ("movie", "tv"):
                rows = [r for r in weekly if r["kind"] == kind]
                daily = [r for r in today if r["kind"] == kind]
                result["rows"].extend(rows)
                result["day"].extend(daily)
                active, inactive = (daily, rows) if result["use_day"] else (rows, daily)
                for row in inactive:
                    if row["status"] == "待识别":
                        row["status"] = "达标 · 仅展示"
                for row in active:
                    row["period"] = "日榜" if result["use_day"] else "周榜"
                    if sample_only and row["status"] == "待识别":
                        row["status"] = "达标 · 待检查"
                    if row["status"] != "待识别":
                        continue
                    try:
                        row["status"] = self.match(row, cfg, done, result["preview"], count >= limit)
                        if row["status"] == "已添加":
                            count += 1
                            self.save_data("added", done[-2000:])
                            history = self.get_data("history") or []
                            self.save_data("history", [dict(row, added=result["time"])] + history[:199])
                    except Exception as e:
                        row["status"] = "处理异常"
                        logger.warning(f"影视热度榜 {row['title']} · {type(e).__name__}")
            if not result["rows"] and not result["errors"]:
                result["errors"].append("当前公开热榜未匹配到所选类型的影视话题")
        except ValueError as e:
            result["errors"].append(str(e))
        except Exception:
            result["errors"].append("刷新失败，请检查网络与榜单设置")
        finally:
            try:
                if self._cfg is cfg:
                    self.save_data("public_board", result)
            finally:
                self._lock.release()
        logger.info(f"影视热度榜 · {len(result['rows'])} 条 · 新增 {sum(r['status']=='已添加' for r in result['rows'] + result['day'])} · {' '.join(result['errors'])}")
        return result

    def match(self, row, cfg, done, preview, capped):
        title, year = row["title"], row["year"]
        if not year:
            return "缺少年份"
        tv = row["kind"] == "tv"
        kind = MediaType.TV if tv else MediaType.MOVIE
        meta = MetaInfo(title=f"{title} ({year})")
        meta.type = kind
        media = self.chain.recognize_media(meta=meta)
        if not media or media.type != kind or str(media.year) != year:
            return "类型或年份不符"
        norm = lambda s: re.sub(r"\s+", "", s or "").casefold()
        if norm(media.title) != norm(title) or not media.media_id:
            return "片名待核对"
        season = (meta.begin_season or 1) if tv else None
        if tv and not meta.begin_season and len([s for s in (getattr(media, "seasons", {}) or {}) if int(s)>0]) > 1:
            return "季数待核对"
        identity = f"{row['kind']}:{media.media_source}:{media.media_id}:{season}"
        if identity in done:
            return "曾添加"
        if tv:
            meta.begin_season = season
        sub = SubscribeChain()
        if sub.exists(mediainfo=media, meta=meta):
            return "已订阅"
        exists, _ = DownloadChain().get_no_exists_info(meta=meta, mediainfo=media)
        if exists:
            return "已入库"
        if preview:
            return "符合订阅"
        if capped:
            return "达到本轮上限"
        if cfg is not self._cfg or not self.get_state() or cfg.get("auto") is not True:
            return "已停止"
        sid, _ = sub.add(title=media.title, year=media.year, mtype=kind,
                         media_source=media.media_source, media_id=media.media_id,
                         season=season, exist_ok=False, username=self.plugin_name)
        if not sid:
            return "未添加"
        done.append(identity)
        return "已添加"
