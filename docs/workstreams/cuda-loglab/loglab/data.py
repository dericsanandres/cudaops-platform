"""Generate deterministic synthetic logs and check the input contract before timing."""

import json
import random
import re
import shutil
from datetime import datetime, timedelta

SIZES = {"100MB": 100_000_000, "500MB": 500_000_000,
         **{f"{gb}GB": gb * 10**9 for gb in (1, 5, 10, 20)}}
SERVICES = ("payment", "api-gateway", "auth", "inventory", "notification")
ERRORS = ((503, "DB_TIMEOUT"), (503, "POOL_FULL"), (502, "UPSTREAM"), (500, "INTERNAL"))


def synthetic(seed):
    rng = random.Random(seed)
    start = datetime(2026, 1, 1)
    for elapsed in range(3600 * 1000):
        second = elapsed % 3600
        stamp = (start + timedelta(seconds=elapsed)).isoformat()
        for _ in range(250):
            service = rng.randrange(len(SERVICES))
            incident = 600 + 60 * service <= second < 1200
            if rng.random() < (0.35 if incident else 0.005):
                status, code = rng.choice(ERRORS)
            else:
                status, code = 200, None
            yield dict(timestamp=f"{stamp}.{rng.randrange(1000):03}Z",
                       service=SERVICES[service], status=status, error_code=code,
                       latency_ms=rng.randrange(1, 2000 if code else 100))


def generate(path, size, seed):
    path.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(path.parent).free < size + 10**7:
        raise ValueError(f"Insufficient disk space for {size} bytes")
    temporary = path.with_suffix(".partial")
    if path.exists():
        raise FileExistsError(f"{path} already exists. Reuse it or choose another seed.")
    with temporary.open("xb") as output:
        try:
            for row in synthetic(seed):
                output.write((json.dumps(row, separators=(",", ":")) + "\n").encode())
                if output.tell() >= size:
                    break
            else:
                raise ValueError("Generator exhausted before reaching target size")
        except BaseException:
            output.close()
            temporary.unlink()
            raise
    temporary.rename(path)


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate JSON field")
    return fields


def check_input(path):
    """Validate outside the clock so both engines receive the same canonical UTC strings."""
    with path.open("rb") as stream:
        for number, line in enumerate(stream, 1):
            try:
                row = json.loads(line, object_pairs_hook=unique_fields)
                stamp = row["timestamp"]
                if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z", stamp):
                    raise ValueError("expected a UTC timestamp with milliseconds")
                datetime.fromisoformat(stamp)
                if not isinstance(row["service"], str) or not row["service"].strip():
                    raise ValueError("invalid service")
                status = row["status"]
                if type(status) is not int or not 100 <= status <= 599:
                    raise ValueError("invalid HTTP status")
                if type(row["latency_ms"]) is not int or row["latency_ms"] < 0:
                    raise ValueError("invalid latency_ms")
                code = row["error_code"]
                if code is not None or status >= 500:
                    if not isinstance(code, str) or not code.strip():
                        raise ValueError("expected an error_code string")
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"{path.name} line {number}: {exc}") from exc
