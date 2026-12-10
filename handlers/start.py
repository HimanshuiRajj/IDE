import time

from telegram.error import TelegramError

import config
from core.app_context import app_ctx
from handlers.common import admin_only, authorized, is_admin
from utils.helpers import human_size

HELP = """H7 CLOUD DATABASE

Send me a file to store it. ZIP files are extracted automatically.

/search <text> [ext:pdf] [cat:documents] [archive:ID] [after:YYYY-MM-DD] [before:YYYY-MM-DD]
/list [page]  ·  /info <ID>  ·  /download <ID>
/archive_info <ID>  ·  /cancel  ·  /retry
/status  ·  /stats  ·  /about
Admin: /delete <ID> · /backup · /restore · /logs · /channels · /health
       /adduser <id> · /removeuser <id> · /users
Admins can re-send a duplicate with the caption "force"."""


async def start(update, context):
    uid = update.effective_user.id
    from handlers.common import is_authorized
    if is_authorized(context, uid):
        await update.effective_message.reply_text("H7 CLOUD DATABASE\n\nWelcome! Send a file or use /help.")
    else:
        await update.effective_message.reply_text(
            f"H7 CLOUD DATABASE\n\nThis is a private bot. Your Telegram ID is {uid}; "
            "ask the admin to add you.")


async def help_cmd(update, context):
    await update.effective_message.reply_text(HELP)


async def about(update, context):
    await update.effective_message.reply_text(
        "H7 Telegram Cloud Database v1.1\nFiles live in private Telegram channels; this bot keeps the index.\n"
        "Note: Telegram storage is not guaranteed permanent. Keep copies of important files.")


@authorized
async def status(update, context):
    a = app_ctx(context)
    up = int(time.time() - a.started)
    await update.effective_message.reply_text(
        f"STATUS\nUptime: {up // 3600}h {up % 3600 // 60}m\nActive jobs: {a.active_jobs}\n"
        f"Files indexed: {a.meta.stats()['files']}\nMax upload: {human_size(config.MAX_UPLOAD_BYTES)}")


@authorized
async def stats(update, context):
    s = app_ctx(context).meta.stats()
    cats = "\n".join(f"  {k}: {v}" for k, v in sorted(s["categories"].items())) or "  (none)"
    await update.effective_message.reply_text(
        f"STORAGE STATISTICS\nFiles: {s['files']}\nTotal size: {human_size(s['bytes'])}\n"
        f"Archives: {s['archives']}\nDeleted records: {s['deleted']}\nBy category:\n{cats}")


@admin_only
async def channels(update, context):
    lines = []
    for name, cid in {**config.CHANNELS, "backup": config.BACKUP_CHANNEL, "log": config.LOG_CHANNEL}.items():
        lines.append(f"{name}: {cid if cid is not None else 'not set'}")
    await update.effective_message.reply_text("CHANNELS\n" + "\n".join(lines))


@admin_only
async def health(update, context):
    a = app_ctx(context)
    lines = [f"Index: {len(a.meta.data['files'])} records, dirty={a.store.dirty}"]
    last = a.meta.data["backups"][-1]["ts"] if a.meta.data["backups"] else "never"
    lines.append(f"Last backup: {last}")
    lines.append(f"Active jobs: {a.active_jobs}")
    seen = set()
    for name, cid in {**config.CHANNELS, "backup": config.BACKUP_CHANNEL, "log": config.LOG_CHANNEL}.items():
        if cid is None or cid in seen:
            continue
        seen.add(cid)
        try:
            await context.bot.get_chat(cid)
            lines.append(f"✅ {name} ({cid})")
        except TelegramError as e:
            lines.append(f"❌ {name} ({cid}): {type(e).__name__}")
    await update.effective_message.reply_text("HEALTH\n" + "\n".join(lines))
