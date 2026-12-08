"""PromoWatch 的纯规则层：不依赖 MoviePilot，可独立单测。"""

import re

RES_RE = re.compile(r"(2160p|1080p|720p)", re.I)
YEAR_RE = re.compile(r"(19|20)\d{2}")
ID_RE = re.compile(r"(?:[?&]id=|/detail/)(\d+)")


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", (text or "").lower())


def page_id(url: str) -> str:
    m = ID_RE.search(url or "")
    return m.group(1) if m else ""


def resolution(title: str) -> str:
    m = RES_RE.search(title or "")
    return m.group(1).lower() if m else ""


def tier(title: str) -> int:
    t = (title or "").lower()
    if "remux" in t:
        return 4
    if "bluray" in t or "blu-ray" in t or "uhd" in t:
        return 3
    if "web-dl" in t or "webdl" in t:
        return 2
    if "webrip" in t or "hdtv" in t:
        return 1
    return 0


def hdr_level(title: str) -> int:
    t = f" {(title or '').lower()} "
    if "hdr10+" in t or "hdr10plus" in t:
        return 3
    if "dolby vision" in t or " dv " in t or "dovi" in t:
        return 2
    if "hdr" in t:
        return 1
    return 0


def film_query(title: str) -> str:
    """提取短搜索词：中文取年份前的中文段；英文去掉冠词后取前两个词。"""
    t = re.sub(r"^\[[^\]]*\]\s*", "", title or "")
    m = YEAR_RE.search(t)
    if m:
        t = t[:m.start()]
    t = re.sub(r"[._]+", " ", t).strip(" -[]()")
    cjk = re.search(r"[\u4e00-\u9fff][\u4e00-\u9fff0-9：:·！？\s]*", t)
    if cjk:
        return cjk.group(0).strip(" ：:·！？")
    words = t.split()
    if words and words[0].lower() in ("the", "a", "an"):
        words = words[1:]
    return " ".join(words[:4]) or (title or "")


def release_key(title: str) -> str:
    t = (title or "").lower().replace(".", " ").replace("_", " ")
    t = re.sub(r"\[[^\]]*\]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    year = YEAR_RE.search(t)
    year_text = year.group(0) if year else ""
    head = t.split(year_text)[0] if year_text else t
    group = t.rsplit("-", 1)[-1] if "-" in t else ""
    return "|".join([norm(head), year_text, resolution(t), str(tier(t)), norm(group)])


def match_torrent(entry: dict, torrents: list):
    pid = str(entry.get("torrent_id") or "")
    if pid:
        for t in torrents:
            if page_id(getattr(t, "page_url", "")) == pid:
                return t
    want = release_key(entry.get("title") or "")
    for t in torrents:
        if release_key(getattr(t, "title", "")) == want:
            return t
    return None


def best_candidate(torrents: list):
    scored = []
    for t in torrents:
        title = getattr(t, "title", "") or ""
        res = resolution(title)
        if res not in ("2160p", "1080p"):
            continue
        seeds = getattr(t, "seeders", 0) or 0
        if int(seeds) < 1:
            continue
        scored.append(((res == "2160p", tier(title), hdr_level(title), int(seeds)), t))
    if not scored:
        return None
    scored.sort(key=lambda item: item[0], reverse=True)
    return scored[0][1]


def decide(free: bool, has_state: bool, progress: float, state: str) -> str:
    """返回 done/resume/keep/pause/download/wait。

    :param free: 当前是否 100% FREE / 2X FREE
    :param has_state: 下载器中是否还有该 hash
    :param progress: 下载进度 0..1
    :param state: qB 状态字符串
    """
    if has_state and progress is not None and float(progress) >= 1:
        return "done"
    st = (state or "").lower()
    if has_state and free:
        if st.startswith(("paused", "stopped", "queued")):
            return "resume"
        return "keep"
    if has_state and not free:
        return "pause"
    if free:
        return "download"
    return "wait"
