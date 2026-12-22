"""抖音影视热度榜接口的请求、解析与展示投影。"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from app.schemas.types import MediaType
from app.sdk.network import RequestUtils

BASE_URL = "https://api.amemv.com/web/api/ent/billboard/"
INFO_URL = urljoin(BASE_URL, "info/")
VERSION_URL = urljoin(BASE_URL, "version/")
SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")

BILLBOARD_TYPE_NAMES: Dict[int, str] = {
    2: "实时榜",
    1: "日榜",
    0: "周榜",
}

CHARTS: Dict[str, Dict[str, Any]] = {
    "entertainment_teleplay_v2": {
        "name": "剧集榜",
        "icon": "mdi-television-classic",
        "media_type": MediaType.TV,
    },
    "entertainment_movie_v3_cinema": {
        "name": "院线电影",
        "icon": "mdi-movie-open",
        "media_type": MediaType.MOVIE,
    },
    "entertainment_movie_v3_network": {
        "name": "网络电影",
        "icon": "mdi-filmstrip",
        "media_type": MediaType.MOVIE,
    },
    "entertainment_show_v2": {
        "name": "综艺榜",
        "icon": "mdi-television-play",
        "media_type": MediaType.TV,
    },
}

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class BillboardError(RuntimeError):
    """抖音榜单接口请求或响应解析失败。"""


def format_score(score: Any) -> str:
    """把抖音热度原值转换为以万为单位的一位小数展示文本。"""
    if score is None or score == "":
        return "—"
    try:
        raw = Decimal(str(score))
    except (InvalidOperation, TypeError, ValueError):
        return "—"
    if not raw.is_finite() or raw < 0:
        return "—"
    display = (raw / Decimal(10000)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return f"{display}万"


def format_timestamp(value: Any) -> str:
    """把 unix 秒时间戳转换为北京时间展示文本。"""
    try:
        timestamp = int(value)
    except (TypeError, ValueError):
        return ""
    if timestamp <= 0:
        return ""
    try:
        return datetime.fromtimestamp(timestamp, tz=SHANGHAI_TZ).strftime("%Y-%m-%d %H:%M:%S")
    except (OverflowError, OSError, ValueError):
        return ""


def safe_int(value: Any, default: int = 0) -> int:
    """把接口字段安全转换为整数，失败时返回默认值。"""
    try:
        if value is None or value == "":
            return default
        return int(value)
    except (TypeError, ValueError):
        return default


def pick_poster(avatar_url: Any) -> str:
    """从抖音头像/海报结构中提取首个可用图片地址。"""
    if isinstance(avatar_url, dict):
        url_list = avatar_url.get("url_list")
        if isinstance(url_list, list):
            for url in url_list:
                if isinstance(url, str) and url.strip():
                    return url.strip()
        uri = avatar_url.get("uri")
        if isinstance(uri, str):
            return uri.strip()
    if isinstance(avatar_url, str):
        return avatar_url.strip()
    return ""


def type_text(type_code: int) -> str:
    """把抖音条目类型码转换为展示文本。"""
    return {
        1: "电视剧",
        3: "电影",
    }.get(type_code, "")


def release_status_text(status_code: int) -> str:
    """把电影上映状态码转换为展示文本。"""
    return {
        1: "热映",
        2: "待映",
    }.get(status_code, "")


def normalize_item(raw: Any, fallback_rank: int) -> Optional[Dict[str, Any]]:
    """把抖音榜单原始条目解析为统一结构，缺少标题时返回 None。"""
    if not isinstance(raw, dict):
        return None
    item_info = raw.get("item_info")
    if not isinstance(item_info, dict):
        item_info = {}
    title = str(item_info.get("nickname") or "").strip()
    if not title:
        return None
    actors = [
        str(actor).strip()
        for actor in item_info.get("actors") or []
        if str(actor).strip()
    ]
    tags = [
        str(tag).strip()
        for tag in item_info.get("tags") or []
        if str(tag).strip()
    ]
    score = raw.get("score")
    try:
        score_value: Optional[int] = int(score) if score not in (None, "") else None
    except (TypeError, ValueError):
        score_value = None
    type_code = safe_int(item_info.get("type"))
    release_status = safe_int(item_info.get("release_status"))
    return {
        "item_id": str(raw.get("item_id") or ""),
        "rank": safe_int(item_info.get("rank"), fallback_rank) or fallback_rank,
        "title": title,
        "score": score_value,
        "score_text": format_score(score),
        "type": type_code,
        "type_text": type_text(type_code),
        "actors": actors,
        "tags": tags,
        "poster": pick_poster(item_info.get("avatar_url")),
        "release_status": release_status,
        "release_status_text": release_status_text(release_status),
        "release_date": str(item_info.get("release_date") or "").strip(),
        "release_area": str(item_info.get("release_area") or "").strip(),
        "episodes": safe_int(item_info.get("episodes")),
        "dy_rating": item_info.get("dy_rating") or 0,
    }


def _request_json(url: str, params: Dict[str, Any]) -> Dict[str, Any]:
    """向抖音榜单接口发起匿名 GET 请求并返回 JSON 对象。"""
    response = RequestUtils(
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json, text/plain, */*",
        },
        timeout=20,
    ).get_res(url, params=params)
    if response is None:
        raise BillboardError("抖音榜单接口请求失败，请稍后重试")
    try:
        response.raise_for_status()
        payload = response.json()
    except Exception as err:
        raise BillboardError(f"抖音榜单接口响应无效：{err}") from err
    if not isinstance(payload, dict):
        raise BillboardError("抖音榜单接口返回了无效数据")
    if payload.get("status_code") not in (0, "0"):
        message = payload.get("status_msg") or payload.get("msg") or "未知错误"
        raise BillboardError(f"抖音榜单接口返回错误：{message}")
    return payload


def validate_chart_key(chart_key: str) -> Dict[str, Any]:
    """校验榜单标识并返回对应榜单配置。"""
    chart = CHARTS.get(chart_key)
    if not chart:
        raise BillboardError(f"不支持的榜单类型：{chart_key}")
    return chart


def fetch_billboard(
    chart_key: str,
    billboard_type: int = 2,
    version: int = 0,
    count: int = 30,
    movie_type: int = 0,
) -> Dict[str, Any]:
    """获取指定抖音榜单内容并解析为统一响应结构。"""
    chart = validate_chart_key(chart_key)
    if billboard_type not in BILLBOARD_TYPE_NAMES:
        raise BillboardError(f"不支持的榜单周期：{billboard_type}")
    if movie_type not in (0, 1, 2):
        raise BillboardError(f"不支持的院线电影筛选：{movie_type}")
    safe_count = max(1, min(safe_int(count, 30), 30))
    safe_version = max(0, safe_int(version, 0))
    payload = _request_json(
        INFO_URL,
        {
            "chart_key": chart_key,
            "billboard_type": billboard_type,
            "version": safe_version,
            "count": safe_count,
            "movie_type": movie_type,
        },
    )
    raw_items = payload.get("data")
    if not isinstance(raw_items, list):
        raw_items = []
    items: List[Dict[str, Any]] = []
    for index, raw in enumerate(raw_items[:safe_count], start=1):
        item = normalize_item(raw, index)
        if item:
            items.append(item)
    active_time = payload.get("active_time")
    return {
        "chart_key": chart_key,
        "chart_name": str(chart["name"]),
        "billboard_type": billboard_type,
        "billboard_type_name": BILLBOARD_TYPE_NAMES[billboard_type],
        "version": safe_version,
        "active_time": safe_int(active_time) or None,
        "active_time_text": format_timestamp(active_time),
        "count": len(items),
        "movie_type": movie_type,
        "has_more": bool(payload.get("has_more")),
        "fetched_at": datetime.now(SHANGHAI_TZ).strftime("%Y-%m-%d %H:%M:%S"),
        "items": items,
    }


def fetch_versions(chart_key: str, billboard_type: int = 2) -> Dict[str, Any]:
    """获取指定榜单的往期版本列表。"""
    chart = validate_chart_key(chart_key)
    if billboard_type not in BILLBOARD_TYPE_NAMES:
        raise BillboardError(f"不支持的榜单周期：{billboard_type}")
    count = 24 if billboard_type == 2 else 30
    payload = _request_json(
        VERSION_URL,
        {
            "chart_key": chart_key,
            "billboard_type": billboard_type,
            "count": count,
        },
    )
    raw_versions = payload.get("data")
    if not isinstance(raw_versions, list):
        raw_versions = []
    versions: List[Dict[str, Any]] = []
    for raw in raw_versions:
        if not isinstance(raw, dict):
            continue
        version = safe_int(raw.get("version"))
        if version <= 0:
            continue
        active_time = raw.get("active_time")
        start_time = raw.get("start_time")
        end_time = raw.get("end_time")
        versions.append(
            {
                "chart_key": str(raw.get("chart_key") or chart_key),
                "version": version,
                "is_online_version": bool(raw.get("is_online_version")),
                "active_time": safe_int(active_time) or None,
                "active_time_text": format_timestamp(active_time),
                "start_time": safe_int(start_time) or None,
                "start_time_text": format_timestamp(start_time),
                "end_time": safe_int(end_time) or None,
                "end_time_text": format_timestamp(end_time),
            }
        )
    versions.sort(
        key=lambda item: (item.get("active_time") or 0, item.get("version") or 0),
        reverse=True,
    )
    historical_versions = [
        item for item in versions if not item.get("is_online_version")
    ]
    versions = (historical_versions or versions)[:3]
    return {
        "chart_key": chart_key,
        "chart_name": str(chart["name"]),
        "billboard_type": billboard_type,
        "billboard_type_name": BILLBOARD_TYPE_NAMES[billboard_type],
        "versions": versions,
    }
