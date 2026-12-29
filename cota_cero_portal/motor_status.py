"""Read-only, bounded status protocol; missing or stale data is never 'running'."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import stat
import uuid

STATUS_PATH = Path("/run/cota-cero-manager/status.json")
MAX_BYTES = 65536
MAX_AGE = 180
STATES = {"running", "stopped", "starting", "stopping", "failed", "unprovisioned"}


def parse_status(raw, now=None):
    now = now or datetime.now(timezone.utc)
    try:
        data = json.loads(raw)
        if not isinstance(data, dict) or data.get("schema_version") != 1:
            return {}
        stamp = datetime.fromisoformat(data["generated_at"])
        if stamp.tzinfo is None or not -5 <= (now - stamp).total_seconds() <= MAX_AGE:
            return {}
        instances = data["instances"]
        if not isinstance(instances, dict) or len(instances) > 5:
            return {}
        result = {}
        for uid, item in instances.items():
            if not isinstance(uid, str) or not re.fullmatch(r"[1-9][0-9]{0,18}", uid) or int(uid) > 2**63-1:
                return {}
            if not isinstance(item, dict) or item.get("state") not in STATES:
                return {}
            row = {"state": item["state"]}
            for key in ("memory_bytes", "cpu_ns", "restarts"):
                value = item.get(key)
                row[key] = value if type(value) is int and 0 <= value < 2**64-1 else None
            token, outcome = item.get("restart_token"), item.get("restart_result")
            if isinstance(token, str) and outcome in ("done", "failed", "indeterminate"):
                try:
                    if str(uuid.UUID(token)) == token:
                        row.update(restart_token=token, restart_result=outcome)
                except ValueError:
                    pass
            result[uid] = row
        return result
    except (ValueError, KeyError, TypeError, OverflowError):
        return {}


def read_status():
    # Windows/local development has no system manager; return unknown safely.
    if os.name != "posix":
        return {}
    fd = None
    try:
        fd = os.open(STATUS_PATH, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        meta = os.fstat(fd)
        if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != 0
                or meta.st_mode & 0o022 or meta.st_size > MAX_BYTES):
            return {}
        with os.fdopen(fd, "rb") as f:
            fd = None
            raw = f.read(MAX_BYTES + 1)
        return parse_status(raw) if len(raw) <= MAX_BYTES else {}
    except (OSError, ValueError):
        return {}
    finally:
        if fd is not None:
            os.close(fd)
