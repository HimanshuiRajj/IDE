import asyncio
import io
import zipfile
from pathlib import Path

import pytest

from core.file_manager import Cancelled, FileManager, Job, Totals
from core.metadata_manager import Metadata
from core.security import ArchiveError, Budget, ZipLimits
from core.telegram_storage import StorageError
from database.json_manager import JsonStore


class FakeStorage:
    def __init__(self, fail_names=()):
        self.n = 0
        self.uploads = []
        self.fail_names = fail_names

    async def upload(self, path, category, filename, caption):
        if any(x in filename for x in self.fail_names):
            raise StorageError("upload: boom")
        self.n += 1
        self.uploads.append((category, filename))
        return {"chat_id": 10 + len(category), "message_id": self.n, "file_id": f"F{self.n}"}


LIM = ZipLimits(max_depth=2, max_entries=50, max_total_bytes=10 << 20, max_entry_bytes=5 << 20, max_ratio=100)


def zbytes(entries: dict) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for n, d in entries.items():
            z.writestr(n, d)
    return b.getvalue()


def setup(tmp_path, storage=None):
    meta = Metadata(JsonStore(tmp_path / "idx.json"))
    st = storage or FakeStorage()
    return meta, st, FileManager(meta, st, LIM)


async def run_zip(fm, tmp_path, data: bytes, job=None):
    zp = tmp_path / "in.zip"
    zp.write_bytes(data)
    work = tmp_path / "work"; work.mkdir(exist_ok=True)
    status, rec, _ = await fm.ingest_file(zp, "H7_PROJECT.zip", 1)
    totals = Totals()
    await fm.ingest_zip(zp, rec, 1, totals, job or Job("J", 1, "x"), Budget(LIM.max_total_bytes, LIM.max_entries), work)
    return rec, totals, work


def test_prd_example_routing_nesting_and_paths(tmp_path):
    inner = zbytes({"old.txt": "old stuff"})
    outer = zbytes({
        "H7_PROJECT/Documents/Notes.pdf": b"%PDF notes",
        "H7_PROJECT/Documents/Assignment.docx": b"docx bytes",
        "H7_PROJECT/Images/Photo1.jpg": b"jpegbytes",
        "H7_PROJECT/Backup/OldFiles.zip": inner,
        "../evil.txt": "slip",
    })

    async def go():
        meta, st, fm = setup(tmp_path)
        rec, totals, work = await run_zip(fm, tmp_path, outer)
        cats = dict((f.split("_", 1)[1], c) for c, f in st.uploads)
        assert cats["Notes.pdf"] == "documents" and cats["Assignment.docx"] == "documents"
        assert cats["Photo1.jpg"] == "images" and cats["OldFiles.zip"] == "archives"
        assert cats["old.txt"] == "documents"                       # nested content extracted
        assert totals.stored == 5 and totals.failed == 1           # evil.txt rejected
        notes = meta.search("Notes.pdf")[0]
        assert notes["folder"] == "H7_PROJECT/Documents" and notes["archive_id"] == rec["id"]
        nested = meta.search("OldFiles.zip")[0]
        assert meta.search("old.txt")[0]["archive_id"] == nested["id"]
        assert list(work.iterdir()) == []                           # temp cleaned
        assert not (tmp_path / "evil.txt").exists()
    asyncio.run(go())


def test_duplicates_skipped(tmp_path):
    outer = zbytes({"a/x.txt": "same", "b/y.txt": "same", "z.txt": "other"})

    async def go():
        meta, st, fm = setup(tmp_path)
        _, totals, _ = await run_zip(fm, tmp_path, outer)
        assert totals.stored == 2 and totals.duplicates == 1
        # re-sending the same ZIP is a duplicate at top level
        zp = tmp_path / "again.zip"; zp.write_bytes(outer)
        status, rec, _ = await fm.ingest_file(zp, "again.zip", 1)
        assert status == "duplicate"
        status, rec2, _ = await fm.ingest_file(zp, "again.zip", 1, force=True)
        assert status == "stored" and rec2["id"] != rec["id"]
    asyncio.run(go())


def test_depth_limit_stores_but_does_not_extract(tmp_path):
    l3 = zbytes({"deep.txt": "deep"})
    l2 = zbytes({"l3.zip": l3})
    l1 = zbytes({"l2.zip": l2})
    outer = zbytes({"l1.zip": l1})   # depth: outer(0) > l1(1) > l2(2) > l3(3 > limit 2)

    async def go():
        meta, st, fm = setup(tmp_path)
        _, totals, _ = await run_zip(fm, tmp_path, outer)
        assert totals.nested_unextracted == 1
        assert not meta.search("deep.txt")
        assert meta.search("l3.zip")
    asyncio.run(go())


def test_upload_failure_is_reported_not_fatal(tmp_path):
    outer = zbytes({"good.txt": "g", "bad.txt": "b"})

    async def go():
        meta, st, fm = setup(tmp_path, FakeStorage(fail_names=("bad.txt",)))
        _, totals, _ = await run_zip(fm, tmp_path, outer)
        assert totals.stored == 1 and totals.failed == 1 and "boom" in totals.failures[0]
    asyncio.run(go())


def test_cancel_and_cleanup(tmp_path):
    outer = zbytes({f"f{i}.txt": str(i) for i in range(5)})

    async def go():
        meta, st, fm = setup(tmp_path)
        job = Job("J", 1, "x"); job.cancel = True
        with pytest.raises(Cancelled):
            await run_zip(fm, tmp_path, outer, job)
        assert list((tmp_path / "work").iterdir()) == []
    asyncio.run(go())


def test_blocked_and_empty_files(tmp_path):
    async def go():
        meta, st, fm = setup(tmp_path)
        p = tmp_path / "f"; p.write_bytes(b"MZ")
        assert (await fm.ingest_file(p, "setup.exe", 1))[0] == "failed"
        p.write_bytes(b"")
        assert (await fm.ingest_file(p, "empty.txt", 1))[2] == "empty file"
    asyncio.run(go())


def test_bomb_aborts_whole_archive(tmp_path):
    bomb = zbytes({"zeros.bin": b"\0" * (4 << 20)})

    async def go():
        meta, st, fm = setup(tmp_path)
        with pytest.raises(ArchiveError):
            await run_zip(fm, tmp_path, bomb)
        assert not meta.search("zeros.bin")
    asyncio.run(go())
