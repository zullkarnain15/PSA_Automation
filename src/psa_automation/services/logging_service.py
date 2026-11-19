from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .masking import redact_message


class SensitiveDataFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact_message(str(record.msg))
        if record.args:
            record.args = tuple(redact_message(str(arg)) for arg in record.args)
        return True


def configure_logging(log_folder: Path) -> logging.Logger:
    log_folder.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("psa_automation")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        handler = RotatingFileHandler(
            log_folder / "psa_automation.log", maxBytes=1_048_576, backupCount=5, encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s"))
        handler.addFilter(SensitiveDataFilter())
        logger.addHandler(handler)
    return logger

