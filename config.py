"""All configuration comes from environment variables (Railway Variables). No secrets in code."""
import os
from pathlib import Path


def _ids(name: str) -> set[int]:
    out: set[int] = set()
    for part in os.getenv(name, "").replace(";", ",").split(","):
        part = part.strip()
        if part:
            try:
                out.add(int(part))
            except ValueError:
                pass
    return out


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _chan(name: str):
    value = os.getenv(name, "").strip()
    try:
        return int(value) if value else None
    except ValueError:
        return None


BOT_TOKEN = os.getenv("BOT_TOKEN", "")
ADMIN_IDS = _ids("ADMIN_IDS")

_master = _chan("CHANNEL_ID")
CHANNELS = {
    "other": _master,  # master storage: anything uncategorised
    "documents": _chan("DOCUMENT_CHANNEL_ID") or _master,
    "images": _chan("IMAGE_CHANNEL_ID") or _master,
    "videos": _chan("VIDEO_CHANNEL_ID") or _master,
    "archives": _chan("ARCHIVE_CHANNEL_ID") or _master,
}
BACKUP_CHANNEL = _chan("BACKUP_CHANNEL_ID")  # no fallback: needed for restore-on-start
LOG_CHANNEL = _chan("LOG_CHANNEL_ID")

# Optional: self-hosted Local Bot API server (lifts 20 MB download / 50 MB upload limits).
API_BASE_URL = os.getenv("TELEGRAM_API_BASE_URL", "").strip() or None  # ends with /bot
FILE_BASE_URL = os.getenv("TELEGRAM_FILE_BASE_URL", "").strip() or None  # ends with /file/bot

# Storage paths. Railway's disk is ephemeral unless you attach a Volume and point DATA_DIR at it.
DATA_DIR = Path(os.getenv("DATA_DIR", "storage"))
TEMP_DIR = DATA_DIR / "temp"
META_DIR = DATA_DIR / "metadata"
BACKUP_DIR = DATA_DIR / "backups"
INDEX_PATH = META_DIR / "index.json"

MB = 1024 * 1024
# Hosted Bot API downloads are capped at 20 MB, so default to 19 MB. Raise only with a Local Bot API server.
MAX_UPLOAD_BYTES = _int("MAX_UPLOAD_MB", 19) * MB

# Archive safety limits (PROPOSED defaults, PRD Q-004: confirm before production).
MAX_ZIP_DEPTH = _int("MAX_ZIP_DEPTH", 3)
MAX_ZIP_ENTRIES = _int("MAX_ZIP_ENTRIES", 500)
MAX_ZIP_TOTAL_BYTES = _int("MAX_ZIP_TOTAL_MB", 200) * MB
MAX_ZIP_ENTRY_BYTES = _int("MAX_ZIP_ENTRY_MB", 45) * MB  # hosted upload limit is 50 MB
MAX_ZIP_RATIO = _int("MAX_ZIP_RATIO", 100)

CONCURRENCY = max(1, _int("CONCURRENCY", 1))
BACKUP_INTERVAL_MIN = max(5, _int("BACKUP_INTERVAL_MIN", 30))
BLOCKED_EXT = {
    e.strip().lower().lstrip(".")
    for e in os.getenv("BLOCKED_EXT", "exe,bat,cmd,com,scr,msi,vbs,dll").split(",")
    if e.strip()
}
