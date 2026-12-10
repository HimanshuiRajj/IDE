# H7 Telegram Cloud Database

Telegram bot that stores files in private Telegram channels, extracts ZIP archives safely (nested too),
keeps a searchable JSON index, and backs that index up to Telegram. Built from PRD v1.1.
Runs as a Railway **worker** with long polling (`python bot.py`). No external database.

## Setup
1. Create a bot with @BotFather. Create private channels (master, documents, images, videos, archives, backup, log)
   and add the bot as **admin** (post, delete messages, and **pin messages** in the backup channel).
2. Railway > New Project > Deploy from GitHub. Service type: worker (no port, no domain).
3. Set variables from `.env.example`: `BOT_TOKEN`, `ADMIN_IDS`, `CHANNEL_ID`, `BACKUP_CHANNEL_ID` are the minimum.
   Unset category channels fall back to `CHANNEL_ID`.
4. Optional but recommended: attach a Railway Volume and set `DATA_DIR` to its mount path.
5. Add users with `/adduser <telegram_id>`.

## How persistence works
Local disk is treated as disposable. The index is backed up to `BACKUP_CHANNEL_ID` every
`BACKUP_INTERVAL_MIN` minutes (if changed), on `/backup`, and on shutdown; the newest backup is **pinned**.
On startup, if no local index exists, the bot restores from the pinned backup. Records created after the last
backup are lost if the disk is wiped, so use a Volume or a short interval.

## Limits (read this)
- Hosted Bot API: bots **download 20 MB / upload 50 MB** max. Default `MAX_UPLOAD_MB=19`.
  For bigger files run a self-hosted Local Bot API server and set `TELEGRAM_API_BASE_URL`,
  `TELEGRAM_FILE_BASE_URL`, `MAX_UPLOAD_MB` (and raise `MAX_ZIP_ENTRY_MB`).
- Archive limits (`MAX_ZIP_*`) are **proposed defaults**: confirm them (PRD Q-004).
- ZIP only in this release. RAR/7Z are P1.
- A timed-out upload can be retried by the bot even though Telegram stored it, giving an orphan message in the channel.
- The index is read into memory; restore goes through the hosted API, so keep it under ~19 MB or migrate to SQLite.
- Telegram storage is not guaranteed permanent.

## Commands
`/search <text> [ext:] [cat:] [archive:] [after:] [before:]`, `/list`, `/info`, `/download`, `/archive_info`,
`/cancel`, `/retry`, `/status`, `/stats`; admin: `/delete`, `/backup`, `/restore` (reply to a backup file, or
uses the pinned one), `/logs`, `/channels`, `/health`, `/adduser`, `/removeuser`, `/users`.
Admins can re-send a duplicate with the caption `force`.

## Tests
`pip install -r requirements.txt pytest && pytest`
