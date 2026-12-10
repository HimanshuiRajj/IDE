import logging
import shutil
import tempfile
import time
import uuid
from pathlib import Path

import config
from core.app_context import app_ctx
from core.file_manager import Cancelled, Job, Totals
from core.security import ArchiveError, Budget
from handlers.common import authorized, is_admin
from utils.helpers import ext_of, human_size
from utils.validators import check_filename

log = logging.getLogger(__name__)


def _report(title: str, name: str, t: Totals, status: str, extra: str = "") -> str:
    lines = [f"H7 CLOUD DATABASE\n\n{title}\n", f"File: {name}"]
    if t is not None:
        lines += [f"Files Extracted: {t.stored}", f"Folders Detected: {len(t.folders)}",
                  f"Duplicates: {t.duplicates}", f"Failed: {t.failed}"]
        if t.nested_unextracted:
            lines.append(f"Nested archives not extracted (depth limit): {t.nested_unextracted}")
    lines.append(f"Status: {status}")
    if extra:
        lines.append(extra)
    if t is not None and t.failures:
        lines.append("\nProblems:\n" + "\n".join(f"- {f}" for f in t.failures[:8]))
    return "\n".join(lines)[:4000]


@authorized
async def on_document(update, context):
    a = app_ctx(context)
    msg, user, doc = update.effective_message, update.effective_user, update.effective_message.document
    name = doc.file_name or f"file_{doc.file_unique_id}"
    err = check_filename(name)
    if err:
        return await msg.reply_text(f"❌ {err}")
    if doc.file_size and doc.file_size > config.MAX_UPLOAD_BYTES:
        return await msg.reply_text(
            f"❌ File is {human_size(doc.file_size)}; the current limit is {human_size(config.MAX_UPLOAD_BYTES)}. "
            "Larger files need a self-hosted Bot API server.")
    force = is_admin(user.id) and (msg.caption or "").strip().lower() == "force"

    job = Job(await a.meta.start_job(user.id, name), user.id, name)
    a.register(job)
    status_msg = await msg.reply_text(f"⏳ Queued: {name}")
    tmp_root = None
    outcome, note = "FAILED", ""
    try:
        async with a.sem:
            config.TEMP_DIR.mkdir(parents=True, exist_ok=True)
            tmp_root = Path(tempfile.mkdtemp(dir=config.TEMP_DIR))
            await status_msg.edit_text(f"⬇️ Downloading {name} …")
            src = tmp_root / uuid.uuid4().hex
            await (await doc.get_file()).download_to_drive(src)
            await status_msg.edit_text(f"⚙️ Processing {name} …")
            st, rec, why = await a.fm.ingest_file(src, name, user.id, force=force)
            if st == "duplicate":
                ref = f"{rec['id']} ({rec['original_filename']})" if rec else "another job"
                outcome = "COMPLETED"
                return await status_msg.edit_text(
                    f"H7 CLOUD DATABASE\n\nDuplicate detected\n\nFile: {name}\nAlready stored as: {ref}\n"
                    "Nothing was re-uploaded." + ("" if not is_admin(user.id) else
                                                  "\nAdmin: re-send with caption \"force\" to store anyway."))
            if st == "failed":
                return await status_msg.edit_text(f"❌ Upload failed: {why}")
            totals = Totals()
            if ext_of(name) == "zip":
                last = {"t": 0.0}

                async def progress(t, current):
                    if time.time() - last["t"] > 4:
                        last["t"] = time.time()
                        try:
                            await status_msg.edit_text(f"⚙️ Extracting {name}\nStored: {t.stored} · "
                                                       f"Duplicates: {t.duplicates} · Failed: {t.failed}")
                        except Exception:
                            pass

                limits = a.fm.limits
                budget = Budget(limits.max_total_bytes, limits.max_entries)
                try:
                    await a.fm.ingest_zip(src, rec, user.id, totals, job, budget, tmp_root, progress)
                    outcome = "COMPLETED" if not totals.failed else "PARTIAL"
                except Cancelled:
                    outcome = "CANCELLED"
                except ArchiveError as e:
                    outcome, note = "PARTIAL" if totals.stored > 0 else "FAILED", str(e)
                await status_msg.edit_text(_report("Upload Completed!" if outcome == "COMPLETED"
                                                   else f"Upload {outcome.title()}", name, totals,
                                                   outcome, note))
            else:
                outcome = "COMPLETED"
                await status_msg.edit_text(
                    f"H7 CLOUD DATABASE\n\nUpload Completed Successfully!\n\nFile: {name}\nID: {rec['id']}\n"
                    f"Category: {rec['category']}\nSize: {human_size(rec['size'])}\nStatus: Completed")
    except Exception as e:
        log.exception("upload failed")
        note = type(e).__name__
        try:
            await status_msg.edit_text("❌ Something went wrong while processing this file. "
                                       "It's safe to re-send it: stored duplicates are skipped.")
        except Exception:
            pass
    finally:
        a.unregister(job)
        await a.meta.finish_job(job.id, outcome, note)
        if tmp_root:
            shutil.rmtree(tmp_root, ignore_errors=True)
