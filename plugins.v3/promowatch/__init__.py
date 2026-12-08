"""
PromoWatch 0.1.0 —— 按具体种子的促销监控（M1 骨架）

职责：
  1. 维护 watchlist（每部片一条：site + page_url + torrent id + 发布键）；
  2. 定时按预算轮转查询两站，读取 downloadvolumefactor / uploadvolumefactor；
  3. 仅当 dl == 0（100% FREE 或 2X FREE）时，经过去重后推种到 qB；
  4. 促销结束且未完成 → 暂停；完成 → done；
  5. 指定种子下架 → 按 SOP 在同片候选中选最优替换并通知。

不负责：选片（片单由 promo-pick 生成后导入）、媒体整理、删种。
"""

import copy
import json
import os
import re
import time
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.chain.download import DownloadChain
from app.chain.torrents import TorrentsChain
from app.plugins import _PluginBase
from app.schemas import NotificationType
from app.sdk.logging import logger
from app.sdk.services import DownloaderHelper

from .rules import (
    best_candidate,
    decide,
    film_query as _film_query,
    hdr_level as _hdr,
    match_torrent,
    norm as _norm,
    page_id as _page_id,
    release_key as _release_key,
    resolution as _resolution,
    tier as _tier,
)

class PromoWatch(_PluginBase):
    plugin_name = "促销监控"
    plugin_desc = "按指定种子监控站点促销：仅 100% FREE / 2X FREE 时下载，到期暂停"
    plugin_icon = "Promotion_A.png"
    plugin_version = "0.1.0"
    plugin_author = "luyang"
    author_url = ""
    plugin_config_prefix = "promowatch_"
    plugin_order = 40
    auth_level = 2

    _enabled = False
    _cron_minutes = 30
    _sites = "m-team.cc,ourbits.club"
    _savepath = "/mnt/nas/media/downloads/movies"
    _category = "movies"
    _tag = "promowatch"
    _notify = True
    _auto_replace = True
    _dry_run = False
    _budget_per_hour = 60
    _min_interval = 10
    _watchlist_json = ""
    _downloader = ""
    _library_paths = "/mnt/nas/media/library,/mnt/nas/media/downloads"

    def init_plugin(self, config: Optional[dict] = None):
        if config:
            self._enabled = bool(config.get("enabled"))
            self._cron_minutes = max(1, int(config.get("cron_minutes") or 30))
            self._sites = str(config.get("sites") or "m-team.cc,ourbits.club")
            self._savepath = str(config.get("savepath") or "/mnt/nas/media/downloads/movies")
            self._category = str(config.get("category") or "movies")
            self._tag = str(config.get("tag") or "promowatch")
            self._notify = bool(config.get("notify", True))
            self._auto_replace = bool(config.get("auto_replace", True))
            self._dry_run = bool(config.get("dry_run", False))
            self._budget_per_hour = max(1, int(config.get("budget_per_hour") or 60))
            self._min_interval = max(0, int(config.get("min_interval") or 10))
            self._downloader = str(config.get("downloader") or "")
            self._library_paths = str(
                config.get("library_paths") or "/mnt/nas/media/library,/mnt/nas/media/downloads"
            )
            self._watchlist_json = str(config.get("watchlist_json") or "").strip()
            if self._watchlist_json:
                self._import_watchlist(self._watchlist_json)

    def get_state(self) -> bool:
        return self._enabled

    # ── 调度 ────────────────────────────────────────────────
    def get_service(self) -> List[Dict[str, Any]]:
        if not self.get_state():
            return []
        return [{
            "id": "PromoWatch_Run",
            "name": "促销检查",
            "trigger": "interval",
            "kwargs": {"minutes": self._cron_minutes},
            "func": self.run,
        }]

    # ── 配置页 ──────────────────────────────────────────────
    def get_form(self) -> Tuple[List[dict], Dict[str, Any]]:
        def field(model: str, label: str, **props) -> dict:
            return {
                "component": "VCol",
                "props": {"cols": 12, "md": 4},
                "content": [{
                    "component": "VTextField",
                    "props": {"model": model, "label": label, **props},
                }],
            }

        return [{
            "component": "VForm",
            "content": [
                {"component": "VRow", "content": [
                    {"component": "VCol", "props": {"cols": 12, "md": 3}, "content": [
                        {"component": "VSwitch", "props": {"model": "enabled", "label": "启用"}}]},
                    {"component": "VCol", "props": {"cols": 12, "md": 3}, "content": [
                        {"component": "VSwitch", "props": {"model": "notify", "label": "站内信通知"}}]},
                    {"component": "VCol", "props": {"cols": 12, "md": 3}, "content": [
                        {"component": "VSwitch", "props": {"model": "auto_replace", "label": "下架自动换种"}}]},
                    {"component": "VCol", "props": {"cols": 12, "md": 3}, "content": [
                        {"component": "VSwitch", "props": {"model": "dry_run", "label": "演练（不下载）"}}]},
                ]},
                {"component": "VRow", "content": [
                    field("cron_minutes", "检查间隔（分钟）", type="number"),
                    field("budget_per_hour", "每站每小时预算"),
                    field("min_interval", "站点最小间隔（秒）"),
                    field("downloader", "下载器名称（空=默认）"),
                    field("sites", "站点 domain（逗号分隔）"),
                ]},
                {"component": "VRow", "content": [
                    field("savepath", "保存路径"),
                    field("category", "qB 分类"),
                    field("tag", "qB 标签"),
                    field("library_paths", "媒体库路径（逗号分隔）"),
                ]},
                {"component": "VRow", "content": [
                    {"component": "VCol", "props": {"cols": 12}, "content": [
                        {"component": "VTextarea", "props": {
                            "model": "watchlist_json",
                            "label": "watchlist JSON（保存时导入；空=不改）",
                            "rows": 10,
                        }}]},
                ]},
            ],
        }], {
            "enabled": False, "notify": True, "auto_replace": True, "dry_run": False,
            "cron_minutes": 30, "budget_per_hour": 60, "min_interval": 10, "downloader": "",
            "sites": "m-team.cc,ourbits.club",
            "savepath": "/mnt/nas/media/downloads/movies", "category": "movies",
            "tag": "promowatch",
            "library_paths": "/mnt/nas/media/library,/mnt/nas/media/downloads",
            "watchlist_json": "",
        }

    # ── 主流程 ──────────────────────────────────────────────
    def run(self):
        watchlist = self.get_data("watchlist") or []
        if not watchlist:
            logger.info("PromoWatch：watchlist 为空，跳过")
            return

        per_site = max(1, int(self._budget_per_hour * self._cron_minutes / 60))
        used: Dict[str, int] = {}
        entries = sorted(watchlist, key=lambda x: x.get("last_check") or "")
        actions: List[str] = []

        last_call: Dict[str, float] = {}
        for entry in entries:
            site = entry.get("site") or ""
            if not site:
                continue
            if used.get(site, 0) >= per_site:
                continue
            wait = self._min_interval - (time.time() - last_call.get(site, 0))
            if wait > 0:
                time.sleep(wait)
            last_call[site] = time.time()
            used[site] = used.get(site, 0) + 1
            try:
                action = self._process(entry)
                if action:
                    actions.append(action)
            except Exception as err:
                entry["status"] = "error"
                entry["last_error"] = f"{type(err).__name__}: {err}"[:200]
                logger.error(f"PromoWatch 处理失败：{entry.get('title')} {entry['last_error']}")
            entry["last_check"] = datetime.now(timezone.utc).isoformat()

        logger.info(f"PromoWatch 本轮：预算 {per_site}/站，实际 {used}，动作 {len(actions)}")
        for action in actions:
            logger.info(f"PromoWatch 动作：{action}")
        self.save_data("watchlist", watchlist)
        self.save_data("state", {
            "last_run": datetime.now(timezone.utc).isoformat(),
            "used": used,
            "actions": actions[-50:],
        })
        if actions and self._notify:
            self.post_message(
                mtype=NotificationType.Plugin,
                title="促销监控",
                text="\n".join(actions[-10:]),
            )

    def _process(self, entry: dict) -> Optional[str]:
        title = entry.get("title") or ""
        site = entry.get("site") or ""
        keyword = entry.get("query") or _film_query(title)
        torrents = TorrentsChain().browse(domain=site, keyword=keyword) or []
        logger.info(f"PromoWatch 查询：{site} keyword={keyword} 命中 {len(torrents)} 条")
        if not torrents:
            entry["status"] = "error"
            entry["last_error"] = "搜索无结果（可能限流）"
            logger.warning(f"PromoWatch 搜索无结果（可能限流）：{site} {keyword}")
            return None

        target = match_torrent(entry, torrents)
        if not target:
            if not self._auto_replace:
                entry["status"] = "error"
                return f"下架：{title}（{site}）"
            replacement = best_candidate(torrents)
            if not replacement:
                entry["status"] = "error"
                return f"下架且无合格替代：{title}（{site}）"
            old = entry.get("torrent_id") or entry.get("page_url")
            new_title = getattr(replacement, "title", title) or title
            entry.update({
                "torrent_id": _page_id(getattr(replacement, "page_url", "")),
                "page_url": getattr(replacement, "page_url", ""),
                "title": new_title,
                "release_key": _release_key(new_title),
                "resolution": _resolution(new_title),
                "hash": "",
                "status": "waiting",
            })
            return f"换种：{title} {old} → {entry['torrent_id']}"

        dl = getattr(target, "downloadvolumefactor", None)
        ul = getattr(target, "uploadvolumefactor", None)
        free = (dl == 0)
        entry["last_promo"] = "2xfree" if free and ul == 2 else ("free" if free else "none")

        torrent_hash = entry.get("hash")
        state = self._torrent_state(torrent_hash) if torrent_hash else None
        progress = float(state.get("progress") or 0) if state else None
        action = decide(free, state is not None, progress, state.get("state") if state else "")

        if action == "done":
            entry["status"] = "done"
            entry["last_promo"] = "done"
            return f"已完成：{title}"
        if action == "resume":
            self._start(entry)
            entry["status"] = "downloading"
            return f"已续传：{title}"
        if action == "keep":
            entry["status"] = "downloading"
            return None
        if action == "pause":
            self._pause(entry)
            entry["status"] = "paused"
            return f"促销结束已暂停：{title}"
        if action == "wait":
            return None

        # action == download
        if entry.get("status") == "done":
            return None
        dup = self._dedup(entry, target)
        if dup:
            entry["status"] = "dup"
            return f"去重跳过：{title}（{dup}）"
        if self._dry_run:
            entry["status"] = "waiting"
            return f"演练命中免费：{title}"
        ok, msg = self._download(entry, target)
        entry["status"] = "downloading" if ok else "error"
        return f"{'已下载' if ok else '下载失败'}：{title} {msg}"

    # ── 去重 ────────────────────────────────────────────────
    def _dedup(self, entry: dict, torrent: Any) -> Optional[str]:
        title = getattr(torrent, "title", "") or entry.get("title") or ""
        key = _release_key(title)
        for name in self._downloader_names():
            if _release_key(name) == key:
                return "下载器已有同发布"
        res = _resolution(title)
        level = _tier(title)
        for lib_title, lib_res, lib_tier in self._library():
            if not self._same_film(lib_title, title):
                continue
            if lib_res == "2160p" and res != "2160p":
                return "库中已有更高分辨率"
            if lib_res == res and lib_tier >= level:
                return "库中已有同规格"
        return None

    @staticmethod
    def _same_film(lib_title: str, title: str) -> bool:
        a = _norm(_film_query(lib_title))
        b = _norm(_film_query(title))
        if not a or not b:
            return False
        return a == b or a in _norm(title) or b in _norm(lib_title)

    def _torrent_state(self, torrent_hash: str) -> Optional[dict]:
        try:
            torrents, _ = self._service().instance.get_torrents(ids=torrent_hash)
            return (torrents or [None])[0]
        except Exception:
            return None

    def _downloader_names(self) -> List[str]:
        try:
            service = self._service()
            torrents, _ = service.instance.get_torrents()
            return [str((torrent or {}).get("name") or "") for torrent in (torrents or [])]
        except Exception:
            return []

    def _library(self) -> List[Tuple[str, str, int]]:
        cached = self.get_data("library_cache") or {}
        if cached.get("date") == date.today().isoformat():
            return [(item[0], item[1], int(item[2]) if len(item) > 2 else 0) for item in cached.get("items") or []]
        items: List[List[Any]] = []
        for root in [p.strip() for p in self._library_paths.split(",") if p.strip()]:
            if not os.path.isdir(root):
                continue
            for _dirpath, _dirnames, filenames in os.walk(root):
                for filename in filenames:
                    if not filename.lower().endswith((".mkv", ".mp4", ".iso")):
                        continue
                    base = os.path.splitext(filename)[0]
                    items.append([base, _resolution(base), _tier(base)])
                if len(items) > 5000:
                    break
        self.save_data("library_cache", {"date": date.today().isoformat(), "items": items})
        return [(item[0], item[1], int(item[2])) for item in items]

    # ── 下载器动作 ──────────────────────────────────────────
    def _service(self):
        helper = DownloaderHelper()
        if self._downloader:
            return helper.get_service(name=self._downloader)
        configs = helper.get_configs() or {}
        for name in configs:
            service = helper.get_service(name=name)
            if service:
                return service
        raise RuntimeError("没有可用下载器")

    def _download(self, entry: dict, torrent: Any) -> Tuple[bool, str]:
        service = self._service()
        downloader = service.instance
        content = getattr(torrent, "enclosure", None)
        if not content:
            return False, "缺少下载链接"
        cookie = getattr(torrent, "site_cookie", None)
        if isinstance(content, str) and not content.startswith("magnet"):
            tmp = copy.copy(torrent)
            tmp.enclosure = content
            tmp.site_cookie = cookie
            content, _, _ = DownloadChain().download_torrent(tmp)
            if not content:
                return False, "种子文件获取失败"
        ok, ids = downloader.add_torrent(
            content=content,
            download_dir=self._savepath,
            cookie=cookie,
            category=self._category,
            tag=[self._tag],
            is_paused=False,
        )
        if not ok:
            return False, "qB 拒绝加种"
        torrent_hash = ids[0] if ids else ""
        entry["hash"] = torrent_hash
        if torrent_hash:
            downloader.set_torrents_tag(ids=torrent_hash, tags=[self._tag])
        return True, torrent_hash

    def _start(self, entry: dict):
        try:
            self._service().instance.start_torrents(ids=entry.get("hash") or "")
        except Exception as err:
            logger.warning(f"PromoWatch 续传失败：{entry.get('title')} {err}")

    def _pause(self, entry: dict):
        try:
            self._service().instance.stop_torrents(ids=entry.get("hash") or "")
        except Exception as err:
            logger.warning(f"PromoWatch 暂停失败：{entry.get('title')} {err}")

    # ── 导入 / 页面 ─────────────────────────────────────────
    def _import_watchlist(self, raw: str):
        try:
            data = json.loads(raw)
            if not isinstance(data, list):
                raise ValueError("watchlist 必须是数组")
        except Exception as err:
            logger.error(f"PromoWatch 导入失败：{err}")
            return
        normalized = []
        for item in data:
            if not isinstance(item, dict) or not item.get("title") or not item.get("site"):
                continue
            normalized.append({
                "title": item["title"],
                "query": item.get("query") or "",
                "year": item.get("year"),
                "site": item["site"],
                "torrent_id": str(item.get("torrent_id") or _page_id(item.get("page_url", ""))),
                "page_url": item.get("page_url", ""),
                "release_key": item.get("release_key") or _release_key(item["title"]),
                "resolution": item.get("resolution") or _resolution(item["title"]),
                "hash": item.get("hash") or "",
                "status": item.get("status") or "waiting",
                "last_check": item.get("last_check"),
                "last_promo": item.get("last_promo"),
            })
        self.save_data("watchlist", normalized)
        logger.info(f"PromoWatch 导入 {len(normalized)} 条 watchlist")

    def get_page(self) -> List[dict]:
        rows = self.get_data("watchlist") or []
        state = self.get_data("state") or {}
        return [{
            "component": "VRow",
            "content": [{
                "component": "VCol",
                "props": {"cols": 12},
                "content": [
                    {"component": "VAlert", "props": {
                        "type": "info",
                        "variant": "tonal",
                        "text": f"watchlist {len(rows)} 条；最近运行：{state.get('last_run', '未运行')}",
                    }},
                    {"component": "VTable", "props": {
                        "headers": [
                            {"title": "标题", "key": "title"},
                            {"title": "站点", "key": "site"},
                            {"title": "状态", "key": "status"},
                            {"title": "促销", "key": "last_promo"},
                            {"title": "最近检查", "key": "last_check"},
                        ],
                        "items": rows,
                        "density": "compact",
                    }},
                ],
            }],
        }]

    def get_api(self) -> List[Dict[str, Any]]:
        return []

    def get_command(self) -> List[Dict[str, Any]]:
        return []

    def stop_service(self):
        pass
