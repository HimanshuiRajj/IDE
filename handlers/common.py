import functools
import logging

import config
from core.app_context import app_ctx

log = logging.getLogger(__name__)


def is_admin(uid: int) -> bool:
    return uid in config.ADMIN_IDS


def is_authorized(context, uid: int) -> bool:
    return is_admin(uid) or app_ctx(context).meta.is_user(uid)


async def _deny(update, why: str):
    uid = update.effective_user.id if update.effective_user else "?"
    log.warning("Denied %s for user %s", why, uid)
    if update.callback_query:
        await update.callback_query.answer("Not authorized.", show_alert=True)
    elif update.effective_message:
        await update.effective_message.reply_text("⛔ You are not authorized to use this bot.")


def authorized(fn):
    @functools.wraps(fn)
    async def wrapper(update, context):
        if not update.effective_user or not is_authorized(context, update.effective_user.id):
            return await _deny(update, "authorized-command")
        return await fn(update, context)
    return wrapper


def admin_only(fn):
    @functools.wraps(fn)
    async def wrapper(update, context):
        if not update.effective_user or not is_admin(update.effective_user.id):
            return await _deny(update, "admin-command")
        return await fn(update, context)
    return wrapper


def fmt_record(r: dict) -> str:
    from utils.helpers import human_size
    return (f"{r['original_filename']}\n   ID: {r['id']} · {human_size(r['size'])} · "
            f"{r['category']} · {r['upload_ts'][:10]}")
