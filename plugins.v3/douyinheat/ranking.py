"""Public Douyin topics, with film identities from the public Douban catalogue."""
import json
import re
from datetime import date, timedelta
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def fetch(url, referer):
    req = Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": referer})
    with urlopen(req, timeout=6) as response:
        return json.load(response)


def topics():
    for url in ("https://aweme.snssdk.com/aweme/v1/hot/search/list/",
                "https://www.iesdouyin.com/web/api/v2/hotsearch/billboard/word/"):
        try:
            result = fetch(url, "https://www.douyin.com/")
            data = result.get("data", result)
            if data.get("word_list") and data.get("active_time"):
                date.fromisoformat(data["active_time"][:10])
                return data
        except (OSError, ValueError, AttributeError, TypeError):
            continue
    raise ValueError("抖音公开热榜暂不可用，请稍后重试")


def resolve(word, candidates):
    matches = {}
    for item in candidates:
        title = item.get("title", "").strip()
        if len(title) < 3 or not word.startswith(title) or not item.get("id"):
            continue
        if not re.fullmatch(r"(19|20)\d{2}", str(item.get("year", ""))):
            continue
        matches[str(item["id"])] = item
    if len(matches) != 1:
        return None
    item = next(iter(matches.values()))
    kind = "tv" if int(item.get("episode") or 0) > 0 else "movie"
    return dict(kind=kind, title=item["title"], year=str(item["year"]),
                poster=item.get("img") or "", source_id=str(item["id"]), topic=word)


def collect(data):
    rows, failures, queries = [], 0, {}
    for item in data["word_list"]:
        word = item.get("word", "").strip().lstrip("#")
        # Entertainment tags are hints only. Untagged fallback needs explicit film wording.
        if item.get("sentence_tag") not in (2001, 2002, 2003, 2004) and not re.search(
                "电影|电视剧|定档|上映|票房|大结局|开播|剧集|收官|热映", word):
            continue
        word = re.sub(r"^(电视剧|电影|剧集|网剧|新剧|《)", "", word).lstrip("《")
        prefix = word[:3]
        if len(prefix) < 3 or not item.get("hot_value"):
            continue
        try:
            if prefix not in queries:
                if len(queries) >= 12:
                    continue
                queries[prefix] = fetch("https://movie.douban.com/j/subject_suggest?" +
                                        urlencode({"q": prefix}), "https://movie.douban.com/")
            row = resolve(word, queries[prefix])
            if row:
                rows.append(dict(row, time=data["active_time"], hot=int(item["hot_value"])))
        except (OSError, ValueError, TypeError, AttributeError):
            failures += 1
    return rows, failures


def charts(samples, fresh, stamp, cfg):
    today = date.fromisoformat(stamp[:10])
    monday = today - timedelta(days=today.weekday())
    kept = {k: v for k, v in samples.items() if monday.isoformat() <= k <= today.isoformat()}
    day = kept.setdefault(today.isoformat(), {})
    for row in fresh:
        key = row["source_id"]
        if key not in day or day[key]["hot"] <= row["hot"]:
            day[key] = row
    week = {}
    for entries in kept.values():
        for key, row in entries.items():
            if key not in week or row["hot"] >= week[key]["hot"]:
                week[key] = row

    def render(entries):
        rows = []
        for row in entries.values():
            kind = row["kind"]
            if not cfg.get(kind, True):
                continue
            threshold = int(cfg.get(kind + "_min", 1000000))
            if threshold < 1:
                raise ValueError("热度下限必须为正整数")
            rows.append(dict(row, threshold=threshold,
                             status="待识别" if row["hot"] >= threshold else "未达标"))
        return sorted(rows, key=lambda r: -r["hot"])
    return render(week), render(day), kept
