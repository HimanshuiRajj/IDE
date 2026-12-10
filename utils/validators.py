from datetime import datetime

import config
from utils.helpers import ext_of


def check_filename(name: str) -> str | None:
    """Return an error message if the file must be rejected, else None."""
    if ext_of(name) in config.BLOCKED_EXT:
        return f"Files of type .{ext_of(name)} are blocked."
    return None


def parse_date(text: str) -> str | None:
    try:
        return datetime.strptime(text, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        return None
