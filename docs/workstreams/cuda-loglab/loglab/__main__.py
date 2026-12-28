import argparse
import json
import os
from datetime import UTC, datetime
from pathlib import Path

from .benchmark import benchmark, profile_gpu, report
from .data import SIZES, check_input, generate
from .engines import GPUUnavailable


def main():
    parser = argparse.ArgumentParser(description="Benchmark synthetic HTTP log analysis.")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("generate")
    validate = commands.add_parser("validate")
    run = commands.add_parser("benchmark")
    profile = commands.add_parser("profile", help="Run a checked cuDF pass under Nsight Systems")
    commands.add_parser("report")
    for command in (create, run, profile):
        command.add_argument("--size", choices=SIZES, default="100MB")
        command.add_argument("--seed", type=int, default=42)
    for command in (validate, run):
        command.add_argument("--engine", choices=["cpu", "gpu", "both"], default="cpu")
    for command in (run, profile):
        command.add_argument("--batch-mb", type=int, default=128)
    args = parser.parse_args()
    home = Path(os.environ.get("LOGLAB_HOME", Path(__file__).resolve().parents[1]))
    results = home / "results"

    if args.command == "report":
        latest = max(results.glob("run-*.json"), default=None)
        if latest is None:
            parser.error("Run a benchmark first.")
        markdown = report(json.loads(latest.read_text()))
        latest.with_suffix(".md").write_text(markdown)
        print(markdown)
        return 0

    path = None
    if args.command != "validate":
        path = home / "datasets" / f"logs-{args.size}-{args.seed}.jsonl"
        size = SIZES[args.size]
        if args.command == "generate":
            generate(path, size, args.seed)
            print(f"Generated {path.name} ({path.stat().st_size:,} bytes)")
            return 0
        if args.batch_mb < 1:
            parser.error("--batch-mb must be positive")
        if not path.is_file():
            parser.error(f"Generate {path.name} first.")
        check_input(path)
        if not size <= path.stat().st_size < size + 1024:
            parser.error(f"Unexpected size for {path.name}. Check for truncation.")

    if args.command == "profile":
        try:
            profile_gpu(path, args.batch_mb * 10**6)
        except GPUUnavailable as exc:
            print(f"gpu skipped: {exc}")
            return 2
        return 0

    result = benchmark(args.engine, path, getattr(args, "batch_mb", 128) * 10**6)
    if path:
        results.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        result.update(seed=args.seed, size=args.size, utc=stamp)
        with (results / f"run-{stamp}.json").open("x") as output:
            json.dump(result, output, indent=2)
        print(report(result))
    else:
        for name, record in result["engines"].items():
            print(name, record["status"], record.get("reason", ""))
    if result.get("comparison") == "mismatch":
        return 1
    statuses = {record["status"] for record in result["engines"].values()}
    if statuses & {"failed", "mismatch"}:
        return 1
    return 2 if "skipped" in statuses else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
