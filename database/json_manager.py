"""JSON index with atomic writes, a .bak copy and schema validation (swap for SQLite later behind Metadata)."""
import asyncio
import json
import logging
import os
import shutil
from pathlib import Path

log = logging.getLogger(__name__)
SCHEMA = 1


def empty_index() -> dict:
    return {"schema": SCHEMA, "counter": 0, "files": {}, "users": [], "jobs": {}, "backups": []}


def validate(data) -> dict:
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise ValueError("unsupported or missing schema")
    if not isinstance(data.get("files"), dict) or not isinstance(data.get("counter"), int):
        raise ValueError("malformed index")
    for key, default in (("users", []), ("jobs", {}), ("backups", [])):
        data.setdefault(key, default)
    return data


class JsonStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.bak = self.path.with_suffix(".json.bak")
        self.data: dict = empty_index()
        self.lock = asyncio.Lock()
        self.dirty = False

    def load(self) -> bool:
        """Load the index. Returns True if existing valid data was found (primary or .bak)."""
        for candidate in (self.path, self.bak):
            try:
                self.data = validate(json.loads(candidate.read_text(encoding="utf-8")))
                if candidate is self.bak:
                    log.warning("Primary index unreadable; loaded .bak")
                return True
            except FileNotFoundError:
                continue
            except (ValueError, OSError) as e:
                log.error("Index %s invalid: %s", candidate.name, e)
        self.data = empty_index()
        return False

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        if self.path.exists():
            shutil.copy2(self.path, self.bak)
        os.replace(tmp, self.path)
        self.dirty = True

    async def commit(self) -> None:
        await asyncio.to_thread(self.save)

    async def replace(self, data: dict) -> None:
        """Replace the whole index (restore). Keeps the previous file as .pre-restore."""
        data = validate(data)
        async with self.lock:
            if self.path.exists():
                shutil.copy2(self.path, self.path.with_suffix(".json.pre-restore"))
            self.data = data
            await self.commit()
