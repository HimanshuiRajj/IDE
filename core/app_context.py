import asyncio
import time
from dataclasses import dataclass, field

from core.file_manager import FileManager, Job
from core.metadata_manager import Metadata
from core.telegram_storage import TelegramStorage
from database.backup_manager import BackupManager
from database.json_manager import JsonStore


@dataclass
class AppContext:
    store: JsonStore
    meta: Metadata
    storage: TelegramStorage
    fm: FileManager
    backup: BackupManager
    sem: asyncio.Semaphore
    started: float = field(default_factory=time.time)
    jobs: dict = field(default_factory=dict)  # user_id -> list[Job]

    def register(self, job: Job) -> None:
        self.jobs.setdefault(job.user_id, []).append(job)

    def unregister(self, job: Job) -> None:
        lst = self.jobs.get(job.user_id, [])
        if job in lst:
            lst.remove(job)

    @property
    def active_jobs(self) -> int:
        return sum(len(v) for v in self.jobs.values())


def app_ctx(context) -> AppContext:
    return context.application.bot_data["h7"]
