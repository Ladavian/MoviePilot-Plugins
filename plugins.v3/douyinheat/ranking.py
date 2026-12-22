"""Douyin open platform weekly entertainment charts."""
import json
import math
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError


def request(path, form=None, token=None):
    headers = {"access-token": token} if token else {}
    req = Request("https://open.douyin.com" + path,
                  urlencode(form).encode() if form else None, headers)
    try:
        with urlopen(req, timeout=12) as response:
            result = json.load(response)
    except HTTPError as e:
        raise ValueError(f"抖音 HTTP {e.code}，请检查应用和榜单权限") from None
    data = result.get("data") or {}
    code = data.get("error_code") or result.get("extra", {}).get("error_code") or 0
    if int(code):
        raise ValueError(f"抖音错误 {int(code)}，请检查密钥和 discovery.ent 权限")
    return data


def client_token(cfg):
    if not cfg.get("key") or not cfg.get("secret"):
        raise ValueError("请填写抖音 Client Key 和 Client Secret")
    data = request("/oauth/client_token/", dict(client_key=cfg["key"],
                   client_secret=cfg["secret"], grant_type="client_credential"))
    if not data.get("access_token"):
        raise ValueError("未获取到应用令牌，请检查抖音凭据")
    return data["access_token"]


def parse(data, kind, threshold):
    threshold = int(threshold)
    if threshold < 1:
        raise ValueError("最低热度必须为正整数")
    if not isinstance(data.get("list"), list):
        raise ValueError("榜单返回异常，请检查接口权限")
    rows = []
    for item in data["list"][:30]:
        try:
            hot = float(item["hot"])
            title = item["name"].strip()
            if not title or not math.isfinite(hot) or hot < 0:
                continue
        except (AttributeError, KeyError, ValueError, TypeError):
            continue
        year = str(item.get("release_date"))[:4]
        actors = item.get("actors") or []
        if isinstance(actors, list):
            actors = " / ".join(str(a).strip("[]") for a in actors[:3])
        rows.append(dict(source_id=str(item.get("id") or ""), release=str(item.get("release_date") or ""), actors=str(actors)[:80], kind=kind, title=title, hot=int(hot), threshold=threshold,
                         year=year if re.fullmatch(r"(19|20)\d\d", year) else "",
                         poster=str(item.get("poster") or ""), time=data.get("active_time"),
                         status="未达标" if hot < threshold else "待识别"))
    if data["list"] and not rows:
        raise ValueError("未读取到有效热度")
    return sorted(rows, key=lambda r: -r["hot"])


def daily_chart(rows, snapshots, threshold):
    """Compare only adjacent source dates from the same weekly chart."""
    from datetime import date, timedelta

    threshold = int(threshold)
    if threshold < 1:
        raise ValueError("日增热度必须为正整数")
    if not rows:
        return [], snapshots
    try:
        day = date.fromisoformat(str(rows[0]["time"])[:10])
    except ValueError:
        return [], snapshots
    today = day.isoformat()
    if snapshots and today < max(snapshots):
        return [], snapshots
    yesterday = (day - timedelta(days=1)).isoformat()
    previous = snapshots.get(yesterday, {}) if day.weekday() != 0 else {}
    current, chart = {}, []
    for item in rows:
        key = item.get("source_id") or (item["title"] + "|" + item["year"])
        current[key] = item["hot"]
        if key not in previous:
            continue
        delta = item["hot"] - previous[key]
        if delta <= 0:
            continue
        chart.append(dict(item, weekly=item["hot"], hot=delta, threshold=threshold,
                          status="待识别" if delta >= threshold else "未达标"))
    return sorted(chart, key=lambda r: -r["hot"]), {yesterday: previous, today: current}
