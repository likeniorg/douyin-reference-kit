from asyncio import TimeoutError as AsyncTimeoutError, create_task, sleep as async_sleep, wait_for
from datetime import datetime
from pathlib import Path
from re import fullmatch as re_fullmatch, sub as re_sub
from subprocess import Popen
from textwrap import dedent
from typing import TYPE_CHECKING
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from uvicorn import Config, Server

from ..custom import (
    __VERSION__,
    ROOT,
    SERVER_HOST,
    SERVER_PORT,
    VERSION_BETA,
    is_valid_token,
)
from ..models import (
    Account,
    AccountTiktok,
    Comment,
    DataResponse,
    Detail,
    DetailTikTok,
    GeneralSearch,
    Live,
    LiveSearch,
    LiveTikTok,
    Mix,
    MixTikTok,
    Reply,
    Settings,
    ShortUrl,
    UrlResponse,
    UserSearch,
    VideoSearch,
)
from ..translation import _
from .main_terminal import TikTok

if TYPE_CHECKING:
    from ..config import Parameter
    from ..manager import Database

__all__ = ["APIServer"]


def token_dependency(token: str = Header(None)):
    if not is_valid_token(token):
        raise HTTPException(
            status_code=403,
            detail=_("验证失败！"),
        )


class ParseLinkRequest(BaseModel):
    text: str
    type: str = "user"  # user | detail | mix | live
    tiktok: bool = False
    proxy: str | None = None


class WebUIDownloadAccountRequest(BaseModel):
    sec_user_id: str
    tab: str = "post"
    earliest: str = ""
    latest: str = ""
    pages: int | None = None
    tiktok: bool = False
    cookie: str | None = None
    proxy: str | None = None
    mark: str = ""


class WebUIDownloadDetailRequest(BaseModel):
    detail_id: str
    tiktok: bool = False
    cookie: str | None = None
    proxy: str | None = None


class WebUIDownloadMixRequest(BaseModel):
    mix_id: str | None = None
    detail_id: str | None = None
    tiktok: bool = False
    cookie: str | None = None
    proxy: str | None = None


class WebUIBatchLinksRequest(BaseModel):
    text: str = ""
    links: list[str] = []
    folder_name: str = ""
    tiktok: bool = False
    interval_seconds: float = 1.5
    ignore_record: bool = True
    cookie: str | None = None
    proxy: str | None = None


class OpenFolderRequest(BaseModel):
    path: str


class APIServer(TikTok):
    def __init__(
        self,
        parameter: "Parameter",
        database: "Database",
        server_mode: bool = True,
    ):
        super().__init__(
            parameter,
            database,
            server_mode,
        )
        self.server = None
        self._webui_tasks: list[dict] = []

    async def handle_redirect(self, text: str, proxy: str = None) -> str:
        return await self.links.run(
            text,
            "",
            proxy,
        )

    async def handle_redirect_tiktok(self, text: str, proxy: str = None) -> str:
        return await self.links_tiktok.run(
            text,
            "",
            proxy,
        )

    async def run_server(
        self,
        host=SERVER_HOST,
        port=SERVER_PORT,
        log_level="info",
    ):
        self.server = FastAPI(
            debug=VERSION_BETA,
            title="DouK-Downloader",
            version=__VERSION__,
        )
        self.setup_routes()
        config = Config(
            self.server,
            host=host,
            port=port,
            log_level=log_level,
        )
        server = Server(config)
        await server.serve()

    def _create_webui_task(self, kind: str, title: str, coro_factory) -> dict:
        task_info = {
            "id": uuid4().hex[:8],
            "kind": kind,
            "title": title,
            "status": "running",
            "message": "任务已启动，正在采集并下载...",
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "finished_at": None,
        }
        self._webui_tasks.insert(0, task_info)
        if len(self._webui_tasks) > 100:
            self._webui_tasks = self._webui_tasks[:100]

        async def runner():
            try:
                res = await coro_factory()
                task_info["status"] = "completed"
                task_info["message"] = res or "下载任务已完成"
            except Exception as e:
                task_info["status"] = "failed"
                task_info["message"] = f"执行失败: {e}"
            finally:
                task_info["finished_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        create_task(runner())
        return task_info

    def _get_download_root(self) -> Path:
        return Path(self.parameter.root).joinpath(self.parameter.folder_name).resolve()

    @staticmethod
    def _sanitize_folder_name(name: str, fallback: str | None = None) -> str:
        cleaned = re_sub(r'[<>:"/\\|?*\x00-\x1f]', "_", (name or "").strip())
        cleaned = cleaned.replace("..", "_").strip(". ")
        if not cleaned:
            return fallback or f"对标素材_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        return cleaned[:80]

    async def _resolve_detail_id(
        self, text: str, tiktok: bool, proxy: str | None = None
    ) -> tuple[bool, str, str, str]:
        raw = (text or "").strip()
        if not raw:
            return False, "", "EMPTY_INPUT", "输入内容为空"
        if re_fullmatch(r"\d{15,22}", raw):
            return True, raw, "OK", "解析成功"
        extractor = self.links_tiktok if tiktok else self.links
        try:
            local_ids = extractor.detail(raw)
            if local_ids:
                return True, local_ids[0], "OK", "解析成功"
            short_hosts = (
                "v.douyin.com",
                "vm.tiktok.com",
                "vt.tiktok.com",
                "t.tiktok.com",
                "iesdouyin.com/share",
            )
            if not any(h in raw for h in short_hosts):
                return (
                    False,
                    "",
                    "INVALID_LINK_FORMAT",
                    "未识别到有效链接，请检查链接格式或平台选择是否正确",
                )
            ids = await wait_for(extractor.run(raw, "detail", proxy), timeout=8)
            if ids:
                return True, ids[0], "OK", "解析成功"
            return (
                False,
                "",
                "INVALID_LINK_FORMAT",
                "未识别到有效链接，请检查链接格式或平台选择是否正确",
            )
        except AsyncTimeoutError:
            return (
                False,
                "",
                "SHORT_LINK_TIMEOUT",
                "短链重定向超时，请检查网络或代理后重试",
            )
        except Exception as e:
            return False, "", "PARSE_FAILED", f"链接解析异常: {e}"

    def setup_routes(self):
        @self.server.get(
            "/",
            summary=_("访问 Web UI 控制台"),
            description=_("打开 DouK-Downloader 本地 Web UI 界面"),
            tags=[_("项目")],
        )
        async def index():
            ui_file = ROOT.joinpath("static", "webui", "index.html")
            if ui_file.exists():
                return FileResponse(ui_file)
            raise HTTPException(status_code=404, detail="Web UI 未找到")

        @self.server.post(
            "/webui/parse-link",
            summary=_("解析分享链接或提取 ID"),
            tags=["WebUI"],
        )
        async def webui_parse_link(
            req: ParseLinkRequest, token: str = Depends(token_dependency)
        ):
            text = (req.text or "").strip()
            if not text:
                return JSONResponse(
                    status_code=400,
                    content={
                        "ok": False,
                        "code": "EMPTY_INPUT",
                        "ids": [],
                        "is_mix": None,
                        "message": "输入内容为空",
                    },
                )
            extractor = self.links_tiktok if req.tiktok else self.links
            try:
                # 1. 优先本地正则提取（完整链接毫秒级返回，无需发 HTTP 请求）
                if req.type == "detail":
                    local_ids = extractor.detail(text)
                    if local_ids:
                        return {
                            "ok": True,
                            "code": "OK",
                            "ids": local_ids,
                            "is_mix": None,
                            "message": "解析成功",
                        }
                elif req.type == "user":
                    local_ids = extractor.user(text)
                    if local_ids:
                        return {
                            "ok": True,
                            "code": "OK",
                            "ids": local_ids,
                            "is_mix": None,
                            "message": "解析成功",
                        }
                elif req.type == "mix":
                    is_mix, local_ids = extractor.mix(text)
                    if local_ids:
                        return {
                            "ok": True,
                            "code": "OK",
                            "ids": local_ids,
                            "is_mix": is_mix,
                            "message": "解析成功",
                        }

                # 2. 仅短链（v.douyin.com / vm.tiktok.com 等）才请求网络跟随重定向，并限制 8 秒超时
                short_hosts = ("v.douyin.com", "vm.tiktok.com", "vt.tiktok.com", "t.tiktok.com", "iesdouyin.com/share")
                if not any(h in text for h in short_hosts):
                    return JSONResponse(
                        status_code=422,
                        content={
                            "ok": False,
                            "code": "INVALID_LINK_FORMAT",
                            "ids": [],
                            "is_mix": None,
                            "message": "未识别到有效链接，请检查链接格式或平台选择是否正确",
                        },
                    )

                if req.type == "mix":
                    is_mix, ids = await wait_for(extractor.run(text, "mix", req.proxy), timeout=8)
                    if ids:
                        return {
                            "ok": True,
                            "code": "OK",
                            "ids": ids,
                            "is_mix": is_mix,
                            "message": "解析成功",
                        }
                    return JSONResponse(
                        status_code=422,
                        content={
                            "ok": False,
                            "code": "INVALID_LINK_FORMAT",
                            "ids": [],
                            "is_mix": None,
                            "message": "未识别到有效的合集或作品链接",
                        },
                    )
                ids = await wait_for(extractor.run(text, req.type, req.proxy), timeout=8)
                if ids:
                    return {
                        "ok": True,
                        "code": "OK",
                        "ids": ids,
                        "is_mix": None,
                        "message": "解析成功",
                    }
                return JSONResponse(
                    status_code=422,
                    content={
                        "ok": False,
                        "code": "INVALID_LINK_FORMAT",
                        "ids": [],
                        "is_mix": None,
                        "message": "未识别到有效链接，请检查链接格式或平台选择是否正确",
                    },
                )
            except AsyncTimeoutError:
                return JSONResponse(
                    status_code=504,
                    content={
                        "ok": False,
                        "code": "SHORT_LINK_TIMEOUT",
                        "ids": [],
                        "is_mix": None,
                        "message": "短链重定向超时，请检查网络或代理后重试",
                    },
                )
            except Exception as e:
                return JSONResponse(
                    status_code=502,
                    content={
                        "ok": False,
                        "code": "PARSE_FAILED",
                        "ids": [],
                        "is_mix": None,
                        "message": f"链接解析异常: {e}",
                    },
                )

        @self.server.post(
            "/webui/download/account",
            summary=_("后台批量下载指定账号作品到本地"),
            tags=["WebUI"],
        )
        async def webui_download_account(
            req: WebUIDownloadAccountRequest, token: str = Depends(token_dependency)
        ):
            async def job():
                await self.deal_account_detail(
                    0,
                    req.sec_user_id,
                    mark=req.mark,
                    tab=req.tab,
                    earliest=req.earliest,
                    latest=req.latest,
                    pages=req.pages,
                    api=False,
                    source=False,
                    cookie=req.cookie,
                    proxy=req.proxy,
                    tiktok=req.tiktok,
                )
                return f"账号 {req.mark or req.sec_user_id[:16]} 作品批量下载流程已完成"

            task = self._create_webui_task(
                "account",
                f"{'TikTok' if req.tiktok else '抖音'}账号: {req.mark or req.sec_user_id[:20]}",
                job,
            )
            return {"ok": True, "task": task}

        @self.server.post(
            "/webui/download/detail",
            summary=_("后台下载单个作品到本地"),
            tags=["WebUI"],
        )
        async def webui_download_detail(
            req: WebUIDownloadDetailRequest, token: str = Depends(token_dependency)
        ):
            async def job():
                root, params, logger = self.record.run(self.parameter)
                async with logger(root, console=self.console, **params) as record:
                    await self._handle_detail(
                        [req.detail_id],
                        req.tiktok,
                        record,
                        api=False,
                        source=False,
                        cookie=req.cookie,
                        proxy=req.proxy,
                    )
                return f"作品 {req.detail_id} 下载流程已完成"

            task = self._create_webui_task(
                "detail",
                f"{'TikTok' if req.tiktok else '抖音'}作品: {req.detail_id}",
                job,
            )
            return {"ok": True, "task": task}

        @self.server.post(
            "/webui/download/mix",
            summary=_("后台批量下载合集作品到本地"),
            tags=["WebUI"],
        )
        async def webui_download_mix(
            req: WebUIDownloadMixRequest, token: str = Depends(token_dependency)
        ):
            is_mix, id_ = self.generate_mix_params(req.mix_id, req.detail_id)
            if not isinstance(is_mix, bool):
                raise HTTPException(status_code=400, detail="请提供 mix_id 或 detail_id")

            async def job():
                await self.deal_mix_detail(
                    is_mix,
                    id_,
                    api=False,
                    source=False,
                    cookie=req.cookie,
                    proxy=req.proxy,
                    tiktok=req.tiktok,
                )
                return f"合集 {id_} 下载流程已完成"

            task = self._create_webui_task(
                "mix",
                f"{'TikTok' if req.tiktok else '抖音'}合集: {id_}",
                job,
            )
            return {"ok": True, "task": task}

        @self.server.post(
            "/webui/download/batch-links",
            summary=_("逐条抓取多个作品链接到独立对标文件夹"),
            tags=["WebUI"],
        )
        async def webui_download_batch_links(
            req: WebUIBatchLinksRequest, token: str = Depends(token_dependency)
        ):
            source_lines = req.links if req.links else (req.text or "").splitlines()
            raw_lines = [line.strip() for line in source_lines if line and line.strip()]
            if not raw_lines:
                return JSONResponse(
                    status_code=400,
                    content={
                        "ok": False,
                        "code": "EMPTY_INPUT",
                        "message": "请至少输入一条作品链接或作品 ID",
                    },
                )

            safe_name = self._sanitize_folder_name(req.folder_name)
            base_root = self._get_download_root()
            base_root.mkdir(parents=True, exist_ok=True)
            target_folder = base_root.joinpath(safe_name)
            target_folder.mkdir(parents=True, exist_ok=True)

            total = len(raw_lines)
            task_info = {
                "id": uuid4().hex[:8],
                "kind": "batch_links",
                "title": f"对标批量抓取: {safe_name} ({total}条)",
                "status": "running",
                "message": f"正在逐条抓取 (0/{total})...",
                "folder_name": safe_name,
                "folder_path": str(target_folder),
                "progress": {"current": 0, "total": total, "success": 0, "failed": 0},
                "items": [
                    {
                        "index": i + 1,
                        "raw": line,
                        "detail_id": "",
                        "author": "",
                        "title": "",
                        "status": "pending",
                        "code": "",
                        "message": "等待处理",
                    }
                    for i, line in enumerate(raw_lines)
                ],
                "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "finished_at": None,
            }
            self._webui_tasks.insert(0, task_info)
            if len(self._webui_tasks) > 100:
                self._webui_tasks = self._webui_tasks[:100]

            async def runner():
                try:
                    root, params, logger = self.record.run(self.parameter)
                    async with logger(root, console=self.console, **params) as record:
                        for idx, item_state in enumerate(task_info["items"]):
                            item_state["status"] = "running"
                            item_state["message"] = "正在解析链接..."
                            task_info["message"] = f"正在处理第 {idx + 1}/{total} 条..."
                            try:
                                ok, detail_id, code, msg = await self._resolve_detail_id(
                                    item_state["raw"], req.tiktok, req.proxy
                                )
                                if not ok:
                                    item_state["status"] = "failed"
                                    item_state["code"] = code
                                    item_state["message"] = msg
                                    task_info["progress"]["failed"] += 1
                                else:
                                    item_state["detail_id"] = detail_id
                                    item_state["message"] = "正在获取作品详情..."
                                    detail_list = await self._handle_detail(
                                        [detail_id],
                                        req.tiktok,
                                        record,
                                        api=True,
                                        source=False,
                                        cookie=req.cookie,
                                        proxy=req.proxy,
                                    )
                                    if not detail_list or not detail_list[0]:
                                        item_state["status"] = "failed"
                                        item_state["code"] = "DETAIL_FETCH_FAILED"
                                        item_state["message"] = "获取作品详情失败（可能作品不存在或 Cookie 已失效）"
                                        task_info["progress"]["failed"] += 1
                                    else:
                                        work = detail_list[0]
                                        item_state["author"] = work.get("nickname") or ""
                                        item_state["title"] = (work.get("desc") or "").replace("\n", " ")[:60]
                                        if not work.get("downloads"):
                                            item_state["status"] = "failed"
                                            item_state["code"] = "NO_DOWNLOAD_URL"
                                            item_state["message"] = "未提取到作品下载地址"
                                            task_info["progress"]["failed"] += 1
                                        else:
                                            item_state["message"] = "正在下载文件..."
                                            await self.downloader.batch_processing(
                                                [work],
                                                target_folder,
                                                ignore_record=req.ignore_record,
                                                tiktok=req.tiktok,
                                            )
                                            item_state["status"] = "completed"
                                            item_state["code"] = "OK"
                                            item_state["message"] = "下载完成"
                                            task_info["progress"]["success"] += 1
                            except Exception as e:
                                item_state["status"] = "failed"
                                item_state["code"] = "DOWNLOAD_ERROR"
                                item_state["message"] = f"处理异常: {e}"
                                task_info["progress"]["failed"] += 1
                            finally:
                                task_info["progress"]["current"] = idx + 1

                            if idx < total - 1:
                                delay = max(0.2, min(float(req.interval_seconds), 30.0))
                                await async_sleep(delay)

                    finished_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    succ = task_info["progress"]["success"]
                    fail = task_info["progress"]["failed"]
                    manifest_lines = [
                        f"对标文件夹: {safe_name}",
                        f"保存路径: {target_folder}",
                        f"开始时间: {task_info['created_at']}",
                        f"完成时间: {finished_time}",
                        f"统计: 共 {total} 条 | 成功 {succ} 条 | 失败 {fail} 条",
                        "-" * 60,
                    ]
                    for it in task_info["items"]:
                        manifest_lines.append(
                            f"[{it['index']}] 状态={it['status']} | 错误码={it['code'] or '-'} | "
                            f"作者={it['author'] or '-'} | ID={it['detail_id'] or '-'} | "
                            f"文案={it['title'] or '-'} | 说明={it['message']} | 原输入={it['raw']}"
                        )
                    target_folder.joinpath("对标清单.txt").write_text(
                        "\n".join(manifest_lines), encoding="utf-8"
                    )

                    if succ == 0 and fail > 0:
                        task_info["status"] = "failed"
                    else:
                        task_info["status"] = "completed"
                    task_info["message"] = (
                        f"批量抓取完成：成功 {succ} 条，失败 {fail} 条，已保存至 {safe_name}"
                    )
                except Exception as e:
                    task_info["status"] = "failed"
                    task_info["message"] = f"任务执行异常: {e}"
                finally:
                    task_info["finished_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            create_task(runner())
            return {"ok": True, "code": "OK", "task": task_info}

        @self.server.get(
            "/webui/tasks",
            summary=_("查看后台下载任务列表"),
            tags=["WebUI"],
        )
        async def webui_tasks(token: str = Depends(token_dependency)):
            return {
                "tasks": self._webui_tasks,
                "download_dir": str(self._get_download_root()),
            }

        @self.server.get(
            "/webui/tasks/{task_id}",
            summary=_("查看单个后台任务详细进度"),
            tags=["WebUI"],
        )
        async def webui_task_detail(
            task_id: str, token: str = Depends(token_dependency)
        ):
            for task in self._webui_tasks:
                if task.get("id") == task_id:
                    return {"ok": True, "task": task}
            raise HTTPException(status_code=404, detail="任务不存在")

        @self.server.post(
            "/webui/open-folder",
            summary=_("在本地资源管理器中打开指定下载文件夹"),
            tags=["WebUI"],
        )
        async def webui_open_folder(
            req: OpenFolderRequest, token: str = Depends(token_dependency)
        ):
            base = self._get_download_root().resolve()
            target = Path(req.path).resolve()
            try:
                target.relative_to(base)
            except ValueError:
                raise HTTPException(status_code=403, detail="无权打开下载目录之外的路径")
            if not target.is_dir():
                raise HTTPException(status_code=404, detail="文件夹不存在")
            Popen(["explorer", str(target)])
            return {"ok": True, "message": "已在资源管理器中打开文件夹"}

        @self.server.get(
            "/webui/files",
            summary=_("查看本地已下载文件列表"),
            tags=["WebUI"],
        )
        async def webui_files(token: str = Depends(token_dependency)):
            base = self._get_download_root()
            items = []
            if base.exists():
                for p in base.rglob("*"):
                    if p.is_file() and p.suffix.lower() in {
                        ".mp4", ".webm", ".mkv", ".mp3", ".m4a", ".jpg", ".jpeg", ".png", ".webp", ".txt"
                    }:
                        stat = p.stat()
                        rel = p.relative_to(base).as_posix()
                        items.append(
                            {
                                "name": p.name,
                                "rel_path": rel,
                                "folder": p.parent.relative_to(base).as_posix() if p.parent != base else "",
                                "size": stat.st_size,
                                "mtime": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                                "ext": p.suffix.lower(),
                            }
                        )
            items.sort(key=lambda x: x["mtime"], reverse=True)
            return {"download_dir": str(base), "files": items[:300]}

        @self.server.get(
            "/webui/file",
            summary=_("预览或下载本地已保存文件"),
            tags=["WebUI"],
        )
        async def webui_get_file(
            path: str = Query(...),
            download: bool = Query(False),
            token: str = Depends(token_dependency),
        ):
            base = self._get_download_root()
            target = (base / path).resolve()
            if not str(target).startswith(str(base)) or not target.is_file():
                raise HTTPException(status_code=404, detail="文件不存在")
            if download:
                return FileResponse(target, filename=target.name)
            return FileResponse(target)

        @self.server.get(
            "/token",
            summary=_("测试令牌有效性"),
            description=_(
                dedent("""
                项目默认无需令牌；公开部署时，建议设置令牌以防止恶意请求！
                
                令牌设置位置：`src/custom/function.py` - `is_valid_token()`
                """)
            ),
            tags=[_("项目")],
            response_model=DataResponse,
        )
        async def handle_test(token: str = Depends(token_dependency)):
            return DataResponse(
                message=_("验证成功！"),
                data=None,
                params=None,
            )

        @self.server.post(
            "/settings",
            summary=_("更新项目全局配置"),
            description=_(
                dedent("""
                更新项目配置文件 settings.json
                
                仅需传入需要更新的配置参数
                
                返回更新后的全部配置参数
                """)
            ),
            tags=[_("配置")],
            response_model=Settings,
        )
        async def handle_settings(
            extract: Settings, token: str = Depends(token_dependency)
        ):
            await self.parameter.set_settings_data(extract.model_dump())
            # Refresh client & header references after set_proxy recreates AsyncSession
            self.links.requester.client = self.parameter.client
            self.links.requester.headers = self.parameter.headers
            self.links_tiktok.requester.client = self.parameter.client_tiktok
            self.links_tiktok.requester.headers = self.parameter.headers_tiktok
            self.downloader.client = self.parameter.client
            self.downloader.client_tiktok = self.parameter.client_tiktok
            self.downloader.headers = self.parameter.headers_download
            self.downloader.headers_tiktok = self.parameter.headers_download_tiktok
            saved = self.parameter.get_settings_data()
            self.parameter.settings.update(saved)
            return Settings(**saved)

        @self.server.get(
            "/settings",
            summary=_("获取项目全局配置"),
            description=_("返回项目全部配置参数"),
            tags=[_("配置")],
            response_model=Settings,
        )
        async def get_settings(token: str = Depends(token_dependency)):
            return Settings(**self.parameter.get_settings_data())

        @self.server.post(
            "/douyin/share",
            summary=_("获取分享链接重定向的完整链接"),
            description=_(
                dedent("""
                **参数**:
                
                - **text**: 包含分享链接的字符串；必需参数
                - **proxy**: 代理；可选参数
                """)
            ),
            tags=[_("抖音")],
            response_model=UrlResponse,
        )
        async def handle_share(
            extract: ShortUrl, token: str = Depends(token_dependency)
        ):
            if url := await self.handle_redirect(extract.text, extract.proxy):
                return UrlResponse(
                    message=_("请求链接成功！"),
                    url=url,
                    params=extract.model_dump(),
                )
            return UrlResponse(
                message=_("请求链接失败！"),
                url=None,
                params=extract.model_dump(),
            )

        @self.server.post(
            "/douyin/detail",
            summary=_("获取单个作品数据"),
            description=_(
                dedent("""
                **参数**:
                
                - **cookie**: 抖音 Cookie；可选参数
                - **proxy**: 代理；可选参数
                - **source**: 是否返回原始响应数据；可选参数，默认值：False
                - **detail_id**: 抖音作品 ID；必需参数
                """)
            ),
            tags=[_("抖音")],
            response_model=DataResponse,
        )
        async def handle_detail(
            extract: Detail, token: str = Depends(token_dependency)
        ):
            return await self.handle_detail(extract, False)

        @self.server.post(
            "/douyin/account",
            summary=_("获取账号作品数据"),
            description=_(
                dedent("""
                **参数**:
                
                - **cookie**: 抖音 Cookie；可选参数
                - **proxy**: 代理；可选参数
                - **source**: 是否返回原始响应数据；可选参数，默认值：False
                - **sec_user_id**: 抖音账号 sec_uid；必需参数
                - **tab**: 账号页面类型；可选参数，默认值：`post`
                - **earliest**: 作品最早发布日期；可选参数
                - **latest**: 作品最晚发布日期；可选参数
                - **pages**: 最大请求次数，仅对请求账号喜欢页数据有效；可选参数
                - **cursor**: 可选参数
                - **count**: 可选参数
                """)
            ),
            tags=[_("抖音")],
            response_model=DataResponse,
        )
        async def handle_account(
            extract: Account, token: str = Depends(token_dependency)
        ):
            return await self.handle_account(extract, False)

        @self.server.post(
            "/douyin/mix",
            summary=_("获取合集作品数据"),
            description=_(
                dedent("""
                **参数**:
                
                - **cookie**: 抖音 Cookie；可选参数
                - **proxy**: 代理；可选参数
                - **source**: 是否返回原始响应数据；可选参数，默认值：False
                - **mix_id**: 抖音合集 ID
                - **detail_id**: 属于合集的抖音作品 ID
                - **cursor**: 可选参数
                - **count**: 可选参数
                
                **`mix_id` 和 `detail_id` 二选一，只需传入其中之一即可**
                """)
            ),
            tags=[_("抖音")],
            response_model=DataResponse,
        )
        async def handle_mix(extract: Mix, token: str = Depends(token_dependency)):
            is_mix, id_ = self.generate_mix_params(
                extract.mix_id,
                extract.detail_id,
            )
            if not isinstance(is_mix, bool):
                return DataResponse(
                    message=_("参数错误！"),
                    data=None,
                    params=extract.model_dump(),
                )
            if data := await self.deal_mix_detail(
                is_mix,
                id_,
                api=True,
                source=extract.source,
                cookie=extract.cookie,
                proxy=extract.proxy,
                cursor=extract.cursor,
                count=extract.count,
            ):
                return self.success_response(extract, data)
            return self.failed_response(extract)

        @self.server.post(
            "/douyin/live",
            summary=_("获取直播数据"),
            description=_(
                dedent("""
                **参数**:
                
                - **cookie**: 抖音 Cookie；可选参数
                - **proxy**: 代理；可选参数
                - **source**: 是否返回原始响应数据；可选参数，默认值：False
                - **web_rid**: 抖音直播 web_rid
                """)
            ),
            tags=[_("抖音")],
            response_model=DataResponse,
        )
        async def handle_live(extract: Live, token: str = Depends(token_dependency)):
            # if self.check_live_params(
            #     extract.web_rid,
            #     extract.room_id,
            #     extract.sec_user_id,
            # ):
            #     if data := await self.handle_live(
            #         extract,
            #     ):
            #         return self.success_response(extract, data[0])
            #     return self.failed_response(extract)
            # return DataResponse(
            #     message=_("参数错误！"),
            #     data=None,
            #     params=extract.model_dump(),
            # )
            if data := await self.handle_live(
                extract,
            ):
                return self.success_response(extract, data[0])
            return self.failed_response(extract)

        @self.server.post(
            "/douyin/comment",
            summary=_("获取作品评论数据"),
            description=_(
                dedent("""
                **参数**:
                
                - **cookie**: 抖音 Cookie；可选参数
                - **proxy**: 代理；可选参数
                - **source**: 是否返回原始响应数据；可选参数，默认值：False
                - **detail_id**: 抖音作品 ID；必需参数
                - **pages**: 最大请求次数；可选参数
                - **cursor**: 可选参数
                - **count**: 可选参数
                - **count_reply**: 可选参数
                - **reply**: 可选参数，默认值：False
                """)
            ),
            tags=[_("抖音")],
            response_model=DataResponse,
        )
        async def handle_comment(
            extract: Comment, token: str = Depends(token_dependency)
        ):
            if data := await self.comment_handle_single(
                extract.detail_id,
                cookie=extract.cookie,
                proxy=extract.proxy,
                source=extract.source,
                pages=extract.pages,
                cursor=extract.cursor,
                count=extract.count,
                count_reply=extract.count_reply,
                reply=extract.reply,
            ):
                return self.success_response(extract, data)
            return self.failed_response(extract)

        @self.server.post(
            "/douyin/reply",
            summary=_("获取评论回复数据"),
            description=_(
                dedent("""
                **参数**:
                
                - **cookie**: 抖音 Cookie；可选参数
                - **proxy**: 代理；可选参数
                - **source**: 是否返回原始响应数据；可选参数，默认值：False
                - **detail_id**: 抖音作品 ID；必需参数
                - **comment_id**: 评论 ID；必需参数
                - **pages**: 最大请求次数；可选参数
                - **cursor**: 可选参数
                - **count**: 可选参数
                """)
            ),
            tags=[_("抖音")],
            response_model=DataResponse,
        )
        async def handle_reply(extract: Reply, token: str = Depends(token_dependency)):
            if data := await self.reply_handle(
                extract.detail_id,
                extract.comment_id,
                cookie=extract.cookie,
                proxy=extract.proxy,
                pages=extract.pages,
                cursor=extract.cursor,
                count=extract.count,
                source=extract.source,
            ):
                return self.success_response(extract, data)
            return self.failed_response(extract)

        @self.server.post(
            "/douyin/search/general",
            summary=_("获取综合搜索数据"),
            description=_(
                dedent("""
                **参数**:
                
                - **cookie**: 抖音 Cookie；可选参数
                - **proxy**: 代理；可选参数
                - **source**: 是否返回原始响应数据；可选参数，默认值：False
                - **keyword**: 关键词；必需参数
                - **offset**: 起始页码；可选参数
                - **count**: 数据数量；可选参数
                - **pages**: 总页数；可选参数
                - **sort_type**: 排序依据；可选参数
                - **publish_time**: 发布时间；可选参数
                - **duration**: 视频时长；可选参数
                - **search_range**: 搜索范围；可选参数
                - **content_type**: 内容形式；可选参数
                
                **部分参数传入规则请查阅文档**: [参数含义](https://github.com/JoeanAmier/TikTokDownloader/wiki/Documentation#%E9%87%87%E9%9B%86%E6%90%9C%E7%B4%A2%E7%BB%93%E6%9E%9C%E6%95%B0%E6%8D%AE%E6%8A%96%E9%9F%B3)
                """)
            ),
            tags=[_("抖音")],
            response_model=DataResponse,
        )
        async def handle_search_general(
            extract: GeneralSearch, token: str = Depends(token_dependency)
        ):
            return await self.handle_search(extract)

        @self.server.post(
            "/douyin/search/video",
            summary=_("获取视频搜索数据"),
            description=_(
                dedent("""
                **参数**:
                
                - **cookie**: 抖音 Cookie；可选参数
                - **proxy**: 代理；可选参数
                - **source**: 是否返回原始响应数据；可选参数，默认值：False
                - **keyword**: 关键词；必需参数
                - **offset**: 起始页码；可选参数
                - **count**: 数据数量；可选参数
                - **pages**: 总页数；可选参数
                - **sort_type**: 排序依据；可选参数
                - **publish_time**: 发布时间；可选参数
                - **duration**: 视频时长；可选参数
                - **search_range**: 搜索范围；可选参数
                
                **部分参数传入规则请查阅文档**: [参数含义](https://github.com/JoeanAmier/TikTokDownloader/wiki/Documentation#%E9%87%87%E9%9B%86%E6%90%9C%E7%B4%A2%E7%BB%93%E6%9E%9C%E6%95%B0%E6%8D%AE%E6%8A%96%E9%9F%B3)
                """)
            ),
            tags=[_("抖音")],
            response_model=DataResponse,
        )
        async def handle_search_video(
            extract: VideoSearch, token: str = Depends(token_dependency)
        ):
            return await self.handle_search(extract)

        @self.server.post(
            "/douyin/search/user",
            summary=_("获取用户搜索数据"),
            description=_(
                dedent("""
                **参数**:
                
                - **cookie**: 抖音 Cookie；可选参数
                - **proxy**: 代理；可选参数
                - **source**: 是否返回原始响应数据；可选参数，默认值：False
                - **keyword**: 关键词；必需参数
                - **offset**: 起始页码；可选参数
                - **count**: 数据数量；可选参数
                - **pages**: 总页数；可选参数
                - **douyin_user_fans**: 粉丝数量；可选参数
                - **douyin_user_type**: 用户类型；可选参数
                
                **部分参数传入规则请查阅文档**: [参数含义](https://github.com/JoeanAmier/TikTokDownloader/wiki/Documentation#%E9%87%87%E9%9B%86%E6%90%9C%E7%B4%A2%E7%BB%93%E6%9E%9C%E6%95%B0%E6%8D%AE%E6%8A%96%E9%9F%B3)
                """)
            ),
            tags=[_("抖音")],
            response_model=DataResponse,
        )
        async def handle_search_user(
            extract: UserSearch, token: str = Depends(token_dependency)
        ):
            return await self.handle_search(extract)

        @self.server.post(
            "/douyin/search/live",
            summary=_("获取直播搜索数据"),
            description=_(
                dedent("""
                **参数**:
                
                - **cookie**: 抖音 Cookie；可选参数
                - **proxy**: 代理；可选参数
                - **source**: 是否返回原始响应数据；可选参数，默认值：False
                - **keyword**: 关键词；必需参数
                - **offset**: 起始页码；可选参数
                - **count**: 数据数量；可选参数
                - **pages**: 总页数；可选参数
                """)
            ),
            tags=[_("抖音")],
            response_model=DataResponse,
        )
        async def handle_search_live(
            extract: LiveSearch, token: str = Depends(token_dependency)
        ):
            return await self.handle_search(extract)

        @self.server.post(
            "/tiktok/share",
            summary=_("获取分享链接重定向的完整链接"),
            description=_(
                dedent("""
            **参数**:

            - **text**: 包含分享链接的字符串；必需参数
            - **proxy**: 代理；可选参数
            """)
            ),
            tags=["TikTok"],
            response_model=UrlResponse,
        )
        async def handle_share_tiktok(
            extract: ShortUrl, token: str = Depends(token_dependency)
        ):
            if url := await self.handle_redirect_tiktok(extract.text, extract.proxy):
                return UrlResponse(
                    message=_("请求链接成功！"),
                    url=url,
                    params=extract.model_dump(),
                )
            return UrlResponse(
                message=_("请求链接失败！"),
                url=None,
                params=extract.model_dump(),
            )

        @self.server.post(
            "/tiktok/detail",
            summary=_("获取单个作品数据"),
            description=_(
                dedent("""
                **参数**:

                - **cookie**: TikTok Cookie；可选参数
                - **proxy**: 代理；可选参数
                - **source**: 是否返回原始响应数据；可选参数，默认值：False
                - **detail_id**: TikTok 作品 ID；必需参数
                """)
            ),
            tags=["TikTok"],
            response_model=DataResponse,
        )
        async def handle_detail_tiktok(
            extract: DetailTikTok, token: str = Depends(token_dependency)
        ):
            return await self.handle_detail(extract, True)

        @self.server.post(
            "/tiktok/account",
            summary=_("获取账号作品数据"),
            description=_(
                dedent("""
                **参数**:

                - **cookie**: TikTok Cookie；可选参数
                - **proxy**: 代理；可选参数
                - **source**: 是否返回原始响应数据；可选参数，默认值：False
                - **sec_user_id**: TikTok 账号 secUid；必需参数
                - **tab**: 账号页面类型；可选参数，默认值：`post`
                - **earliest**: 作品最早发布日期；可选参数
                - **latest**: 作品最晚发布日期；可选参数
                - **pages**: 最大请求次数，仅对请求账号喜欢页数据有效；可选参数
                - **cursor**: 可选参数
                - **count**: 可选参数
                """)
            ),
            tags=["TikTok"],
            response_model=DataResponse,
        )
        async def handle_account_tiktok(
            extract: AccountTiktok, token: str = Depends(token_dependency)
        ):
            return await self.handle_account(extract, True)

        @self.server.post(
            "/tiktok/mix",
            summary=_("获取合辑作品数据"),
            description=_(
                dedent("""
                **参数**:

                - **cookie**: TikTok Cookie；可选参数
                - **proxy**: 代理；可选参数
                - **source**: 是否返回原始响应数据；可选参数，默认值：False
                - **mix_id**: TikTok 合集 ID；必需参数
                - **cursor**: 可选参数
                - **count**: 可选参数
                """)
            ),
            tags=["TikTok"],
            response_model=DataResponse,
        )
        async def handle_mix_tiktok(
            extract: MixTikTok, token: str = Depends(token_dependency)
        ):
            if data := await self.deal_mix_detail(
                True,
                extract.mix_id,
                api=True,
                source=extract.source,
                cookie=extract.cookie,
                proxy=extract.proxy,
                cursor=extract.cursor,
                count=extract.count,
            ):
                return self.success_response(extract, data)
            return self.failed_response(extract)

        @self.server.post(
            "/tiktok/live",
            summary=_("获取直播数据"),
            description=_(
                dedent("""
                **参数**:

                - **cookie**: TikTok Cookie；可选参数
                - **proxy**: 代理；可选参数
                - **source**: 是否返回原始响应数据；可选参数，默认值：False
                - **room_id**: TikTok 直播 room_id；必需参数
                """)
            ),
            tags=["TikTok"],
            response_model=DataResponse,
        )
        async def handle_live_tiktok(
            extract: Live, token: str = Depends(token_dependency)
        ):
            if data := await self.handle_live(
                extract,
                True,
            ):
                return self.success_response(extract, data[0])
            return self.failed_response(extract)

    async def handle_search(self, extract):
        if isinstance(
            data := await self.deal_search_data(
                extract,
                extract.source,
            ),
            list,
        ):
            return self.success_response(
                extract,
                *(data, None) if any(data) else (None, _("搜索结果为空！")),
            )
        return self.failed_response(extract)

    async def handle_detail(
        self,
        extract: Detail | DetailTikTok,
        tiktok=False,
    ):
        root, params, logger = self.record.run(self.parameter)
        async with logger(root, console=self.console, **params) as record:
            if data := await self._handle_detail(
                [extract.detail_id],
                tiktok,
                record,
                True,
                extract.source,
                extract.cookie,
                extract.proxy,
            ):
                return self.success_response(extract, data[0])
            return self.failed_response(extract)

    async def handle_account(
        self,
        extract: Account | AccountTiktok,
        tiktok=False,
    ):
        if data := await self.deal_account_detail(
            0,
            extract.sec_user_id,
            tab=extract.tab,
            earliest=extract.earliest,
            latest=extract.latest,
            pages=extract.pages,
            api=True,
            source=extract.source,
            cookie=extract.cookie,
            proxy=extract.proxy,
            tiktok=tiktok,
            cursor=extract.cursor,
            count=extract.count,
        ):
            return self.success_response(extract, data)
        return self.failed_response(extract)

    @staticmethod
    def success_response(
        extract,
        data: dict | list[dict],
        message: str = None,
    ):
        return DataResponse(
            message=message or _("获取数据成功！"),
            data=data,
            params=extract.model_dump(),
        )

    @staticmethod
    def failed_response(
        extract,
        message: str = None,
    ):
        return DataResponse(
            message=message or _("获取数据失败！"),
            data=None,
            params=extract.model_dump(),
        )

    @staticmethod
    def generate_mix_params(mix_id: str = None, detail_id: str = None):
        if mix_id:
            return True, mix_id
        return (False, detail_id) if detail_id else (None, None)

    @staticmethod
    def check_live_params(
        web_rid: str = None,
        room_id: str = None,
        sec_user_id: str = None,
    ) -> bool:
        return bool(web_rid or room_id and sec_user_id)

    async def handle_live(self, extract: Live | LiveTikTok, tiktok=False):
        if tiktok:
            data = await self.get_live_data_tiktok(
                extract.room_id,
                extract.cookie,
                extract.proxy,
            )
        else:
            data = await self.get_live_data(
                extract.web_rid,
                # extract.room_id,
                # extract.sec_user_id,
                cookie=extract.cookie,
                proxy=extract.proxy,
            )
        if extract.source:
            return [data]
        return await self.extractor.run(
            [data],
            None,
            "live",
            tiktok=tiktok,
        )
