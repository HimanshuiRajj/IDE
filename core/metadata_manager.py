"""Metadata operations on top of the JSON store. All mutations hold the store lock (single writer)."""
import uuid

from database.json_manager import JsonStore
from utils.helpers import utcnow_iso


class Metadata:
    def __init__(self, store: JsonStore):
        self.store = store
        self._by_hash: dict[str, str] = {}
        self.reindex()

    @property
    def data(self) -> dict:
        return self.store.data

    def reindex(self) -> None:
        self._by_hash = {r["sha256"]: i for i, r in self.data["files"].items() if not r.get("deleted")}

    # ---- files -------------------------------------------------------------
    async def allocate_id(self) -> str:
        async with self.store.lock:
            self.data["counter"] += 1
            n = self.data["counter"]
            await self.store.commit()
        return f"H7-FILE-{n:06d}"

    async def add_file(self, rec: dict) -> dict:
        async with self.store.lock:
            rec.setdefault("upload_ts", utcnow_iso())
            self.data["files"][rec["id"]] = rec
            self._by_hash[rec["sha256"]] = rec["id"]
            await self.store.commit()
        return rec

    def get(self, file_id: str) -> dict | None:
        rec = self.data["files"].get(file_id.upper())
        return None if rec is None or rec.get("deleted") else rec

    def find_duplicate(self, sha: str) -> dict | None:
        fid = self._by_hash.get(sha)
        return self.get(fid) if fid else None

    async def mark_deleted(self, file_id: str) -> None:
        async with self.store.lock:
            rec = self.data["files"][file_id]
            rec["deleted"] = True
            rec["deleted_ts"] = utcnow_iso()
            rec["status"] = "deleted"
            if self._by_hash.get(rec["sha256"]) == file_id:
                del self._by_hash[rec["sha256"]]
            await self.store.commit()

    def live(self):
        return [r for r in self.data["files"].values() if not r.get("deleted")]

    def children(self, archive_id: str):
        return sorted((r for r in self.live() if r.get("archive_id") == archive_id.upper()),
                      key=lambda r: (r.get("folder", ""), r["original_filename"]))

    def search(self, text: str = "", ext: str | None = None, cat: str | None = None,
               archive: str | None = None, after: str | None = None, before: str | None = None):
        t = text.strip().lower()
        as_id = None
        if t:
            as_id = f"H7-FILE-{int(t):06d}" if t.isdigit() else t.upper()
        out = []
        for r in self.live():
            name = r["original_filename"].lower()
            if t and not (r["id"] == as_id or t in name):
                continue
            if ext and r["extension"] != ext.lower().lstrip("."):
                continue
            if cat and r["category"] != cat.lower():
                continue
            if archive and r.get("archive_id") != archive.upper():
                continue
            day = r["upload_ts"][:10]
            if after and day < after:
                continue
            if before and day > before:
                continue
            out.append(r)
        out.sort(key=lambda r: (0 if t and r["original_filename"].lower() == t else 1,
                                -_ts_key(r["upload_ts"])))
        return out

    def stats(self) -> dict:
        live = self.live()
        cats: dict[str, int] = {}
        for r in live:
            cats[r["category"]] = cats.get(r["category"], 0) + 1
        return {"files": len(live), "bytes": sum(r["size"] for r in live), "categories": cats,
                "archives": sum(1 for r in live if r["category"] == "archives"),
                "deleted": sum(1 for r in self.data["files"].values() if r.get("deleted"))}

    # ---- users -------------------------------------------------------------
    def is_user(self, uid: int) -> bool:
        return uid in self.data["users"]

    async def add_user(self, uid: int) -> bool:
        async with self.store.lock:
            if uid in self.data["users"]:
                return False
            self.data["users"].append(uid)
            await self.store.commit()
            return True

    async def remove_user(self, uid: int) -> bool:
        async with self.store.lock:
            if uid not in self.data["users"]:
                return False
            self.data["users"].remove(uid)
            await self.store.commit()
            return True

    # ---- jobs --------------------------------------------------------------
    async def start_job(self, user_id: int, name: str) -> str:
        jid = "J-" + uuid.uuid4().hex[:8]
        async with self.store.lock:
            self.data["jobs"][jid] = {"id": jid, "user": user_id, "name": name,
                                      "status": "PROCESSING", "started": utcnow_iso()}
            await self.store.commit()
        return jid

    async def finish_job(self, jid: str, status: str, note: str = "") -> None:
        async with self.store.lock:
            job = self.data["jobs"].get(jid)
            if job:
                job.update(status=status, note=note[:200], finished=utcnow_iso())
            if len(self.data["jobs"]) > 100:
                for old in sorted(self.data["jobs"], key=lambda k: self.data["jobs"][k]["started"])[:-100]:
                    del self.data["jobs"][old]
            await self.store.commit()

    async def interrupt_running(self) -> int:
        n = 0
        async with self.store.lock:
            for job in self.data["jobs"].values():
                if job["status"] == "PROCESSING":
                    job["status"] = "INTERRUPTED"
                    n += 1
            if n:
                await self.store.commit()
        return n


def _ts_key(ts: str) -> int:
    # "2026-12-11T10:20:30Z" -> sortable integer
    return int("".join(c for c in ts if c.isdigit()) or 0)
