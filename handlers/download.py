from core.app_context import app_ctx
from core.telegram_storage import StorageError
from handlers.common import authorized, is_authorized


async def _send(context, chat_id: int, file_id: str) -> str | None:
    a = app_ctx(context)
    rec = a.meta.get(file_id)
    if not rec:
        return "That file is no longer available."
    try:
        await a.storage.copy_to(chat_id, rec)
    except StorageError:
        return "Could not retrieve the file from storage. The admin has been notified."
    return None


@authorized
async def download(update, context):
    if not context.args:
        return await update.effective_message.reply_text("Usage: /download <ID>")
    err = await _send(context, update.effective_chat.id, context.args[0])
    if err:
        await update.effective_message.reply_text(err)


async def on_download_button(update, context):
    q = update.callback_query
    if not is_authorized(context, q.from_user.id):
        return await q.answer("Not authorized.", show_alert=True)
    err = await _send(context, q.message.chat_id, q.data.split(":", 1)[1])
    await q.answer(err or "Sending…")
