# 参考片库 · douyin-reference-kit

一个在本机运行的 AI Agent 技能。发送抖音链接，用自然语言下载视频、导出评论，并按作者和主题整理参考素材。

## 能做什么

- 下载单条作品、分享文案里的链接或一批视频和图文。
- 下载主页最近指定数量、指定比例、指定日期范围或全部可见视频。
- 导出作品的一级评论，支持指定数量或全部可见评论。
- 结合标题和画面，把同一作者的相似内容整理到主题或风格文件夹。

## 开始使用

需要 Python 3.12 或更高版本。克隆项目后，在项目目录安装依赖：

```sh
git clone https://github.com/likeniorg/douyin-reference-kit.git
cd douyin-reference-kit
uv sync --no-dev
```

也可以创建并激活 Python 虚拟环境，再运行 `python -m pip install -r requirements.txt`。

在支持技能的 AI Agent 中加载 [douyin-reference-kit 技能文件](.agents/skills/douyin-reference-kit/SKILL.md)，然后发送链接和要求。Codex 可以在项目目录中调用 `$douyin-reference-kit`。其他 Agent 可按其技能加载方式加载该文件，或直接让 Agent 读取它并遵循其中的步骤。Agent 需要能访问项目文件、执行本地命令并联网。

例如：

- 「把这些链接下载下来，主题叫萌宠职场短剧。」
- 「下载这个主页最近 20 条视频，把同风格的放在一起。」
- 「导出这条作品的前 50 条评论。」

主页默认取最近 10 条视频。「大部分」默认取最新的 80%。评论默认导出前 100 条一级评论，CSV 包含昵称、正文、时间、点赞数和回复数。 [技能说明](.agents/skills/douyin-reference-kit/SKILL.md)

## 文件保存在哪里

默认保存到调用技能时的工作目录。你也可以在对话里指定其他位置。

```text
调用目录/
├── 参考视频/
│   ├── 萌宠职场短剧/           # 一批作品链接
│   └── 作者昵称/
│       └── AI 创作吐槽/        # 主页下载或主题归档
└── 抖音评论_…/
    └── 作品ID_评论.csv
```

指定主题时使用你给的名称。没有指定时，技能会根据标题、系列和需要时抽取的画面命名，暂时无法判断的放到「待归类」。

## Cookie 和本地数据

首次运行时，项目会生成 `Volume/settings.json`。获取主页或评论遇到登录限制时，可以通过 `uv run python start_webui.py` 启动本地界面，在「Cookie 与设置」填写 Cookie。 [Cookie 获取教程](docs/Cookie获取教程.md)

Cookie、数据库和默认下载产物已加入 Git 排除规则。下载范围取决于作品和账号对当前登录状态的可见权限。

## 上游项目与许可

本项目基于 JoeanAmier 的 DouK-Downloader（原名 TikTokDownloader）修改。2026-12-02 的修改包括 Agent 技能、命令行批量下载、一级评论 CSV 导出、按作者和主题归档，以及 Web 界面启动入口。本项目按 GNU GPL v3.0 发布。 [上游项目](https://github.com/JoeanAmier/TikTokDownloader) · [许可证全文](license)
