from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from core.app_context import app_ctx
from handlers.common import authorized, fmt_record
from utils.helpers import human_size
from utils.validators import parse_date

PAGE = 8


def parse_query(args: list[str]) -> dict:
    q = {"text": [], "ext": None, "cat": None, "archive": None, "after": None, "before": None}
    for tok in args:
        key, _, val = tok.partition(":")
        key = key.lower()
        if val and key in ("ext", "cat", "archive"):
            q[key] = val
        elif val and key in ("after", "before"):
            q[key] = parse_date(val)
        else:
            q["text"].append(tok)
    q["text"] = " ".join(q["text"])
    return q


def _render(results, page: int, header: str):
    total = len(results)
    chunk = results[page * PAGE:(page + 1) * PAGE]
    if not chunk:
        return "No results.", None
    lines = [header, f"({total} found, page {page + 1}/{(total - 1) // PAGE + 1})\n"]
    rows = []
    for i, r in enumerate(chunk, page * PAGE + 1):
        lines.append(f"{i}. {r['original_filename']}\n   ID: {r['id']} · {human_size(r['size'])} · "
                     f"{r['category']} · {r['upload_ts'][:10]}")
        rows.append([InlineKeyboardButton(f"⬇ {r['id']}", callback_data=f"dl:{r['id']}")])
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀ Prev", callback_data=f"sp:{page - 1}"))
    if (page + 1) * PAGE < total:
        nav.append(InlineKeyboardButton("Next ▶", callback_data=f"sp:{page + 1}"))
    if nav:
        rows.append(nav)
    return "\n".join(lines)[:4000], InlineKeyboardMarkup(rows)


def _run(context, args):
    q = parse_query(args)
    context.user_data["search"] = args
    return app_ctx(context).meta.search(q["text"], q["ext"], q["cat"], q["archive"], q["after"], q["before"])


@authorized
async def search(update, context):
    if not context.args:
        return await update.effective_message.reply_text(
            "Usage: /search <text> [ext:pdf] [cat:documents] [archive:H7-FILE-000001] "
            "[after:YYYY-MM-DD] [before:YYYY-MM-DD]")
    text, markup = _render(_run(context, context.args), 0, "SEARCH RESULTS")
    await update.effective_message.reply_text(text, reply_markup=markup)


@authorized
async def list_files(update, context):
    page = int(context.args[0]) - 1 if context.args and context.args[0].isdigit() else 0
    files = sorted(app_ctx(context).meta.live(), key=lambda r: r["upload_ts"], reverse=True)
    text, markup = _render(files, max(page, 0), "STORED FILES")
    await update.effective_message.reply_text(text, reply_markup=markup)


@authorized
async def info(update, context):
    if not context.args:
        return await update.effective_message.reply_text("Usage: /info <ID>")
    r = app_ctx(context).meta.get(context.args[0])
    if not r:
        return await update.effective_message.reply_text("File not found.")
    await update.effective_message.reply_text(
        f"FILE INFO\nID: {r['id']}\nName: {r['original_filename']}\nSize: {human_size(r['size'])}\n"
        f"Type: {r['mime']}\nCategory: {r['category']}\nSHA-256: {r['sha256']}\n"
        f"Archive: {r.get('archive_id') or '-'}\nFolder: {r.get('folder') or '-'}\n"
        f"Uploaded: {r['upload_ts']}\nStatus: {r['status']}")


@authorized
async def archive_info(update, context):
    if not context.args:
        return await update.effective_message.reply_text("Usage: /archive_info <ID>")
    meta = app_ctx(context).meta
    arc = meta.get(context.args[0])
    if not arc:
        return await update.effective_message.reply_text("Archive not found.")
    kids = meta.children(arc["id"])
    lines = [f"ARCHIVE {arc['id']}: {arc['original_filename']}", f"Contains {len(kids)} stored files\n"]
    for r in kids[:40]:
        lines.append(f"- {(r['folder'] + '/') if r['folder'] else ''}{r['original_filename']}  [{r['id']}]")
    if len(kids) > 40:
        lines.append(f"… and {len(kids) - 40} more (use /search archive:{arc['id']})")
    await update.effective_message.reply_text("\n".join(lines)[:4000])


async def on_page(update, context):
    from handlers.common import is_authorized
    q = update.callback_query
    if not is_authorized(context, q.from_user.id):
        return await q.answer("Not authorized.", show_alert=True)
    await q.answer()
    page = int(q.data.split(":")[1])
    args = context.user_data.get("search")
    if args is None:
        results, header = sorted(app_ctx(context).meta.live(), key=lambda r: r["upload_ts"], reverse=True), "STORED FILES"
    else:
        results, header = _run(context, args), "SEARCH RESULTS"
    text, markup = _render(results, page, header)
    await q.edit_message_text(text, reply_markup=markup)
