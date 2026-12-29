"""Measure both formats with alternating execution order and one reference."""

import argparse
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from contextlib import ExitStack
from datetime import UTC, datetime
from functools import cache
from multiprocessing import get_context
from pathlib import Path
from statistics import median

from .benchmark import measure
from .data import SIZES, check_input
from .engines import CuDF, DuckDB, GPUUnavailable, verify
from .parquet import checked_parquet, convert


@cache
def engine_for(name):
    engine = DuckDB() if name == "cpu" else CuDF(allocator=name)
    verify(engine)
    return engine


def run_case(name, path):
    return measure(engine_for(name), path, 128_000_000)


def study(source, output):
    if not source.with_suffix(".parquet").exists():
        check_input(source)
        convert(source)
    parquet, seconds = checked_parquet(source)
    print(source.name, "conversion seconds", seconds, flush=True)
    expected = None
    runs = {}
    # Keep each allocator in its own process. Execute only one case at a time.
    with ExitStack() as stack:
        workers = {name: stack.enter_context(ProcessPoolExecutor(
            max_workers=1, mp_context=get_context("spawn")
        )) for name in ("cpu", "default", "pool")}
        cases = [(name, path) for path in (source, parquet) for name in workers]
        for iteration in range(6):
            for name, path in cases:
                key = f"{name}-{path.suffix[1:]}"
                answers, sample = workers[name].submit(run_case, name, path).result()
                if expected is None:
                    expected = answers
                if answers != expected:
                    raise ValueError(f"{key} pass {iteration} differed from DuckDB JSONL")
                runs.setdefault(key, []).append(sample)
            print(f"Pass {iteration + 1}/6 matched", flush=True)
            cases.reverse()
    for key, values in runs.items():
        print(key, round(median(v["seconds"] for v in values[1:]), 4), flush=True)
    output.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    with (output / f"study-{stamp}.json").open("x") as stream:
        json.dump(dict(source=source.name, conversion_seconds=seconds,
                       parquet_bytes=parquet.stat().st_size, runs=runs, answers=expected), stream)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size", choices=SIZES, required=True)
    args = parser.parse_args()
    home = Path(os.environ.get("LOGLAB_HOME", Path(__file__).resolve().parents[1]))
    path = home / "datasets" / f"logs-{args.size}-42.jsonl"
    if not path.is_file():
        parser.error(f"Generate {path.name} first.")
    if not SIZES[args.size] <= path.stat().st_size < SIZES[args.size] + 1024:
        parser.error(f"Unexpected size for {path.name}")
    try:
        study(path, home / "results")
    except GPUUnavailable as exc:
        print(f"gpu skipped: {exc}")
        sys.exit(2)
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
