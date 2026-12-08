"""Audit logging.

Every tool call and /ask request is recorded as one JSON line with:
time, team, tool, query, outcome, referenced doc_ids and latency.

Hard rules (enforced by an allowlist):
* never log raw API keys (only a SHA-256 fingerprint)
* never log document content (only doc_ids)
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ALLOWED_FIELDS = {
    "event",
    "team",
    "tool",
    "query",
    "outcome",
    "doc_ids",
    "num_results",
    "latency_ms",
    "key_fingerprint",
    "key_id",
    "channel",
    "detail",
    "injection_detected",
}


class AuditLogger:
    def __init__(self, path: Path):
        self._path = Path(path)
        self._lock = threading.Lock()
        self._path.parent.mkdir(parents=True, exist_ok=True)

    def log(self, **fields: Any) -> None:
        record = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        for key, value in fields.items():
            if key not in ALLOWED_FIELDS:
                raise ValueError(f"field {key!r} is not allowed in audit logs")
            record[key] = value
        line = json.dumps(record, ensure_ascii=False)
        with self._lock:
            with self._path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")


_logger: AuditLogger | None = None


def get_audit_logger(path: Path | None = None) -> AuditLogger:
    global _logger
    if _logger is None or path is not None:
        if path is None:
            from .config import get_settings

            path = get_settings().audit_log_path
        _logger = AuditLogger(path)
    return _logger
