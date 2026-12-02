# DouK-Downloader

DouK-Downloader 是一个在本机运行的抖音和 TikTok 下载工具。可以通过 Web 界面操作，也可以在终端或 Codex 里批量下载抖音视频、导出评论，并按作者和主题整理参考素材。

[English](README_EN.md)

## 上游项目与修改说明

本项目基于 JoeanAmier 的 DouK-Downloader（原名 TikTokDownloader）修改，按 GNU GPL v3.0 发布。 [上游项目](https://github.com/JoeanAmier/TikTokDownloader) · [许可证全文](license)

本版本修改记录（2026-12-02）涵盖 Web 界面启动入口、命令行批量下载、一级评论 CSV 导出、Codex 技能，以及按作者和主题归档参考视频。

## 快速开始

需要 Python 3.12 或更高版本。下载源码后，可在项目根目录使用 uv 安装和启动：

```sh
uv sync --no-dev
uv run python start_webui.py
```

打开 [Web 界面](http://127.0.0.1:5555/)。Windows 用户完成依赖安装后，也可以双击 [webui.bat](webui.bat) 启动。

使用 pip 时，先创建并激活 `.venv`，运行 `python -m pip install -r requirements.txt`，再用 `python` 代替示例中的 `uv run python`。

网页支持单条作品、多个链接、账号主页、合集、搜索、评论与回复。下载进度和保存路径在「任务与本地文件」里查看。需要登录时，在「Cookie 与设置」里填写自己的 Cookie。 [Cookie 获取教程](docs/Cookie获取教程.md)

## 命令行

以下示例在项目根目录执行。将引号内的占位文字替换为自己的抖音链接。

```sh
# 下载多条作品，保存在「参考视频/萌宠职场短剧」下
uv run python download_douyin.py works "作品链接一" "作品链接二" --output . --theme "萌宠职场短剧"

# 按发布时间取作者最近 20 条视频
uv run python download_douyin.py profile "主页链接" --limit 20 --output . --theme "AI 创作吐槽"

# 将作品的前 100 条一级评论导出为 CSV
uv run python download_douyin.py comments "作品链接" --limit 100 --output .
```

| 命令 | 用途 |
| --- | --- |
| `works` | 下载一个或多个视频或图文作品。可传作品链接、分享文案或作品 ID。 |
| `profile` | 下载主页发布的视频。默认最近 10 条。用 `--limit N` 指定条数、`--percent 80` 取最新的 80%，或用 `--all` 下载全部可见视频。可用 `--since` 和 `--until` 按发布日期筛选，格式为 `YYYY-MM-DD`。 |
| `comments` | 导出作品的一级评论。默认最多 100 条，可用 `--limit N` 或 `--all`。CSV 包含昵称、正文、时间、点赞数和回复数。 |

`--output` 指定保存位置。视频命令传 `--theme` 或 `--reference-layout` 时，会在该位置下创建「参考视频」目录。命令行会输出实际保存路径和每条作品的结果。

## Codex 技能

在项目目录打开 Codex，输入 `$douyin-downloader` 后直接描述任务。例如：

- 「把这几条链接下载下来，主题叫‘萌宠职场短剧’。」
- 「下载这个主页最近 20 条视频，同风格的放在一起。」
- 「把这条作品的前 50 条评论导出为 CSV。」

默认保存到调用技能时所在的目录。可以在请求中指定其他位置。用户指定主题时，以该主题为文件夹名。未指定时，技能会结合标题、系列和代表画面命名，难以判断的素材放进「待归类」。 [技能说明](.agents/skills/douyin-downloader/SKILL.md)

```text
调用目录/
├── 参考视频/
│   ├── 萌宠职场短剧/           # 一批作品链接
│   └── 作者昵称/
│       └── AI 创作吐槽/        # 主页下载或主题归档
└── 抖音评论_…/
    └── 作品ID_评论.csv
```

## 本地数据

首次运行时，程序会生成 `Volume/settings.json`。Cookie 和代理配置在本机填写。这些配置、默认下载目录、评论导出和数据库均已加入 Git 和 Docker 的排除规则。 [.gitignore](.gitignore) · [.dockerignore](.dockerignore)

下载范围取决于作品和账号对当前登录状态的可见权限。请只保存和使用你有权处理的内容。

## 更多文档

- [项目文档](docs/DouK-Downloader文档.md)
- [本机 API 文档](http://127.0.0.1:5555/docs)（启动 Web 界面后可打开）
