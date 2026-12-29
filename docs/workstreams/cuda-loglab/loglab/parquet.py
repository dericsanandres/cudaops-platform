"""Convert validated JSONL once and bind the result to its input."""

import hashlib
import json
import math
import time
from pathlib import Path
from tempfile import TemporaryDirectory


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def convert(source):
    import duckdb

    target = source.with_suffix(".parquet")
    manifest = target.with_suffix(".parquet.json")
    if target.exists() or manifest.exists():
        raise FileExistsError(f"Refusing to overwrite {target} or its manifest")
    source_hash = digest(source)
    with TemporaryDirectory(dir=source.parent) as directory:
        temporary = Path(directory) / target.name
        with duckdb.connect() as connection:
            start = time.perf_counter()
            rows = connection.read_json(
                str(source), format="newline_delimited",
                columns={"timestamp": "VARCHAR", "service": "VARCHAR", "status": "INTEGER",
                         "error_code": "VARCHAR", "latency_ms": "BIGINT"},
            )
            rows.write_parquet(str(temporary), compression="snappy", row_group_size=122880)
            seconds = time.perf_counter() - start
        metadata = dict(seconds=seconds, source_sha256=source_hash, parquet_sha256=digest(temporary))
        staged = Path(directory) / manifest.name
        staged.write_text(json.dumps(metadata))
        target.hardlink_to(temporary)
        try:
            manifest.hardlink_to(staged)
        except BaseException:
            target.unlink()
            raise
    return metadata


def checked_parquet(source):
    target = source.with_suffix(".parquet")
    manifest = target.with_suffix(".parquet.json")
    if not target.is_file() or not manifest.is_file():
        raise ValueError(f"Run convert for {source.name} first")
    metadata = json.loads(manifest.read_text())
    if (not isinstance(metadata, dict) or metadata.get("source_sha256") != digest(source)
            or metadata.get("parquet_sha256") != digest(target)
            or type(metadata.get("seconds")) not in (int, float)
            or not math.isfinite(metadata["seconds"]) or metadata["seconds"] < 0):
        raise ValueError("Parquet file or conversion manifest does not match the input")
    return target, metadata["seconds"]
