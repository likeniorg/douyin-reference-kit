from asyncio import CancelledError, run

from src.application import TikTokDownloader


async def main():
    async with TikTokDownloader() as downloader:
        try:
            downloader.check_config()
            await downloader.check_settings(False)
            print("DouK-Downloader Web UI 已启动: http://127.0.0.1:5555/")
            print("API 文档地址: http://127.0.0.1:5555/docs")
            await downloader.server()
        except (KeyboardInterrupt, CancelledError):
            return


if __name__ == "__main__":
    run(main())
