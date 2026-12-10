import logging
from collections import deque

import config

RING: deque[str] = deque(maxlen=300)


class _Redact(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        if config.BOT_TOKEN and config.BOT_TOKEN in msg:
            record.msg = msg.replace(config.BOT_TOKEN, "***")
            record.args = ()
        return True


class _Ring(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        RING.append(self.format(record))


def setup() -> None:
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s", "%H:%M:%S")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for h in (logging.StreamHandler(), _Ring()):
        h.setFormatter(fmt)
        h.addFilter(_Redact())
        root.addHandler(h)
    # httpx logs full request URLs, which contain the bot token.
    for noisy in ("httpx", "httpcore", "apscheduler"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def recent(n: int = 30) -> str:
    return "\n".join(list(RING)[-n:]) or "(no logs yet)"
