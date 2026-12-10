import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from core.app_context import app_ctx
from core.telegram_storage import StorageError
from handlers.common import admin_only, is_admin
from utils import logger

log = logging.getLogger(__name__)


@admin_only
async def backup(update, context):
    msg = await update.effective_message.reply_text("Creating backup…")
    try:
        await msg.edit_text("✅ " + await app_ctx(context).backup.create())
    except Exception as e:
        log.exception("backup failed")
        await msg.edit_text(f"❌ Backup failed: {e if isinstance(e, RuntimeError) else type(e).__name__}")


@admin_only
async def restore(update, context):
    a = app_ctx(context)
    reply = update.effective_message.reply_to_message
    try:
        if reply and reply.document:
            n = await a.backup.restore_from_document(reply.document)
        else:
            n = await a.backup.restore_from_pinned()
        a.meta.reindex()
        await update.effective_message.reply_text(
            f"✅ Index restored: {n} records. The previous index was kept as index.json.pre-restore.")
    except Exception as e:
        log.exception("restore failed")
        why = str(e) if isinstance(e, (RuntimeError, ValueError)) else type(e).__name__
        await update.effective_message.reply_text(f"❌ Restore failed (current index untouched): {why}")


@admin_only
async def logs(update, context):
    await update.effective_message.reply_text(logger.recent(25)[-3900:])


@admin_only
async def add_user(update, context):
    if not context.args or not context.args[0].lstrip("-").isdigit():
        return await update.effective_message.reply_text("Usage: /adduser <telegram_id>")
    ok = await app_ctx(context).meta.add_user(int(context.args[0]))
    await update.effective_message.reply_text("User added." if ok else "User already authorized.")


@admin_only
async def remove_user(update, context):
    if not context.args or not context.args[0].lstrip("-").isdigit():
        return await update.effective_message.reply_text("Usage: /removeuser <telegram_id>")
    ok = await app_ctx(context).meta.remove_user(int(context.args[0]))
    await update.effective_message.reply_text("User removed." if ok else "That user wasn't in the list.")


@admin_only
async def users(update, context):
    import config
    ids = app_ctx(context).meta.data["users"]
    await update.effective_message.reply_text(
        f"Admins: {', '.join(map(str, sorted(config.ADMIN_IDS))) or '-'}\n"
        f"Authorized users: {', '.join(map(str, ids)) or '-'}")


@admin_only
async def delete(update, context):
    if not context.args:
        return await update.effective_message.reply_text("Usage: /delete <ID>")
    rec = app_ctx(context).meta.get(context.args[0])
    if not rec:
        return await update.effective_message.reply_text("File not found.")
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🗑 Yes, delete", callback_data=f"del:y:{rec['id']}"),
                                InlineKeyboardButton("Cancel", callback_data="del:n:-")]])
    await update.effective_message.reply_text(
        f"Delete {rec['original_filename']} ({rec['id']})?\nThis removes the stored copy from the channel.",
        reply_markup=kb)


async def on_delete_button(update, context):
    q = update.callback_query
    if not is_admin(q.from_user.id):
        return await q.answer("Admins only.", show_alert=True)
    await q.answer()
    _, choice, fid = q.data.split(":", 2)
    if choice != "y":
        return await q.edit_message_text("Cancelled.")
    a = app_ctx(context)
    rec = a.meta.get(fid)
    if not rec:
        return await q.edit_message_text("File not found.")
    try:
        await a.storage.delete(rec)   # channel message first; if this fails the record stays
        await a.meta.mark_deleted(fid)
        await q.edit_message_text(f"🗑 Deleted {fid}.")
    except StorageError as e:
        await q.edit_message_text(f"❌ Could not delete from the channel ({e}). Record kept.")
