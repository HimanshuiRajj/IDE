"""Ingestion pipeline: validate -> hash -> duplicate check -> route -> upload -> index (+ recursive ZIP)."""
import asyncio
import logging
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from core.metadata_manager import Metadata
from core.security import ArchiveError, Budget, ZipLimits, extract_entry, validate_archive
from core.telegram_storage import StorageError, TelegramStorage
from utils.helpers import category_for, ext_of, mime_of, sanitize_filename, sha256_file
from utils.validators import check_filename

log = logging.getLogger(__name__)


class Cancelled(Exception):
    pass


class Job:
    def __init__(self, job_id: str, user_id: int, name: str):
        self.id, self.user_id, self.name = job_id, user_id, name
        self.cancel = False


@dataclass
class Totals:
    stored: int = 0
    duplicates: int = 0
    failed: int = 0
    nested_unextracted: int = 0
    folders: set = field(default_factory=set)
    failures: list = field(default_factory=list)

    def fail(self, name: str, reason: str) -> None:
        self.failed += 1
        if len(self.failures) < 15:
            self.failures.append(f"{name[:60]}: {reason}")


class FileManager:
    def __init__(self, meta: Metadata, storage: TelegramStorage, limits: ZipLimits):
        self.meta, self.storage, self.limits = meta, storage, limits
        self._inflight: set[str] = set()

    async def ingest_file(self, path: Path, original_name: str, user_id: int, *, archive_id: str | None = None,
                          folder: str = "", force: bool = False) -> tuple[str, dict | None, str]:
        """Returns (status, record, note); status is stored | duplicate | failed."""
        err = check_filename(original_name)
        if err:
            return "failed", None, err
        size = path.stat().st_size
        if size == 0:
            return "failed", None, "empty file"
        sha = await asyncio.to_thread(sha256_file, path)
        existing = self.meta.find_duplicate(sha)
        if existing and not force:
            return "duplicate", existing, "duplicate"
        if sha in self._inflight and not force:
            return "duplicate", None, "identical file is being processed"
        self._inflight.add(sha)
        try:
            ext = ext_of(original_name)
            category = category_for(ext)
            fid = await self.meta.allocate_id()
            stored_name = f"{fid}_{sanitize_filename(original_name)}"
            where = f"{folder}/" if folder else ""
            caption = f"{fid}\n{where}{original_name}"[:900]
            try:
                ref = await self.storage.upload(path, category, stored_name, caption)
            except StorageError as e:
                return "failed", None, str(e)
            rec = await self.meta.add_file({
                "id": fid, "original_filename": original_name, "stored_filename": stored_name,
                "chat_id": ref["chat_id"], "message_id": ref["message_id"], "file_id": ref["file_id"],
                "extension": ext, "mime": mime_of(original_name), "size": size, "sha256": sha,
                "category": category, "archive_id": archive_id, "folder": folder,
                "uploader": user_id, "status": "stored"})
            return "stored", rec, ""
        finally:
            self._inflight.discard(sha)

    async def ingest_zip(self, zip_path: Path, archive_rec: dict, user_id: int, totals: Totals, job: Job,
                         budget: Budget, tmp_root: Path, progress=None, depth: int = 0) -> None:
        plan = await asyncio.to_thread(validate_archive, zip_path, self.limits)
        for name, reason in plan.skipped:
            totals.fail(name, f"rejected ({reason})")
        with zipfile.ZipFile(zip_path) as zf:
            for info, parts in plan.entries:
                if job.cancel:
                    raise Cancelled()
                fname, folder = parts[-1], "/".join(parts[:-1])
                for i in range(1, len(parts)):
                    totals.folders.add(f"{archive_rec['id']}:{'/'.join(parts[:i])}")
                tmp = None
                try:
                    tmp = await asyncio.to_thread(extract_entry, zf, info, tmp_root, budget,
                                                  self.limits.max_entry_bytes)
                    nested = fname.lower().endswith(".zip") and zipfile.is_zipfile(tmp)
                    status, rec, note = await self.ingest_file(
                        tmp, fname, user_id, archive_id=archive_rec["id"], folder=folder)
                    if status == "stored":
                        totals.stored += 1
                    elif status == "duplicate":
                        totals.duplicates += 1
                    else:
                        totals.fail(fname, note)
                    if nested and status == "stored":
                        if depth + 1 <= self.limits.max_depth:
                            try:
                                await self.ingest_zip(tmp, rec, user_id, totals, job, budget,
                                                      tmp_root, progress, depth + 1)
                            except ArchiveError as e:
                                if e.fatal:
                                    raise
                                totals.fail(fname, str(e))
                        else:
                            totals.nested_unextracted += 1
                except ArchiveError as e:
                    if e.fatal:
                        raise
                    totals.fail(fname, str(e))
                finally:
                    if tmp:
                        tmp.unlink(missing_ok=True)
                if progress:
                    await progress(totals, fname)
