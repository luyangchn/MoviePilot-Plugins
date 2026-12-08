# PromoWatch（MoviePilot 插件）

按指定种子监控 PT 站点促销：仅当 `downloadvolumefactor == 0`（100% FREE / 2X FREE）时经过去重后推种到 qB；促销结束且未完成则暂停；指定种子下架时按 SOP 换同片最优候选。

## 安装（本地插件仓）

前提：MoviePilot 容器已设置 `PLUGIN_LOCAL_REPO_PATHS=/config/plugins_repo`（写入 `app.env` 后需重启容器生效）。

```bash
# 1) 仓内源码放入本地插件仓，目录名必须是插件 id 的小写
mkdir -p /srv/moviepilot/config/plugins_repo/plugins/promowatch
cp /home/luyang/homelab/deploy/services/moviepilot/plugins/promo_watch/__init__.py \
   /srv/moviepilot/config/plugins_repo/plugins/promowatch/__init__.py

# 2) package.json 索引（必须带 "v3": true，否则会被兼容性过滤）
#    见 /srv/moviepilot/config/plugins_repo/package.json 的 PromoWatch 条目

# 3) 安装并重载
. /etc/homelab/moviepilot-api.env
curl -sS -G -H "X-API-KEY: $MP_API_KEY" \
  --data-urlencode 'repo_url=local://PromoWatch' --data-urlencode 'force=true' \
  "$MP_BASE_URL/api/v1/plugin/install/PromoWatch"
curl -sS -X POST -H "X-API-KEY: $MP_API_KEY" \
  "$MP_BASE_URL/api/v1/plugin/reload/PromoWatch"
```

## 配置

| 字段 | 默认 | 说明 |
|---|---|---|
| `cron_minutes` | 30 | 检查间隔 |
| `budget_per_hour` | 40 | 每站每小时预算 |
| `savepath` / `category` / `tag` | NAS movies / `movies` / `promowatch` | 落点 |
| `dry_run` | false | 只报不下载 |
| `auto_replace` | true | 下架自动换种 |
| `watchlist_json` | 空 | 非空时保存即导入（会重置状态） |

watchlist 数据存在插件数据里，导入后应把 `watchlist_json` 清空。

## 依赖的 MP 能力

`TorrentsChain().browse`（站点搜索与促销字段）、`DownloadChain().download_torrent`（取种）、`DownloaderHelper`（qB 推种/暂停/标签）、`post_message`（站内信）。

## 已知边界

- 搜索被站点限流返回 0 条时，不换种，只标记 `搜索无结果（可能限流）`。
- `freedate` 常为空，促销到期只能靠下一轮 `dl` 变回非 0 判断。
- 完成状态靠下载器 `progress >= 1` 回写；不负责整理与删种。
