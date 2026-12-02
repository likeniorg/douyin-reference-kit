import sys
from argparse import ArgumentParser
from asyncio import run, wait_for
from contextlib import asynccontextmanager, redirect_stdout
from csv import writer
from datetime import date, datetime, timedelta, timezone
from itertools import count
from json import dumps
from math import ceil
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory, mkdtemp
from urllib.parse import urlsplit


SHANGHAI_TIME = timezone(timedelta(hours=8))


def normalize_link(value: str) -> str:
    if value.isascii() and value.isdecimal():
        return value
    url = urlsplit(value)
    host = url.netloc.lower()
    if host in {"douyin.com", "iesdouyin.com"}:
        host = f"www.{host}"
    if (
        url.scheme in {"http", "https"}
        and host in {"www.douyin.com", "v.douyin.com", "www.iesdouyin.com"}
    ):
        return url._replace(scheme="https", netloc=host).geturl()
    return ""


def extract_links(inputs):
    from src.link.requester import Requester

    return list(
        dict.fromkeys(
            link.rstrip(".,;!?)]），。；！？")
            for value in inputs
            for link in (Requester.URL.findall(value) or [value.strip()])
        )
    )


async def resolve_id(server, value, *, profile=False):
    link = normalize_link(value)
    if not link:
        return None
    if link.isdecimal():
        return link if not profile and 15 <= len(link) <= 22 else None
    extractor = server.links
    extract = extractor.user if profile else extractor.detail
    if ids := extract(link):
        return ids[0]
    if urlsplit(link).netloc in {"v.douyin.com", "www.iesdouyin.com"}:
        resolved = await wait_for(extractor.requester.request_url(link), timeout=20)
        if resolved and (ids := extract(normalize_link(resolved))):
            return ids[0]
    return None


async def download_work(server, record, source, folder):
    entry = source if isinstance(source, dict) else None
    link = f"https://www.douyin.com/video/{entry['aweme_id']}" if entry else source
    result = {"link": link, "status": "failed", "files": []}
    expected = 0
    try:
        detail_id = entry["aweme_id"] if entry else await resolve_id(server, link)
        if not detail_id:
            return dict(result, message="请提供抖音作品链接或作品 ID")
        result["id"] = detail_id
        works = await server.extractor.run([entry], record) if entry else []
        if not works or not works[0].get("downloads"):
            works = await server._handle_detail([detail_id], False, record, api=True)
        if not works or not (media := works[0].get("downloads")):
            return dict(result, message="未取得作品媒体地址，请检查作品和本地 Cookie")

        result["title"] = works[0].get("desc") or ""
        result["author"] = works[0].get("nickname") or ""
        expected = len(media) if isinstance(media, list) else 1
        folder.mkdir(exist_ok=True)
        await server.downloader.batch_processing([works[0]], folder, ignore_record=True)
    except Exception as error:
        message = f"处理失败（{type(error).__name__}）"
    else:
        message = "媒体文件下载不完整"

    files = [
        str(path)
        for path in sorted(folder.glob("*"))
        if path.is_file() and path.stat().st_size > 0
    ]
    if files:
        status = "completed" if len(files) == expected else "partial"
        return dict(
            result,
            status=status,
            files=files,
            message="下载完成" if status == "completed" else message,
        )
    return dict(result, message=message)


@asynccontextmanager
async def project():
    from src.application import TikTokDownloader
    from src.application.main_server import APIServer

    async with TikTokDownloader() as app:
        app.check_config()
        await app.check_settings(False, background_update=False)
        await app.parameter.update_params_offline()
        yield APIServer(app.parameter, app.database)


def new_folder(server, output, prefix="抖音_"):
    base = (output or server._get_download_root()).resolve()
    base.mkdir(parents=True, exist_ok=True)
    return Path(mkdtemp(prefix=prefix, dir=base))


def safe_folder_name(server, name, fallback):
    name = server._sanitize_folder_name(name or "", fallback).rstrip(". ")
    return f"_{name}" if PureWindowsPath(name).is_reserved() else name


def new_reference_folder(server, output, author, theme):
    root = (output or Path.cwd()).resolve() / "参考视频"
    if author:
        root = root / author
    root.mkdir(parents=True, exist_ok=True)
    name = safe_folder_name(server, theme, "待归类")
    for index in count(1):
        folder = root / (name if index == 1 else f"{name}（{index}）")
        try:
            folder.mkdir()
        except FileExistsError:
            continue
        return folder


async def save_works(server, inputs, output, *, reference_layout=False, author=None, theme=None):
    if not inputs:
        return {"folder": None, "items": []}

    if reference_layout:
        folder = new_reference_folder(server, output, author, theme)
    else:
        folder = new_folder(server, output)
    engine = server.downloader
    engine.music = engine.static_cover = engine.dynamic_cover = False
    engine.folder_mode = False
    record_root, params, logger = server.record.run(server.parameter, blank=True)
    items = []
    with TemporaryDirectory(prefix="douk-") as cache:
        engine.cache = Path(cache)
        async with logger(record_root, console=server.console, **params) as record:
            for index, source in enumerate(inputs, start=1):
                destination = folder if len(inputs) == 1 else folder / f"{index:02d}"
                items.append(await download_work(server, record, source, destination))
                if (
                    destination != folder
                    and destination.is_dir()
                    and not any(destination.iterdir())
                ):
                    destination.rmdir()

    if not any(folder.iterdir()):
        folder.rmdir()
        folder = None
    return {"folder": str(folder) if folder else None, "items": items}


async def download(inputs, output, *, reference_layout=False, theme=None):
    async with project() as server:
        return await save_works(
            server, extract_links(inputs), output, reference_layout=reference_layout, theme=theme
        )


async def collect_pages(endpoint, key, id_key, *, limit=None, select=None, ordered=False):
    selected = {}
    seen_cursors = {endpoint.cursor}
    count = 0
    while True:
        await endpoint.run(single_page=True)
        page = endpoint.last_page
        if not isinstance(page, dict) or page.get("status_code", 0) != 0:
            break
        rows = page.get(key)
        if rows is None and page.get("total") == 0 and page.get("has_more") == 0:
            return list(selected.values()), True
        if not isinstance(rows, list) or "has_more" not in page:
            break
        for row in rows:
            row_id = row.get(id_key)
            if row_id and row_id not in selected and (select is None or select(row)):
                selected[row_id] = row
                if not ordered or not row.get("is_top"):
                    count += 1
        if not page["has_more"] or (limit is not None and count >= limit):
            return list(selected.values()), True
        if endpoint.cursor in seen_cursors or endpoint.finished:
            break
        seen_cursors.add(endpoint.cursor)
        endpoint.response.clear()
    return list(selected.values()), False


def profile_folder_name(server, account_id, videos):
    fallback = f"用户_{account_id[-12:]}"
    for video in videos:
        author = video.get("author") or {}
        if author.get("sec_uid") == account_id and author.get("nickname"):
            return safe_folder_name(server, author["nickname"], fallback)
    return fallback


async def download_profile(args):
    from src.interface import Account

    async with project() as server:
        links = extract_links([args.link])
        account_id = await resolve_id(server, links[0], profile=True)
        if not account_id:
            return {"error": "请提供有效的抖音主页链接", "items": []}

        def is_video(row):
            timestamp = row.get("create_time")
            if not timestamp or not row.get("video") or row.get("images"):
                return False
            published = datetime.fromtimestamp(timestamp, SHANGHAI_TIME).date()
            return (args.since or date.min) <= published <= (args.until or date.max)

        limit = args.limit
        if not any((limit, args.all, args.percent, args.since, args.until)):
            limit = 10
        videos, complete = await collect_pages(
            Account(server.parameter, sec_user_id=account_id),
            "aweme_list",
            "aweme_id",
            limit=limit,
            select=is_video,
            ordered=True,
        )
        videos.sort(key=lambda row: row["create_time"], reverse=True)
        if args.percent:
            limit = ceil(len(videos) * args.percent / 100)
        author = (
            profile_folder_name(server, account_id, videos) if args.reference_layout else None
        )
        result = await save_works(
            server,
            videos[:limit],
            args.output,
            reference_layout=args.reference_layout,
            author=author,
            theme=args.theme,
        )
        result["listing_complete"] = complete
        result["requested"] = limit
        if not videos:
            result["message"] = (
                "没有符合条件的可见视频"
                if complete
                else "主页列表获取失败，请检查 Cookie 或主页权限"
            )
        return result


def csv_value(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


async def export_comments(args):
    from src.interface import Comment

    async with project() as server:
        links = extract_links([args.link])
        detail_id = await resolve_id(server, links[0])
        if not detail_id:
            return {"error": "请提供有效的抖音作品链接或 ID", "items": []}
        limit = None if args.all else args.limit or 100
        comments, complete = await collect_pages(
            Comment(server.parameter, detail_id=detail_id, count=20),
            "comments",
            "cid",
            limit=limit,
        )
        item = {
            "link": links[0],
            "id": detail_id,
            "status": "failed",
            "files": [],
            "count": 0,
        }
        if not comments and not complete:
            item["message"] = "评论获取失败，请检查 Cookie 或作品权限"
            return {"folder": None, "items": [item], "listing_complete": False}

        root, params, logger = server.record.run(
            server.parameter, type_="comment", blank=True
        )
        async with logger(root, console=server.console, **params) as record:
            rows = await server.extractor.run(comments[:limit], record, type_="comment")
        folder = new_folder(server, args.output, "抖音评论_")
        path = folder / f"{detail_id}_评论.csv"
        with path.open("w", encoding="utf-8-sig", newline="") as file:
            csv = writer(file)
            columns = {
                "nickname": "昵称",
                "text": "评论",
                "create_time": "时间",
                "digg_count": "点赞数",
                "reply_comment_total": "回复数",
            }
            csv.writerow(columns.values())
            for row in rows:
                csv.writerow(csv_value(row[key]) for key in columns)
        item.update(
            status="completed" if complete else "partial",
            files=[str(path)],
            count=len(rows),
        )
        return {"folder": str(folder), "items": [item], "listing_complete": complete}


def positive(value):
    number = int(value)
    if number < 1:
        raise ValueError
    return number


def main():
    parser = ArgumentParser(description="下载抖音作品和主页视频，导出作品评论")
    commands = parser.add_subparsers(dest="mode", required=True)
    works = commands.add_parser("works", help="下载单条或多条作品")
    works.add_argument("links", nargs="+", help="作品链接、分享文案或作品 ID")
    profile = commands.add_parser("profile", help="按数量、比例或日期下载主页视频")
    profile.add_argument("link", help="抖音主页链接或分享文案")
    profile.add_argument("--since", type=date.fromisoformat, help="起始日期 YYYY-MM-DD")
    profile.add_argument("--until", type=date.fromisoformat, help="结束日期 YYYY-MM-DD")
    comments = commands.add_parser("comments", help="导出作品一级评论为 CSV")
    comments.add_argument("link", help="作品链接、分享文案或作品 ID")
    for command in (works, profile, comments):
        command.add_argument("-o", "--output", type=Path, help="保存目录，默认使用项目设置")
    for command in (works, profile):
        command.add_argument(
            "--reference-layout",
            action="store_true",
            help="在保存目录下建参考视频目录，主页下载按作者归档",
        )
        command.add_argument("--theme", help="主题文件夹名称，使用参考视频布局")
    for command in (profile, comments):
        scope = command.add_mutually_exclusive_group()
        scope.add_argument("--limit", type=positive, help="最多获取的条数")
        scope.add_argument("--all", action="store_true", help="获取所有可见结果")
        if command is profile:
            scope.add_argument(
                "--percent",
                type=int,
                choices=range(1, 101),
                metavar="1-100",
                help="下载指定比例的视频，按从新到旧选取",
            )

    arguments = sys.argv[1:]
    if arguments and arguments[0] not in {"works", "profile", "comments", "-h", "--help"}:
        arguments = ["works", *arguments]
    args = parser.parse_args(arguments)
    if args.mode in {"works", "profile"} and args.theme:
        args.reference_layout = True
    if args.mode == "profile" and args.since and args.until and args.since > args.until:
        profile.error("起始日期应早于或等于结束日期")
    try:
        with redirect_stdout(sys.stderr):
            match args.mode:
                case "works":
                    result = run(
                        download(
                            args.links,
                            args.output,
                            reference_layout=args.reference_layout,
                            theme=args.theme,
                        )
                    )
                case "profile":
                    result = run(download_profile(args))
                case "comments":
                    result = run(export_comments(args))
    except Exception as error:
        result = {"error": f"下载任务中断（{type(error).__name__}）", "items": []}
    print(dumps(result, ensure_ascii=False))
    return int(
        not result["items"]
        or not result.get("listing_complete", True)
        or any(item["status"] != "completed" for item in result["items"])
    )


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
