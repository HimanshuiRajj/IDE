"""H7 Telegram Cloud Database: Railway worker, long polling (python bot.py)."""
import asyncio
import logging
import sys

from telegram import Update
from telegram.error import Conflict
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, ContextTypes,
                          MessageHandler, filters)

import config
from core.app_context import AppContext
from core.file_manager import FileManager
from core.metadata_manager import Metadata
from core.security import ZipLimits
from core.telegram_storage import TelegramStorage
from database.backup_manager import BackupManager
from database.json_manager import JsonStore
from handlers import admin, download, extract, search, start, upload
from utils import logger

log = logging.getLogger("h7")


async def _notify(app: Application, text: str) -> None:
    if config.LOG_CHANNEL is not None:
        try:
            await app.bot.send_message(config.LOG_CHANNEL, text[:3500])
        except Exception:
            log.warning("could not write to log channel")


async def post_init(app: Application) -> None:
    for d in (config.TEMP_DIR, config.META_DIR, config.BACKUP_DIR):
        d.mkdir(parents=True, exist_ok=True)
    for leftover in config.TEMP_DIR.iterdir():  # temp from a crashed run
        if leftover.is_dir():
            import shutil
            shutil.rmtree(leftover, ignore_errors=True)
        else:
            leftover.unlink(missing_ok=True)

    store = JsonStore(config.INDEX_PATH)
    had_data = store.load()
    backup = BackupManager(app.bot, store, config.BACKUP_CHANNEL)
    if not had_data and config.BACKUP_CHANNEL is not None:
        try:
            n = await backup.restore_from_pinned()
            log.info("Index restored from pinned backup: %s records", n)
        except Exception as e:
            log.warning("No restore performed (%s). Starting with an empty index.", e)
    meta = Metadata(store)
    meta.reindex()
    interrupted = await meta.interrupt_running()
    storage = TelegramStorage(app.bot, config.CHANNELS)
    limits = ZipLimits(config.MAX_ZIP_DEPTH, config.MAX_ZIP_ENTRIES, config.MAX_ZIP_TOTAL_BYTES,
                       config.MAX_ZIP_ENTRY_BYTES, config.MAX_ZIP_RATIO)
    app.bot_data["h7"] = AppContext(store=store, meta=meta, storage=storage,
                                    fm=FileManager(meta, storage, limits), backup=backup,
                                    sem=asyncio.Semaphore(config.CONCURRENCY))

    async def auto_backup(context: ContextTypes.DEFAULT_TYPE) -> None:
        if store.dirty and config.BACKUP_CHANNEL is not None:
            try:
                await backup.create()
            except Exception:
                log.exception("scheduled backup failed")

    if app.job_queue and config.BACKUP_CHANNEL is not None:
        app.job_queue.run_repeating(auto_backup, interval=config.BACKUP_INTERVAL_MIN * 60, first=120)
    await _notify(app, f"H7 started. Records: {len(meta.data['files'])}. Interrupted jobs: {interrupted}.")


async def post_shutdown(app: Application) -> None:
    h7 = app.bot_data.get("h7")
    if h7 and config.BACKUP_CHANNEL is not None and h7.store.dirty:
        try:
            await h7.backup.create()
        except Exception:
            log.warning("shutdown backup failed")


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    if isinstance(context.error, Conflict):
        log.error("Telegram Conflict: another bot instance is polling with this token (old deploy still stopping?).")
        return
    log.error("Unhandled error: %s", type(context.error).__name__, exc_info=context.error)


def build() -> Application:
    b = (Application.builder().token(config.BOT_TOKEN).concurrent_updates(True)
         .connect_timeout(30).read_timeout(60).write_timeout(180).pool_timeout(30)
         .post_init(post_init).post_shutdown(post_shutdown))
    if config.API_BASE_URL:
        b = b.base_url(config.API_BASE_URL)
    if config.FILE_BASE_URL:
        b = b.base_file_url(config.FILE_BASE_URL)
    app = b.build()
    cmds = {
        "start": start.start, "help": start.help_cmd, "about": start.about, "status": start.status,
        "stats": start.stats, "channels": start.channels, "health": start.health,
        "search": search.search, "list": search.list_files, "info": search.info,
        "archive_info": search.archive_info, "download": download.download,
        "extract": extract.extract, "cancel": extract.cancel, "retry": extract.retry,
        "backup": admin.backup, "restore": admin.restore, "logs": admin.logs, "delete": admin.delete,
        "adduser": admin.add_user, "removeuser": admin.remove_user, "users": admin.users,
    }
    for name, fn in cmds.items():
        app.add_handler(CommandHandler(name, fn))
    app.add_handler(CallbackQueryHandler(download.on_download_button, pattern=r"^dl:"))
    app.add_handler(CallbackQueryHandler(search.on_page, pattern=r"^sp:\d+$"))
    app.add_handler(CallbackQueryHandler(admin.on_delete_button, pattern=r"^del:"))
    app.add_handler(MessageHandler(filters.Document.ALL, upload.on_document))
    app.add_error_handler(on_error)
    return app


def main() -> None:
    logger.setup()
    if not config.BOT_TOKEN or not config.ADMIN_IDS:
        sys.exit("BOT_TOKEN and ADMIN_IDS must be set as environment variables.")
    if config.CHANNELS["other"] is None:
        sys.exit("CHANNEL_ID (master storage channel) must be set.")
    build().run_polling(allowed_updates=["message", "callback_query"], drop_pending_updates=False)


if __name__ == "__main__":
    main()
