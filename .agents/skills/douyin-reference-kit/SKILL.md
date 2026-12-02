---
name: douyin-reference-kit
description: 使用 DouK-Downloader 下载抖音视频和图文，按条数、比例或日期下载主页视频，导出一级评论，并按作者、主题或风格归档。支持作品链接、主页链接、分享文案和作品 ID。
---

# 抖音参考片库

使用包含 `download_douyin.py` 和 `pyproject.toml` 的项目根目录执行命令。优先用该项目的虚拟环境，也可用项目环境中的 `uv run python`。使用之前，先记录用户调用技能时的工作目录，再切换到项目执行命令。

## 执行

- 视频和图文作品用 `works`，可一次提供多个链接、分享文案或作品 ID。
- 主页用 `profile`，链接包含 `vid` 时仍按主页处理。默认取最近 10 条视频。指定条数用 `--limit N`，大部分默认用 `--percent 80`，全部可见视频用 `--all`。日期范围用 `--since YYYY-MM-DD` 和 `--until YYYY-MM-DD`。
- 一级评论用 `comments`，默认导出前 100 条为 CSV。可用 `--limit N` 或 `--all`。CSV 包含昵称、正文、时间、点赞数和回复数。
- 本地登录配置和代理由 `Volume/settings.json` 管理。用户需要登录时，让他们在本地界面更新 Cookie。命令和回复中只使用作品链接、ID 和保存路径。

```sh
python -X utf8 download_douyin.py works '作品链接' --output '调用目录的绝对路径' --reference-layout --theme '主题名称'
python -X utf8 download_douyin.py profile '主页链接' --limit 20 --output '调用目录的绝对路径' --reference-layout
python -X utf8 download_douyin.py comments '作品链接' --limit 100 --output '调用目录的绝对路径'
```

## 保存和归档

总是给 `--output` 传绝对路径。默认用用户调用技能时的工作目录。用户指定相对保存路径时，以调用目录为基准。用户指定直接保存到某个目录时，按指定位置执行。默认归档布局使用 `--reference-layout`，作品放在 `参考视频/<主题>/`，主页放在 `参考视频/<作者>/<主题>/`。评论使用 `--output` 下独立的导出目录。

主题明确时用 `--theme`。否则根据返回的 `items[].title`、系列名和必要的抽帧结果命名，把本次 `待归类` 文件夹在原父目录下改为主题名。同名时用 `（2）` 等后缀。用户要求按风格归档时，用 `参考视频/<作者>/<风格>/`，同风格的作品放在一起。归档现有下载时，同盘优先用硬链接，其他情况用复制，核对同名文件并保留原下载。

等待脚本退出并读取 stdout 的 JSON。退出码 `1` 时也读取。按实际文件和 `items[].status` 报告下载结果，评论条数取 `items[].count`。`listing_complete` 为 `false` 时说明列表获取不完整，并交付已有结果。改名后按新路径核对文件，再提供文件或目录链接。

合集、点赞和收藏等入口可通过 `python start_webui.py` 或项目的终端模式使用。需要交付本次新下载的文件时，核对任务结果并按调用目录下的 `参考视频` 布局整理。
