from core.app_context import app_ctx
from handlers.common import authorized


@authorized
async def extract(update, context):
    await update.effective_message.reply_text(
        "ZIP files are extracted automatically when you send them. Just upload the .zip here.")


@authorized
async def cancel(update, context):
    a = app_ctx(context)
    jobs = a.jobs.get(update.effective_user.id, [])
    for j in jobs:
        j.cancel = True
    await update.effective_message.reply_text(
        f"Cancelling {len(jobs)} job(s)…" if jobs else "You have no running jobs.")


@authorized
async def retry(update, context):
    a = app_ctx(context)
    mine = [j for j in a.meta.data["jobs"].values()
            if j["user"] == update.effective_user.id and j["status"] in ("FAILED", "INTERRUPTED", "PARTIAL")]
    if not mine:
        return await update.effective_message.reply_text("No failed or interrupted jobs.")
    lines = [f"- {j['name']} ({j['status']})" for j in mine[-8:]]
    await update.effective_message.reply_text(
        "To retry, just re-send these files. Anything already stored is skipped as a duplicate, "
        "so only the missing parts are processed:\n" + "\n".join(lines))
