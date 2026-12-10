import asyncio
import json

import pytest

from core.metadata_manager import Metadata
from database.json_manager import JsonStore, empty_index


def run(coro):
    return asyncio.run(coro)


def rec(fid, name, sha, **kw):
    base = dict(id=fid, original_filename=name, stored_filename=name, chat_id=1, message_id=2, file_id="f",
                extension=name.rsplit(".", 1)[-1], mime="x", size=10, sha256=sha, category="documents",
                archive_id=None, folder="", uploader=1, status="stored")
    base.update(kw)
    return base


def test_atomic_save_load_and_bak(tmp_path):
    s = JsonStore(tmp_path / "i.json")
    assert s.load() is False
    s.data["counter"] = 5
    s.save()
    s.data["counter"] = 6
    s.save()
    assert (tmp_path / "i.json.bak").exists()
    (tmp_path / "i.json").write_text("{corrupt")
    s2 = JsonStore(tmp_path / "i.json")
    assert s2.load() is True and s2.data["counter"] == 5  # fell back to .bak


def test_ids_unique_and_never_reused(tmp_path):
    async def go():
        m = Metadata(JsonStore(tmp_path / "i.json"))
        ids = await asyncio.gather(*[m.allocate_id() for _ in range(20)])
        assert len(set(ids)) == 20 and ids[0].startswith("H7-FILE-")
    run(go())


def test_duplicate_search_delete(tmp_path):
    async def go():
        m = Metadata(JsonStore(tmp_path / "i.json"))
        await m.add_file(rec("H7-FILE-000001", "Notes.pdf", "aa", upload_ts="2026-01-02T00:00:00Z"))
        await m.add_file(rec("H7-FILE-000002", "notes_old.docx", "bb", upload_ts="2026-03-02T00:00:00Z",
                             category="documents", archive_id="H7-FILE-000009"))
        assert m.find_duplicate("aa")["id"] == "H7-FILE-000001"
        assert [r["id"] for r in m.search("notes")] == ["H7-FILE-000002", "H7-FILE-000001"]
        assert [r["id"] for r in m.search("notes", ext="pdf")] == ["H7-FILE-000001"]
        assert [r["id"] for r in m.search("", archive="h7-file-000009")] == ["H7-FILE-000002"]
        assert [r["id"] for r in m.search("", after="2026-02-01")] == ["H7-FILE-000002"]
        assert m.search("2")[0]["id"] == "H7-FILE-000002"        # numeric ID lookup
        assert m.search("notes.pdf")[0]["id"] == "H7-FILE-000001"  # exact match first
        await m.mark_deleted("H7-FILE-000001")
        assert m.find_duplicate("aa") is None and m.get("H7-FILE-000001") is None
        assert m.stats()["files"] == 1 and m.stats()["deleted"] == 1
        # persisted
        s2 = JsonStore(tmp_path / "i.json"); s2.load()
        assert Metadata(s2).stats()["files"] == 1
    run(go())


def test_restore_validates(tmp_path):
    async def go():
        s = JsonStore(tmp_path / "i.json")
        s.load()
        with pytest.raises(ValueError):
            await s.replace({"schema": 99})
        good = empty_index(); good["counter"] = 7
        await s.replace(json.loads(json.dumps(good)))
        assert s.data["counter"] == 7
    run(go())


def test_interrupted_jobs(tmp_path):
    async def go():
        m = Metadata(JsonStore(tmp_path / "i.json"))
        j = await m.start_job(1, "a.zip")
        assert await m.interrupt_running() == 1
        assert m.data["jobs"][j]["status"] == "INTERRUPTED"
    run(go())
