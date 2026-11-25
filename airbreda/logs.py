"""Structured JSON logging to stdout.

Every log line is one JSON object, e.g.
  {"ts": "2026-11-25T14:12:03.512Z", "level": "INFO", "service": "air-ingest",
   "event": "fetch_success", "station_id": "NL10240", "rows": 5}

Why JSON: docker logs, CloudWatch or any log tool can filter on fields (level, event,
station_id) instead of parsing free text. Graded on Day 5.
"""
from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone

_RESERVED = set(vars(logging.makeLogRecord({})).keys()) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str):
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "level": record.levelname,
            "service": self.service,
            "event": record.getMessage(),
        }
        # Anything passed as extra={...} becomes a top-level field.
        for key, value in vars(record).items():
            if key not in _RESERVED and not key.startswith("_"):
                entry[key] = value
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def get_logger(service: str) -> logging.Logger:
    """Logger that writes one JSON object per line to stdout."""
    logger = logging.getLogger(service)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter(service))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger
