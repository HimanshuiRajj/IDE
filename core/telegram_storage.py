"""Telegram channels as the file store: upload, copy-to-user, delete, with retry/backoff."""
import asyncio
import logging
from pathlib import Path

from telegram.error import BadRequest, Forbidden, NetworkError, RetryAfter, TelegramError, TimedOut

log = logging.getLogger(__name__)


class StorageError(Exception):
    pass


class TelegramStorage:
    def __init__(self, bot, channels: dict):
        self.bot = bot
        self.channels = channels

    def channel_for(self, category: str):
        return self.channels.get(category) or self.channels.get("other")

    async def _retry(self, factory, what: str):
        for attempt in range(1, 6):
            try:
                return await factory()
            except RetryAfter as e:
                ra = e.retry_after
                wait = ra.total_seconds() if hasattr(ra, "total_seconds") else float(ra)
                log.warning("%s: rate limited, sleeping %.0fs", what, wait)
                await asyncio.sleep(wait + 1)
            except (TimedOut, NetworkError) as e:
                if attempt == 5:
                    raise StorageError(f"{what}: network error after retries") from e
                await asyncio.sleep(2 ** attempt)
            except (Forbidden, BadRequest) as e:
                raise StorageError(f"{what}: {e.message}") from e
            except TelegramError as e:
                raise StorageError(f"{what}: {type(e).__name__}") from e
        raise StorageError(f"{what}: gave up after repeated rate limits")

    async def upload(self, path: Path, category: str, filename: str, caption: str) -> dict:
        chat_id = self.channel_for(category)
        if chat_id is None:
            raise StorageError("No storage channel configured (set CHANNEL_ID).")

        async def send():
            with open(path, "rb") as f:
                return await self.bot.send_document(
                    chat_id=chat_id, document=f, filename=filename, caption=caption[:1000],
                    disable_content_type_detection=True)

        msg = await self._retry(send, "upload")
        return {"chat_id": chat_id, "message_id": msg.message_id, "file_id": msg.document.file_id}

    async def copy_to(self, user_chat_id: int, rec: dict):
        return await self._retry(
            lambda: self.bot.copy_message(chat_id=user_chat_id, from_chat_id=rec["chat_id"],
                                          message_id=rec["message_id"]), "download")

    async def delete(self, rec: dict) -> None:
        try:
            await self._retry(lambda: self.bot.delete_message(chat_id=rec["chat_id"],
                                                              message_id=rec["message_id"]), "delete")
        except StorageError as e:
            # Message already gone counts as deleted.
            if "not found" not in str(e).lower():
                raise
