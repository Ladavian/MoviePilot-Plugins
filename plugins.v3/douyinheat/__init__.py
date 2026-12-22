"""抖音影视热度榜展示与自动订阅插件。"""

from __future__ import annotations

import datetime
import re
import time
from threading import Lock
from typing import Any, Dict, List, Optional, Tuple

from apscheduler.triggers.cron import CronTrigger
from fastapi import HTTPException, Query

from app import schemas
from app.chain.download import DownloadChain
from app.chain.subscribe import SubscribeChain
from app.chain.tmdb import TmdbChain
from app.schemas.types import MediaSource, MediaType
from app.sdk import scheduler as scheduler_sdk
from app.sdk.config import settings
from app.sdk.logging import logger
from app.sdk.media import MediaInfo, MetaBase, MetaInfo, normalize_media_source
from app.sdk.plugin import _PluginBase

from .billboard import (
    BILLBOARD_TYPE_NAMES,
    CHARTS,
    BillboardError,
    fetch_billboard,
    fetch_versions,
    safe_int,
    validate_chart_key,
)
from .models import (
    BillboardPayload,
    HistoryPayload,
    LastRunSummaryModel,
    ManualSubscribePayload,
    ManualSubscribeRequest,
    RunPayload,
    SubscriptionHistoryItemModel,
    VersionListPayload,
)

DEFAULT_CRON = "0 9 * * *"
DEFAULT_COUNT = 5
DEFAULT_BILLBOARD_TYPE = 2
DEFAULT_CACHE_TTL_MINUTES = 60
DAILY_CACHE_TTL_MINUTES = 24 * 60
WEEKLY_CACHE_TTL_MINUTES = 7 * 24 * 60
DEFAULT_NOTIFY = True
DEFAULT_SUBSCRIBE_CHARTS = [
    "entertainment_teleplay_v2",
    "entertainment_movie_v3_cinema",
    "entertainment_movie_v3_network",
]
DEFAULT_CHART_SUBSCRIPTIONS: Dict[str, Dict[str, int]] = {
    "entertainment_teleplay_v2": {"billboard_type": 1, "count": 5},
    "entertainment_movie_v3_cinema": {"billboard_type": 0, "count": 3},
    "entertainment_movie_v3_network": {"billboard_type": 0, "count": 3},
    "entertainment_show_v2": {"billboard_type": 0, "count": 2},
}
DEFAULT_CONFIG: Dict[str, Any] = {
    "enabled": False,
    "cron": DEFAULT_CRON,
    "chart_subscriptions": {
        chart_key: dict(settings) for chart_key, settings in DEFAULT_CHART_SUBSCRIPTIONS.items()
    },
    "movie_type": 0,
    "cache_ttl_minutes": DEFAULT_CACHE_TTL_MINUTES,
    "notify": DEFAULT_NOTIFY,
    "clear_history": False,
    "onlyonce": False,
}
ONCE_JOB_ID = "subscribe_once"


class DouyinHeat(_PluginBase):
    """抖音影视热度榜展示与自动订阅插件。"""

    plugin_name = "抖音影视榜单"
    plugin_desc = "展示抖音电视剧、电影、综艺热度榜，并可按配置自动订阅电视剧、电影和综艺。"
    plugin_icon = (
        "https://raw.githubusercontent.com/Ladavian/MoviePilot-Plugins/main/icons/douyinheat.svg"
    )
    plugin_version = "1.2.0"
    plugin_author = "local"
    author_url = ""
    plugin_config_prefix = "douyinheat_"
    plugin_order = 20
    auth_level = 1

    def __init__(self) -> None:
        """初始化插件默认配置和任务锁。"""
        super().__init__()
        self._enabled = False
        self._cron = DEFAULT_CRON
        self._chart_subscriptions: Dict[str, Dict[str, int]] = {
            chart_key: dict(settings)
            for chart_key, settings in DEFAULT_CHART_SUBSCRIPTIONS.items()
        }
        self._movie_type = 0
        self._cache_ttl_minutes = DEFAULT_CACHE_TTL_MINUTES
        self._notify = DEFAULT_NOTIFY
        self._clear_history = False
        self._onlyonce = False
        self._job_lock = Lock()
        self._cache_lock = Lock()
        self._history_lock = Lock()
        self._cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}

    def init_plugin(self, config: Optional[Dict[str, Any]] = None) -> None:
        """读取插件配置并建立本次运行状态，支持重复调用。"""
        self.stop_service()
        raw_config = config if isinstance(config, dict) and config else dict(DEFAULT_CONFIG)
        # Existing DouyinHeat thresholds cannot be converted to a rank limit.
        if "chart_subscriptions" not in raw_config and any(
            key in raw_config for key in ("movie_min", "tv_min", "use_day", "auto", "day_min")
        ):
            raw_config = {**DEFAULT_CONFIG, "enabled": False, "chart_subscriptions": {},
                          "onlyonce": False, "clear_history": False}
            self.update_config(raw_config)
        self._enabled = bool(raw_config.get("enabled", False))
        cron = str(raw_config.get("cron") or DEFAULT_CRON).strip() or DEFAULT_CRON
        if not self._valid_cron(cron):
            logger.warning(f"抖音榜单订阅周期无效：{cron}，改用默认周期 {DEFAULT_CRON}")
            cron = DEFAULT_CRON
        self._cron = cron
        self._chart_subscriptions = self._normalize_chart_subscriptions(raw_config)
        self._movie_type = max(0, min(safe_int(raw_config.get("movie_type"), 0), 2))
        self._cache_ttl_minutes = max(
            0,
            min(
                safe_int(raw_config.get("cache_ttl_minutes"), DEFAULT_CACHE_TTL_MINUTES),
                1440,
            ),
        )
        self._notify = bool(raw_config.get("notify", DEFAULT_NOTIFY))
        self._clear_history = bool(raw_config.get("clear_history", False))
        self._onlyonce = bool(raw_config.get("onlyonce", False))
        with self._cache_lock:
            self._cache.clear()

        if self._clear_history:
            self.del_data("rank_history")
            self.del_data("last_run")
            self._clear_history = False
            logger.info("抖音榜单订阅历史已清理")
            self._save_config()

        if self._onlyonce:
            self._onlyonce = False
            queued = self._schedule_once_job(delay_seconds=3)
            if not queued:
                logger.warning("抖音榜单立即运行任务提交失败：宿主调度器未运行")
            self._save_config()

    def get_state(self) -> bool:
        """返回插件当前是否启用。"""
        return bool(self._enabled)

    @staticmethod
    def get_command() -> List[Dict[str, Any]]:
        """本插件不注册远程命令。"""
        return []

    @staticmethod
    def get_render_mode() -> Tuple[str, str]:
        """声明使用 Vue 联邦组件渲染插件界面。"""
        return "vue", "dist/assets"

    def get_sidebar_nav(self) -> List[Dict[str, Any]]:
        """声明主界面左侧导航栏中的抖音影视榜单入口。"""
        if not self.get_state():
            return []
        return [
            {
                "nav_key": "main",
                "title": "抖音影视榜单",
                "icon": "mdi-chart-bar",
                "section": "discovery",
                "permission": "discovery",
                "order": 30,
            }
        ]

    def get_service(self) -> List[Dict[str, Any]]:
        """按配置的 cron 周期注册自动订阅服务。"""
        if not self._enabled:
            return []
        try:
            trigger = CronTrigger.from_crontab(self._cron, timezone=settings.TZ)
        except (TypeError, ValueError) as err:
            logger.warning(f"抖音榜单订阅周期无效：{self._cron}，{err}，改用默认每天 09:00")
            self._cron = DEFAULT_CRON
            trigger = CronTrigger.from_crontab(self._cron, timezone=settings.TZ)
        return [
            {
                "id": f"{self.__class__.__name__}.Subscribe",
                "name": "抖音榜单自动订阅",
                "trigger": trigger,
                "func": self._run_subscription_job,
                "kwargs": {},
            }
        ]

    def stop_service(self) -> None:
        """移除尚未执行的一次性订阅任务。"""
        try:
            scheduler_sdk.remove_plugin_once_job(self.__class__.__name__, ONCE_JOB_ID)
        except Exception as err:
            logger.warning(f"抖音榜单移除一次性任务失败：{err}")

    def get_form(self) -> Tuple[List[dict], Dict[str, Any]]:
        """Vue 联邦配置组件只接收当前配置模型。"""
        return [], self._current_config()

    def get_page(self) -> List[dict]:
        """Vue 联邦详情页由远程组件自行加载数据。"""
        return []

    def get_api(self) -> List[Dict[str, Any]]:
        """注册榜单、往期版本、订阅历史和立即执行接口。"""
        return [
            {
                "path": "/billboard",
                "endpoint": self.api_billboard,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "获取抖音榜单内容",
                "response_model": schemas.Response[BillboardPayload],
            },
            {
                "path": "/versions",
                "endpoint": self.api_versions,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "获取抖音榜单往期版本",
                "response_model": schemas.Response[VersionListPayload],
            },
            {
                "path": "/history",
                "endpoint": self.api_history,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "获取抖音榜单订阅历史",
                "response_model": schemas.Response[HistoryPayload],
            },
            {
                "path": "/run",
                "endpoint": self.api_run,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "立即执行一次自动订阅",
                "response_model": schemas.Response[RunPayload],
            },
            {
                "path": "/subscribe",
                "endpoint": self.api_subscribe,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "手动订阅榜单中的单个条目",
                "response_model": schemas.Response[ManualSubscribePayload],
            },
        ]

    def _get_billboard_payload(
        self,
        chart_key: str,
        billboard_type: int = 2,
        version: int = 0,
        count: int = 30,
        movie_type: int = 0,
        force: bool = False,
    ) -> Dict[str, Any]:
        """按缓存策略读取指定榜单的原始展示数据。"""
        validate_chart_key(chart_key)
        cache_key = (
            f"billboard:{chart_key}:{billboard_type}:{version}:{count}:{movie_type}"
        )
        ttl_minutes = self._cache_ttl_for_type(billboard_type)
        payload = None if force else self._cache_get(cache_key)
        if payload is None:
            payload = fetch_billboard(
                chart_key=chart_key,
                billboard_type=billboard_type,
                version=version,
                count=count,
                movie_type=movie_type,
            )
            self._cache_set(cache_key, payload, ttl_minutes)
        return payload

    def api_billboard(
        self,
        chart_key: str = Query(..., description="榜单标识"),
        billboard_type: int = Query(2, ge=0, le=2, description="2 实时榜、1 日榜、0 周榜"),
        version: int = Query(0, ge=0, description="版本号，0 表示当前在线版本"),
        count: int = Query(30, ge=1, le=30, description="返回条数"),
        movie_type: int = Query(0, ge=0, le=2, description="院线电影筛选：0 全部、1 热映、2 待映"),
        force: bool = Query(False, description="忽略缓存强制刷新"),
    ) -> schemas.Response[BillboardPayload]:
        """读取指定抖音榜单的当前或往期内容。"""
        try:
            validate_chart_key(chart_key)
        except BillboardError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        try:
            payload = self._get_billboard_payload(
                chart_key=chart_key,
                billboard_type=billboard_type,
                version=version,
                count=count,
                movie_type=movie_type,
                force=force,
            )
            return schemas.Response(success=True, data=BillboardPayload.model_validate(payload))
        except BillboardError as err:
            raise HTTPException(status_code=502, detail=str(err)) from err

    def api_versions(
        self,
        chart_key: str = Query(..., description="榜单标识"),
        billboard_type: int = Query(2, ge=0, le=2, description="2 实时榜、1 日榜、0 周榜"),
        force: bool = Query(False, description="忽略缓存强制刷新"),
    ) -> schemas.Response[VersionListPayload]:
        """读取指定榜单的往期版本列表。"""
        try:
            validate_chart_key(chart_key)
        except BillboardError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        cache_key = f"versions:{chart_key}:{billboard_type}"
        ttl_minutes = self._cache_ttl_for_type(billboard_type)
        try:
            payload = None if force else self._cache_get(cache_key)
            if payload is None:
                payload = fetch_versions(chart_key=chart_key, billboard_type=billboard_type)
                self._cache_set(cache_key, payload, ttl_minutes)
            return schemas.Response(success=True, data=VersionListPayload.model_validate(payload))
        except BillboardError as err:
            raise HTTPException(status_code=502, detail=str(err)) from err

    def api_history(self) -> schemas.Response[HistoryPayload]:
        """读取已保存的订阅历史和最近一次自动订阅摘要。"""
        items: List[SubscriptionHistoryItemModel] = []
        raw_history = self.get_data("rank_history")
        if isinstance(raw_history, list):
            for raw in raw_history:
                if not isinstance(raw, dict):
                    continue
                try:
                    items.append(SubscriptionHistoryItemModel.model_validate(raw))
                except Exception:
                    continue
        items.sort(key=lambda item: item.time, reverse=True)
        last_run: Optional[LastRunSummaryModel] = None
        raw_last_run = self.get_data("last_run")
        if isinstance(raw_last_run, dict):
            try:
                last_run = LastRunSummaryModel.model_validate(raw_last_run)
            except Exception:
                last_run = None
        return schemas.Response(success=True, data=HistoryPayload(items=items, last_run=last_run))

    def api_run(self) -> schemas.Response[RunPayload]:
        """立即向宿主调度器提交一次自动订阅任务。"""
        if not self._enabled:
            return schemas.Response(
                success=False,
                message="请先启用插件",
                data=RunPayload(queued=False, message="请先启用插件"),
            )
        queued = self._schedule_once_job(delay_seconds=1)
        if not queued:
            return schemas.Response(
                success=False,
                message="宿主调度器未运行，无法提交任务",
                data=RunPayload(queued=False, message="宿主调度器未运行，无法提交任务"),
            )
        return schemas.Response(
            success=True,
            message="已提交后台执行",
            data=RunPayload(queued=True, message="已提交后台执行"),
        )

    def api_subscribe(
        self, payload: ManualSubscribeRequest
    ) -> schemas.Response[ManualSubscribePayload]:
        """手动订阅当前榜单中的单个条目。"""
        if not self._enabled:
            message = "请先启用插件"
            return schemas.Response(
                success=True,
                message=message,
                data=ManualSubscribePayload(status="disabled", message=message),
            )
        chart_key = str(payload.chart_key or "").strip()
        try:
            chart = validate_chart_key(chart_key)
        except BillboardError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        billboard_type = self._normalize_billboard_type(payload.billboard_type)
        version = max(0, safe_int(payload.version, 0))
        movie_type = (
            max(0, min(safe_int(payload.movie_type, 0), 2))
            if chart_key == "entertainment_movie_v3_cinema"
            else 0
        )
        try:
            board = self._get_billboard_payload(
                chart_key=chart_key,
                billboard_type=billboard_type,
                version=version,
                count=30,
                movie_type=movie_type,
            )
        except BillboardError as err:
            raise HTTPException(status_code=502, detail=str(err)) from err
        items = board.get("items") or []
        item_id = str(payload.item_id or "").strip()
        item: Optional[Dict[str, Any]] = None
        if item_id:
            item = next(
                (entry for entry in items if str(entry.get("item_id") or "") == item_id),
                None,
            )
        rank = safe_int(payload.rank, 0)
        if item is None and rank:
            item = next(
                (entry for entry in items if safe_int(entry.get("rank")) == rank),
                None,
            )
        if item is None:
            message = "榜单中未找到该条目，请刷新榜单后重试"
            return schemas.Response(
                success=True,
                message=message,
                data=ManualSubscribePayload(
                    status="not_found", message=message, item_id=item_id
                ),
            )
        subscribe_chain = SubscribeChain()
        download_chain = DownloadChain()
        status, message, record, mediainfo = self._process_item_subscription(
            chart_key=chart_key,
            item=item,
            subscribe_chain=subscribe_chain,
            download_chain=download_chain,
        )
        title = (
            str(record.get("title") or "")
            if record
            else (mediainfo.title if mediainfo else str(item.get("title") or ""))
        )
        year = (
            str(record.get("year") or "")
            if record
            else (str(mediainfo.year or "") if mediainfo else self._extract_year(item.get("release_date")) or "")
        )
        season = record.get("season") if record else None
        unique = str(record.get("unique") or "") if record else ""
        result = ManualSubscribePayload(
            status=status,
            subscribed=status == "added",
            message=message,
            item_id=str(item.get("item_id") or ""),
            title=title,
            year=year,
            season=season,
            unique=unique,
        )
        if status == "added":
            if record:
                self._merge_history([record])
            logger.info(
                f"抖音榜单手动订阅成功：{title}（{chart['name']} 第{safe_int(item.get('rank'))}名）"
            )
            return schemas.Response(success=True, message=message, data=result)
        if status in ("subscribed", "in_library"):
            logger.info(f"抖音榜单手动订阅跳过：{message}")
            return schemas.Response(success=True, message=message, data=result)
        logger.warning(f"抖音榜单手动订阅失败：{message}")
        return schemas.Response(success=True, message=message, data=result)

    def _current_config(self) -> Dict[str, Any]:
        """返回插件当前可持久化配置快照。"""
        return {
            "enabled": bool(self._enabled),
            "cron": self._cron or DEFAULT_CRON,
            "chart_subscriptions": {
                chart_key: {
                    "billboard_type": int(settings["billboard_type"]),
                    "count": int(settings["count"]),
                }
                for chart_key, settings in self._chart_subscriptions.items()
                if settings.get("count", 0) > 0
            },
            "movie_type": int(self._movie_type),
            "cache_ttl_minutes": int(self._cache_ttl_minutes),
            "notify": bool(self._notify),
            "clear_history": bool(self._clear_history),
            "onlyonce": bool(self._onlyonce),
        }

    def _read_history(self) -> List[Dict[str, Any]]:
        """读取原始订阅历史记录列表。"""
        raw_history = self.get_data("rank_history")
        if isinstance(raw_history, list):
            return [item for item in raw_history if isinstance(item, dict)]
        return []

    def _merge_history(self, records: List[Dict[str, Any]]) -> None:
        """按媒体身份合并写入订阅历史，避免并发覆盖已有记录。"""
        if not records:
            return
        with self._history_lock:
            existing = self._read_history()
            by_unique: Dict[str, Dict[str, Any]] = {}
            without_unique: List[Dict[str, Any]] = []
            for item in existing:
                unique = str(item.get("unique") or "")
                if unique:
                    by_unique[unique] = item
                else:
                    without_unique.append(item)
            for record in records:
                unique = str(record.get("unique") or "")
                if unique:
                    by_unique[unique] = record
                else:
                    without_unique.append(record)
            self.save_data("rank_history", without_unique + list(by_unique.values()))

    def _process_item_subscription(
        self,
        chart_key: str,
        item: Dict[str, Any],
        subscribe_chain: SubscribeChain,
        download_chain: DownloadChain,
        history_seen: Optional[set] = None,
    ) -> Tuple[str, str, Optional[Dict[str, Any]], Optional[MediaInfo]]:
        """识别并订阅榜单中的单个条目，返回状态、说明、历史记录和媒体信息。"""
        chart = CHARTS.get(chart_key)
        if not chart:
            return "failed", f"不支持的榜单：{chart_key}", None, None
        title = str(item.get("title") or "").strip()
        if not title:
            return "failed", "条目缺少片名", None, None
        chart_name = str(chart["name"])
        try:
            year = self._extract_year(item.get("release_date"))
            mtype: MediaType = chart["media_type"]
            mediainfo, meta = self._recognize_item(title=title, mtype=mtype, year=year)
        except Exception as err:
            return "failed", f"识别失败：{err}", None, None
        if not mediainfo or not meta:
            return "unmatched", f"未识别到媒体信息：{title}", None, mediainfo
        identity = self._identity_key(mediainfo)
        if history_seen is not None and identity in history_seen:
            return "seen", f"已处理过：{mediainfo.title_year}", None, mediainfo
        try:
            exist_flag, _ = download_chain.get_no_exists_info(meta=meta, mediainfo=mediainfo)
        except Exception as err:
            return "failed", f"媒体库检查失败：{err}", None, mediainfo
        if exist_flag:
            return "in_library", f"{mediainfo.title_year} 媒体库中已存在", None, mediainfo
        try:
            if subscribe_chain.exists(mediainfo=mediainfo, meta=meta):
                return "subscribed", f"{mediainfo.title_year} 订阅已存在", None, mediainfo
        except Exception as err:
            return "failed", f"订阅检查失败：{err}", None, mediainfo
        season = (
            self._resolve_tv_season(title=title, meta=meta, mediainfo=mediainfo)
            if mediainfo.type == MediaType.TV
            else None
        )
        try:
            sub_id, sub_msg = subscribe_chain.add(
                title=mediainfo.title,
                year=str(mediainfo.year or ""),
                mtype=mediainfo.type,
                media_source=mediainfo.media_source,
                media_id=mediainfo.media_id,
                season=season,
                exist_ok=True,
                username="抖音榜单",
            )
        except Exception as err:
            return "failed", f"添加订阅失败：{err}", None, mediainfo
        if sub_id is None:
            return "failed", f"添加订阅失败：{sub_msg}", None, mediainfo
        source = normalize_media_source(mediainfo.media_source)
        source_value = source.value if isinstance(source, MediaSource) else str(
            mediainfo.media_source or ""
        )
        record = {
            "title": mediainfo.title,
            "item_id": str(item.get("item_id") or ""),
            "chart_key": chart_key,
            "chart_name": chart_name,
            "rank": safe_int(item.get("rank")),
            "score_text": str(item.get("score_text") or ""),
            "type": mediainfo.type.value,
            "year": str(mediainfo.year or ""),
            "season": season,
            "poster": mediainfo.get_poster_image() or "",
            "overview": mediainfo.overview or "",
            "media_source": source_value,
            "media_id": str(mediainfo.media_id),
            "time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "unique": identity,
        }
        return "added", f"已添加订阅：{mediainfo.title_year}", record, mediainfo

    def _cache_ttl_for_type(self, billboard_type: int) -> int:
        """按榜单周期返回缓存分钟数，实时榜使用配置项，日榜和周榜使用固定周期。"""
        if self._cache_ttl_minutes <= 0:
            return 0
        if billboard_type == 1:
            return DAILY_CACHE_TTL_MINUTES
        if billboard_type == 0:
            return WEEKLY_CACHE_TTL_MINUTES
        return self._cache_ttl_minutes

    def _cache_get(self, key: str) -> Optional[Dict[str, Any]]:
        """读取未过期的榜单内存缓存。"""
        now = time.monotonic()
        with self._cache_lock:
            entry = self._cache.get(key)
            if not entry:
                return None
            expires_at, payload = entry
            if expires_at <= now:
                self._cache.pop(key, None)
                return None
            return payload

    def _cache_set(self, key: str, payload: Dict[str, Any], ttl_minutes: int) -> None:
        """按指定分钟数写入榜单内存缓存并清理过期项。"""
        if ttl_minutes <= 0:
            return
        expires_at = time.monotonic() + ttl_minutes * 60
        with self._cache_lock:
            if len(self._cache) >= 128:
                now = time.monotonic()
                self._cache = {
                    cache_key: entry
                    for cache_key, entry in self._cache.items()
                    if entry[0] > now
                }
                if len(self._cache) >= 128:
                    self._cache.clear()
            self._cache[key] = (expires_at, payload)

    def _save_config(self) -> None:
        """保存当前配置快照。"""
        self.update_config(self._current_config())

    @staticmethod
    def _valid_cron(cron: str) -> bool:
        """校验五位 cron 表达式是否可被调度器解析。"""
        try:
            CronTrigger.from_crontab(cron, timezone=settings.TZ)
            return True
        except (TypeError, ValueError):
            return False

    @staticmethod
    def _normalize_charts(value: Any) -> List[str]:
        """过滤并去重订阅榜单配置，仅保留受支持的榜单标识。"""
        if not isinstance(value, list):
            return []
        charts: List[str] = []
        for item in value:
            key = str(item or "").strip()
            if key in CHARTS and key not in charts:
                charts.append(key)
        return charts

    @staticmethod
    def _normalize_billboard_type(value: Any) -> int:
        """规范化榜单周期，非法值回退为实时榜。"""
        billboard_type = safe_int(value, DEFAULT_BILLBOARD_TYPE)
        return billboard_type if billboard_type in BILLBOARD_TYPE_NAMES else DEFAULT_BILLBOARD_TYPE

    @classmethod
    def _normalize_chart_subscriptions(cls, raw_config: Dict[str, Any]) -> Dict[str, Dict[str, int]]:
        """规范化各榜单订阅周期与条数；兼容旧版全局周期/条数配置。"""
        raw_subscriptions = raw_config.get("chart_subscriptions")
        if isinstance(raw_subscriptions, dict):
            subscriptions: Dict[str, Dict[str, int]] = {}
            for chart_key in CHARTS:
                raw_item = raw_subscriptions.get(chart_key)
                if not isinstance(raw_item, dict):
                    continue
                count = max(0, min(safe_int(raw_item.get("count"), 0), 30))
                if count <= 0:
                    continue
                billboard_type = cls._normalize_billboard_type(
                    raw_item.get("billboard_type", DEFAULT_BILLBOARD_TYPE)
                )
                subscriptions[chart_key] = {
                    "billboard_type": billboard_type,
                    "count": count,
                }
            return subscriptions
        global_period = cls._normalize_billboard_type(
            raw_config.get("billboard_type", DEFAULT_BILLBOARD_TYPE)
        )
        raw_limits = raw_config.get("chart_limits")
        if isinstance(raw_limits, dict):
            subscriptions = {}
            for chart_key in CHARTS:
                count = max(0, min(safe_int(raw_limits.get(chart_key), 0), 30))
                if count > 0:
                    subscriptions[chart_key] = {
                        "billboard_type": global_period,
                        "count": count,
                    }
            return subscriptions
        legacy_charts = cls._normalize_charts(
            raw_config.get("subscribe_charts", DEFAULT_SUBSCRIBE_CHARTS)
        )
        legacy_count = max(1, min(safe_int(raw_config.get("count"), DEFAULT_COUNT), 30))
        return {
            chart_key: {"billboard_type": global_period, "count": legacy_count}
            for chart_key in legacy_charts
        }

    def _schedule_once_job(self, delay_seconds: float) -> bool:
        """向宿主调度器提交一次自动订阅任务。"""
        try:
            return bool(
                scheduler_sdk.add_plugin_once_job(
                    self.__class__.__name__,
                    ONCE_JOB_ID,
                    self._run_subscription_job,
                    "抖音榜单立即订阅",
                    delay_seconds=delay_seconds,
                )
            )
        except Exception as err:
            logger.error(f"抖音榜单登记一次性任务失败：{err}")
            return False

    def _run_subscription_job(self) -> None:
        """执行一次自动订阅任务，抓取已选榜单并按配置添加订阅。"""
        if not self._job_lock.acquire(blocking=False):
            logger.warning("抖音榜单自动订阅任务正在执行，跳过本次触发")
            return
        started_at = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        summary: Dict[str, Any] = {
            "started_at": started_at,
            "finished_at": "",
            "charts": [],
            "added": 0,
            "skipped_existing": 0,
            "skipped_library": 0,
            "unmatched": 0,
            "failed": 0,
            "message": "",
        }
        history: List[Dict[str, Any]] = []
        added_records: List[Dict[str, Any]] = []
        new_items: List[Dict[str, Any]] = []
        try:
            if not self._enabled:
                summary["message"] = "插件未启用，跳过自动订阅"
                logger.info(summary["message"])
                return
            if not self._chart_subscriptions:
                summary["message"] = "未选择需要订阅的榜单"
                logger.info(summary["message"])
                return
            with self._history_lock:
                history = self._read_history()
            seen = {str(item.get("unique") or "") for item in history if item.get("unique")}
            download_chain = DownloadChain()
            subscribe_chain = SubscribeChain()
            logger.info(f"开始执行抖音榜单自动订阅，共 {len(self._chart_subscriptions)} 张榜单")
            for chart_key, chart_settings in self._chart_subscriptions.items():
                chart = CHARTS.get(chart_key)
                if not chart:
                    continue
                chart_name = str(chart["name"])
                chart_limit = max(1, min(safe_int(chart_settings.get("count"), DEFAULT_COUNT), 30))
                billboard_type = self._normalize_billboard_type(
                    chart_settings.get("billboard_type", DEFAULT_BILLBOARD_TYPE)
                )
                period_name = BILLBOARD_TYPE_NAMES.get(billboard_type, "实时榜")
                summary["charts"].append(f"{chart_name}（{period_name}前{chart_limit}名）")
                try:
                    payload = fetch_billboard(
                        chart_key=chart_key,
                        billboard_type=billboard_type,
                        version=0,
                        count=chart_limit,
                        movie_type=self._movie_type
                        if chart_key == "entertainment_movie_v3_cinema"
                        else 0,
                    )
                except Exception as err:
                    summary["failed"] += 1
                    logger.error(f"抖音榜单 {chart_name} 获取失败：{err}")
                    continue
                items = payload.get("items") or []
                logger.info(
                    f"抖音榜单 {chart_name} 获取到 {len(items)} 条记录，"
                    f"周期：{period_name}，计划订阅前 {chart_limit} 名"
                )
                for item in items[:chart_limit]:
                    title = str(item.get("title") or "").strip()
                    if not title:
                        continue
                    try:
                        status, message, record, mediainfo = self._process_item_subscription(
                            chart_key=chart_key,
                            item=item,
                            subscribe_chain=subscribe_chain,
                            download_chain=download_chain,
                            history_seen=seen,
                        )
                        if status == "added" and record:
                            added_records.append(record)
                            seen.add(str(record.get("unique") or ""))
                            summary["added"] += 1
                            season = record.get("season")
                            new_items.append(
                                {
                                    "title": (
                                        mediainfo.title_year
                                        if mediainfo and mediainfo.title_year
                                        else record.get("title")
                                    ),
                                    "chart_name": chart_name,
                                    "rank": safe_int(item.get("rank")),
                                    "season": season,
                                }
                            )
                            logger.info(
                                f"抖音榜单已添加订阅：{record.get('title')}"
                                f"（{chart_name} 第{safe_int(item.get('rank'))}名）"
                            )
                        elif status in ("seen", "subscribed"):
                            summary["skipped_existing"] += 1
                        elif status == "in_library":
                            summary["skipped_library"] += 1
                            logger.info(message)
                        elif status == "unmatched":
                            summary["unmatched"] += 1
                            logger.warning(f"抖音榜单条目未识别到媒体信息：{title}")
                        else:
                            summary["failed"] += 1
                            logger.warning(f"抖音榜单条目 {title} {message}")
                    except Exception as err:
                        summary["failed"] += 1
                        logger.error(f"抖音榜单条目 {title} 处理失败：{err}")
            self._merge_history(added_records)
        finally:
            summary["finished_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            if not summary.get("message"):
                summary["message"] = (
                    f"新增 {summary['added']}，已存在 {summary['skipped_existing']}，"
                    f"媒体库已有 {summary['skipped_library']}，未识别 {summary['unmatched']}，"
                    f"失败 {summary['failed']}"
                )
            try:
                self.save_data("last_run", summary)
            except Exception as err:
                logger.warning(f"抖音榜单保存最近执行摘要失败：{err}")
            logger.info(f"抖音榜单自动订阅执行完成：{summary['message']}")
            self._send_added_notification(summary=summary, new_items=new_items)
            self._job_lock.release()

    def _send_added_notification(
        self,
        summary: Dict[str, Any],
        new_items: List[Dict[str, Any]],
    ) -> None:
        """在本次执行新增订阅时发送汇总通知。"""
        if not self._notify or safe_int(summary.get("added")) <= 0 or not new_items:
            return
        lines: List[str] = [
            "抖音影视榜单自动订阅完成",
            f"本次新增 {len(new_items)} 个订阅：",
        ]
        for item in new_items:
            rank = safe_int(item.get("rank"))
            suffix = f"（{item.get('chart_name') or ''} 第{rank}名"
            season = item.get("season")
            if season is not None:
                try:
                    suffix += f" · S{int(season):02d}"
                except (TypeError, ValueError):
                    pass
            suffix += "）"
            lines.append(f"- {item.get('title') or ''}{suffix}")
        lines.append("")
        lines.append(f"统计：{summary.get('message') or ''}")
        try:
            self.post_message(
                title="抖音影视榜单新增订阅",
                text="\n".join(lines),
            )
        except Exception as err:
            logger.warning(f"抖音榜单发送新增订阅通知失败：{err}")

    def _recognize_item(
        self, title: str, mtype: MediaType, year: Optional[str] = None
    ) -> Tuple[Optional[MediaInfo], Optional[MetaBase]]:
        """按标题和可选年份识别媒体信息。"""
        meta = MetaInfo(title)
        if year:
            meta.year = str(year)
        mediainfo = self.chain.recognize_media(meta=meta, mtype=mtype, cache=True)
        if mediainfo and mediainfo.type and mediainfo.type != mtype:
            logger.warning(
                f"抖音榜单条目 {title} 识别类型不匹配：期望 {mtype.value}，实际 {mediainfo.type.value}"
            )
            return None, meta
        return mediainfo, meta

    @staticmethod
    def _extract_year(release_date: Any) -> Optional[str]:
        """从上映日期文本中提取四位年份。"""
        if not isinstance(release_date, str):
            return None
        match = re.search(r"(19|20)\d{2}", release_date)
        return match.group(0) if match else None

    @staticmethod
    def _identity_key(mediainfo: MediaInfo) -> str:
        """生成用于去重历史的统一媒体身份键。"""
        source = normalize_media_source(mediainfo.media_source)
        source_value = source.value if isinstance(source, MediaSource) else str(
            mediainfo.media_source or ""
        )
        media_type = mediainfo.type.value if mediainfo.type else ""
        return f"{source_value}:{mediainfo.media_id}:{media_type}"

    @staticmethod
    def _safe_int(value: Any) -> Optional[int]:
        """将季号字段安全转换为整数，转换失败时返回空值。"""
        try:
            if value is None or value == "":
                return None
            return int(value)
        except (TypeError, ValueError):
            return None

    @classmethod
    def _season_number(cls, season_info: Any) -> Optional[int]:
        """从 TMDB 季信息对象或字典中提取季号。"""
        if isinstance(season_info, dict):
            return cls._safe_int(season_info.get("season_number"))
        return cls._safe_int(getattr(season_info, "season_number", None))

    @classmethod
    def _latest_season_from_info(cls, season_infos: Any) -> Optional[int]:
        """从季信息列表过滤第 0 季后取最新季号。"""
        seasons: List[int] = []
        for season_info in season_infos or []:
            season = cls._season_number(season_info)
            if season is not None and season > 0:
                seasons.append(season)
        return max(seasons) if seasons else None

    @classmethod
    def _latest_season_from_media_seasons(cls, seasons: Any) -> Optional[int]:
        """从 MediaInfo.seasons 的季号键中过滤第 0 季后取最新季号。"""
        season_numbers: List[int] = []
        for season in (seasons or {}).keys():
            season_number = cls._safe_int(season)
            if season_number is not None and season_number > 0:
                season_numbers.append(season_number)
        return max(season_numbers) if season_numbers else None

    def _latest_tmdb_season(self, mediainfo: MediaInfo) -> Optional[int]:
        """查询 TMDB 或识别结果中的季信息并返回最新有效季号。"""
        source = normalize_media_source(mediainfo.media_source)
        tmdb_media_id = mediainfo.media_id if source == MediaSource.TMDB else None
        if tmdb_media_id:
            try:
                latest_season = self._latest_season_from_info(
                    TmdbChain().tmdb_seasons(tmdbid=int(tmdb_media_id))
                )
                if latest_season:
                    return latest_season
            except Exception as err:
                logger.warning(
                    f"查询 TMDB 季信息失败，标题：{getattr(mediainfo, 'title', '')}，错误：{err}"
                )
        latest_season = self._latest_season_from_info(
            getattr(mediainfo, "season_info", None)
        )
        if latest_season:
            return latest_season
        latest_season = self._latest_season_from_media_seasons(
            getattr(mediainfo, "seasons", None)
        )
        if latest_season:
            return latest_season
        return self._safe_int(getattr(mediainfo, "number_of_seasons", None))

    def _resolve_tv_season(
        self, title: str, meta: MetaBase, mediainfo: MediaInfo
    ) -> Optional[int]:
        """决定电视剧或综艺的订阅季号：标题季号优先，否则使用最新季。"""
        if getattr(meta, "begin_season", None):
            return meta.begin_season
        latest_season = self._latest_tmdb_season(mediainfo=mediainfo)
        if latest_season:
            meta.begin_season = latest_season
            logger.info(f"抖音榜单标题 {title} 未指定季号，按最新季 S{latest_season:02d} 订阅")
            return latest_season
        return None
