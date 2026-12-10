"""Archive safety: ZIP Slip, symlinks, ZIP bombs, nesting/entry/size limits, encrypted/corrupt archives."""
import re
import stat
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path


class ArchiveError(Exception):
    """fatal=True aborts the whole archive tree; otherwise only the one entry is skipped."""

    def __init__(self, message: str, fatal: bool = False):
        super().__init__(message)
        self.fatal = fatal


@dataclass(frozen=True)
class ZipLimits:
    max_depth: int
    max_entries: int
    max_total_bytes: int
    max_entry_bytes: int
    max_ratio: int


@dataclass
class Budget:
    """Shared across an archive and all its nested archives."""
    max_total_bytes: int
    max_entries: int
    used_bytes: int = 0
    used_entries: int = 0


@dataclass
class Plan:
    entries: list = field(default_factory=list)  # [(ZipInfo, parts)]
    skipped: list = field(default_factory=list)  # [(name, reason)]


_DRIVE = re.compile(r"^[A-Za-z]:")


def safe_member_path(name: str) -> tuple[str, ...]:
    """Normalise an archive member name. Raises ArchiveError for traversal/absolute/odd names."""
    if "\x00" in name:
        raise ArchiveError("null byte in name")
    norm = name.replace("\\", "/")
    if norm.startswith("/") or _DRIVE.match(norm):
        raise ArchiveError("absolute path")
    parts = [p for p in norm.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise ArchiveError("path traversal")
    if not parts or any(len(p) > 255 for p in parts):
        raise ArchiveError("invalid name")
    return tuple(parts)


def _is_symlink(info: zipfile.ZipInfo) -> bool:
    return stat.S_ISLNK((info.external_attr >> 16) & 0xFFFF)


def validate_archive(path: Path, limits: ZipLimits) -> Plan:
    try:
        zf = zipfile.ZipFile(path)
    except zipfile.BadZipFile as e:
        raise ArchiveError("The archive is corrupted.") from e
    with zf:
        infos = zf.infolist()
        if len(infos) > limits.max_entries:
            raise ArchiveError(f"Archive has too many entries (limit {limits.max_entries}).")
        plan = Plan()
        total = 0
        for info in infos:
            if info.is_dir():
                continue
            if info.flag_bits & 0x1:
                raise ArchiveError("Password-protected archives aren't supported.")
            try:
                parts = safe_member_path(info.filename)
            except ArchiveError as e:
                plan.skipped.append((info.filename[:80], str(e)))
                continue
            if _is_symlink(info):
                plan.skipped.append((info.filename[:80], "symlink"))
                continue
            if info.file_size > limits.max_entry_bytes:
                plan.skipped.append((info.filename[:80], "entry too large"))
                continue
            if info.file_size >= 1 << 20 and info.file_size / max(info.compress_size, 1) > limits.max_ratio:
                raise ArchiveError("Suspicious compression ratio (possible ZIP bomb).")
            total += info.file_size
            plan.entries.append((info, parts))
        if total > limits.max_total_bytes:
            raise ArchiveError("Archive expands beyond the size limit.")
        archive_size = max(Path(path).stat().st_size, 1)
        if total >= 1 << 20 and total / archive_size > limits.max_ratio:
            raise ArchiveError("Suspicious compression ratio (possible ZIP bomb).")
        return plan


def extract_entry(zf: zipfile.ZipFile, info: zipfile.ZipInfo, dest_dir: Path,
                  budget: Budget, max_entry_bytes: int) -> Path:
    """Stream one entry to a randomly named temp file (member names never touch the filesystem)."""
    budget.used_entries += 1
    if budget.used_entries > budget.max_entries:
        raise ArchiveError("Too many entries across nested archives.", fatal=True)
    out = Path(dest_dir) / uuid.uuid4().hex
    written = 0
    try:
        with zf.open(info) as src, open(out, "wb") as dst:
            while chunk := src.read(64 * 1024):
                written += len(chunk)
                budget.used_bytes += len(chunk)
                if written > max_entry_bytes or budget.used_bytes > budget.max_total_bytes:
                    raise ArchiveError("Archive exceeds extraction limits.", fatal=True)
                dst.write(chunk)
    except (zipfile.BadZipFile, RuntimeError, EOFError, OSError) as e:
        out.unlink(missing_ok=True)
        raise ArchiveError(f"Could not extract entry: {type(e).__name__}") from e
    except ArchiveError:
        out.unlink(missing_ok=True)
        raise
    return out
