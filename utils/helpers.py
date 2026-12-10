import hashlib
import mimetypes
import re
from datetime import datetime, timezone
from pathlib import Path

CATEGORY_EXT = {
    "documents": {"pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt", "md", "csv",
                  "tsv", "json", "jsonl", "rtf", "odt", "ods", "epub"},
    "images": {"jpg", "jpeg", "png", "gif", "webp", "bmp", "tif", "tiff", "svg", "heic"},
    "videos": {"mp4", "mkv", "avi", "mov", "webm", "m4v"},
    "archives": {"zip", "rar", "7z", "tar", "gz"},
}
_SAFE = re.compile(r"[^\w.\-() ]+", re.UNICODE)


def ext_of(name: str) -> str:
    return Path(name).suffix.lower().lstrip(".")


def category_for(ext: str) -> str:
    for cat, exts in CATEGORY_EXT.items():
        if ext in exts:
            return cat
    return "other"


def mime_of(name: str) -> str:
    return mimetypes.guess_type(name)[0] or "application/octet-stream"


def sanitize_filename(name: str, max_len: int = 120) -> str:
    name = Path(str(name).replace("\\", "/")).name
    name = _SAFE.sub("_", name).strip(" .")
    if not name or name in {".", ".."}:
        return "file"
    if len(name) > max_len:
        suffix = Path(name).suffix[:12]
        name = name[: max_len - len(suffix)] + suffix
    return name


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(chunk):
            h.update(block)
    return h.hexdigest()


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
