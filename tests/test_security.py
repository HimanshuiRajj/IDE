import io
import stat
import zipfile
from pathlib import Path

import pytest

from core.security import ArchiveError, Budget, ZipLimits, extract_entry, safe_member_path, validate_archive

LIM = ZipLimits(max_depth=3, max_entries=50, max_total_bytes=10 << 20, max_entry_bytes=5 << 20, max_ratio=100)


def make_zip(path: Path, entries: dict, symlinks=()):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries.items():
            z.writestr(name, data)
        for name in symlinks:
            info = zipfile.ZipInfo(name)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            z.writestr(info, "/etc/passwd")
    return path


@pytest.mark.parametrize("bad", ["../evil.txt", "a/../../evil", "/etc/passwd", "C:\\win\\x.txt", "a\\..\\..\\x", "x\x00y"])
def test_unsafe_paths_rejected(bad):
    with pytest.raises(ArchiveError):
        safe_member_path(bad)


def test_safe_paths_normalised():
    assert safe_member_path("Docs\\Sub/./file.pdf") == ("Docs", "Sub", "file.pdf")


def test_zip_slip_entries_skipped_but_good_ones_kept(tmp_path):
    z = make_zip(tmp_path / "a.zip", {"../evil.txt": "x", "ok/file.txt": "hello"})
    plan = validate_archive(z, LIM)
    assert [p for _, p in plan.entries] == [("ok", "file.txt")]
    assert plan.skipped and "traversal" in plan.skipped[0][1]


def test_symlink_skipped(tmp_path):
    z = make_zip(tmp_path / "a.zip", {"ok.txt": "hi"}, symlinks=["link"])
    plan = validate_archive(z, LIM)
    assert len(plan.entries) == 1 and plan.skipped[0][1] == "symlink"


def test_too_many_entries(tmp_path):
    z = make_zip(tmp_path / "a.zip", {f"f{i}.txt": "x" for i in range(60)})
    with pytest.raises(ArchiveError, match="too many"):
        validate_archive(z, LIM)


def test_zip_bomb_ratio(tmp_path):
    z = make_zip(tmp_path / "bomb.zip", {"zeros.bin": b"\0" * (8 << 20)})
    big = ZipLimits(3, 50, 100 << 20, 50 << 20, 100)
    with pytest.raises(ArchiveError, match="ratio"):
        validate_archive(z, big)


def test_total_size_limit(tmp_path):
    import os
    z = make_zip(tmp_path / "a.zip", {"a.bin": os.urandom(3 << 20), "b.bin": os.urandom(3 << 20)})
    with pytest.raises(ArchiveError, match="size limit"):
        validate_archive(z, ZipLimits(3, 50, 5 << 20, 5 << 20, 100))


def test_corrupted(tmp_path):
    p = tmp_path / "bad.zip"
    p.write_bytes(b"not a zip at all")
    with pytest.raises(ArchiveError, match="corrupted"):
        validate_archive(p, LIM)


def test_encrypted_flag_rejected(tmp_path):
    z = make_zip(tmp_path / "e.zip", {"a.txt": "x"})
    raw = bytearray(z.read_bytes())
    # set general-purpose "encrypted" bit in both local and central headers
    for sig in (b"PK\x03\x04", b"PK\x01\x02"):
        i = raw.find(sig)
        off = i + (6 if sig == b"PK\x03\x04" else 8)
        raw[off] |= 1
    z.write_bytes(bytes(raw))
    with pytest.raises(ArchiveError, match="Password"):
        validate_archive(z, LIM)


def test_extract_enforces_real_size_not_header(tmp_path):
    z = make_zip(tmp_path / "a.zip", {"a.txt": b"x" * 2000})
    with zipfile.ZipFile(z) as zf:
        info = zf.infolist()[0]
        with pytest.raises(ArchiveError) as e:
            extract_entry(zf, info, tmp_path, Budget(10 << 20, 10), max_entry_bytes=1000)
        assert e.value.fatal
    assert list(tmp_path.glob("*")) == [z]  # partial output removed


def test_extract_budget_is_shared(tmp_path):
    z = make_zip(tmp_path / "a.zip", {"a.txt": b"x" * 600, "b.txt": b"y" * 600})
    budget = Budget(1000, 10)
    with zipfile.ZipFile(z) as zf:
        a, b = zf.infolist()
        extract_entry(zf, a, tmp_path, budget, 10_000)
        with pytest.raises(ArchiveError):
            extract_entry(zf, b, tmp_path, budget, 10_000)
