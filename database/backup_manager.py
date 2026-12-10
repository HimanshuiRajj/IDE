"""Index backups live in a Telegram channel; the newest one is pinned so it can be found after a redeploy."""
import hashlib
import json
import logging
import shutil
from pathlib import Path

import config
from database.json_manager import JsonStore, validate
from utils.helpers import utcnow_iso

log = logging.getLogger(__name__)
KEEP_LOCAL = 5


class BackupManager:
    def __init__(self, bot, store: JsonStore, channel_id):
        self.bot, self.store, self.channel_id = bot, store, channel_id

    async def create(self) -> str:
        if self.channel_id is None:
            raise RuntimeError("BACKUP_CHANNEL_ID is not configured.")
        async with self.store.lock:
            blob = json.dumps(self.store.data, ensure_ascii=False).encode("utf-8")
            n_files = len(self.store.data["files"])
        config.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        stamp = utcnow_iso().replace(":", "").replace("-", "")
        path = config.BACKUP_DIR / f"h7_index_{stamp}.json"
        path.write_bytes(blob)
        sha = hashlib.sha256(blob).hexdigest()
        with open(path, "rb") as f:
            msg = await self.bot.send_document(
                chat_id=self.channel_id, document=f, filename=path.name,
                caption=f"H7 INDEX BACKUP\n{utcnow_iso()}\nrecords: {n_files}\nsha256: {sha[:16]}")
        note = ""
        try:
            await self.bot.pin_chat_message(self.channel_id, msg.message_id, disable_notification=True)
        except Exception as e:  # pin permission missing: backups still exist but restore-on-start won't find them
            note = f" (could not pin: {type(e).__name__}; grant 'Pin messages' to enable auto-restore)"
            log.warning("pin failed: %s", e)
        async with self.store.lock:
            self.store.data["backups"].append({"ts": utcnow_iso(), "message_id": msg.message_id,
                                               "sha256": sha, "records": n_files})
            del self.store.data["backups"][:-50]
            await self.store.commit()
            self.store.dirty = False
        for old in sorted(config.BACKUP_DIR.glob("h7_index_*.json"))[:-KEEP_LOCAL]:
            old.unlink(missing_ok=True)
        return f"Backup saved: {n_files} records{note}"

    async def _restore_file(self, path: Path) -> int:
        data = validate(json.loads(path.read_text(encoding="utf-8")))
        await self.store.replace(data)
        return len(data["files"])

    async def restore_from_pinned(self) -> int:
        if self.channel_id is None:
            raise RuntimeError("BACKUP_CHANNEL_ID is not configured.")
        chat = await self.bot.get_chat(self.channel_id)
        pinned = chat.pinned_message
        if not pinned or not pinned.document:
            raise RuntimeError("No pinned backup found in the backup channel.")
        return await self.restore_from_document(pinned.document)

    async def restore_from_document(self, document) -> int:
        config.TEMP_DIR.mkdir(parents=True, exist_ok=True)
        tmp = config.TEMP_DIR / "restore.json"
        try:
            tg_file = await document.get_file()
            await tg_file.download_to_drive(tmp)
            return await self._restore_file(tmp)
        finally:
            tmp.unlink(missing_ok=True)
