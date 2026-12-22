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
        rows.append(dict(kind=kind, title=title, hot=int(hot), threshold=threshold,
                         year=year if re.fullmatch(r"(19|20)\d\d", year) else "",
                         poster=str(item.get("poster") or ""), time=data.get("active_time"),
                         status="未达标" if hot < threshold else "待识别"))
    if data["list"] and not rows:
        raise ValueError("未读取到有效热度")
    return sorted(rows, key=lambda r: -r["hot"])
