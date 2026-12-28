"""Hand-calculated incident, deliberately out of order across batches."""

ROWS = [
    ("10:00:45.000", "api", 503, "TIMEOUT"),
    ("10:00:46.000", "auth", 200, None),
    ("10:00:02.123", "api", 500, "DB"),
    ("10:01:00.000", "auth", 502, "UPSTREAM"),
    ("10:01:01.000", "api", 504, "TIMEOUT"),
    ("10:01:02.000", "auth", 503, "UNAVAILABLE"),
    ("10:01:03.000", "api", 499, None),
]

EXPECTED = {
    "counts": [["api", "2026-01-01T10:00Z", 2], ["api", "2026-01-01T10:01Z", 1],
               ["auth", "2026-01-01T10:01Z", 2]],
    "first": [["api", "2026-01-01T10:00:02.123Z"], ["auth", "2026-01-01T10:01:00.000Z"]],
    "top": [["TIMEOUT", 2], ["DB", 1], ["UNAVAILABLE", 1]],
}


def fixture():
    for time, service, status, code in ROWS:
        yield dict(timestamp=f"2026-01-01T{time}Z", service=service, status=status,
                   error_code=code, latency_ms=15)
