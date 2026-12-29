"""Run each engine in a fresh process and sample memory during the measured path."""

import platform
import statistics
import threading
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from multiprocessing import get_context
from pathlib import Path

import psutil

from .engines import CuDF, DuckDB, GPUUnavailable, analyze, verify


def profile_gpu(path, batch_bytes, allocator="default"):
    """Capture one warmed analysis, excluding reference checks and CUDA startup."""
    try:
        import nvtx
    except ImportError as exc:
        raise GPUUnavailable("Install the GPU requirements for NVTX profiling") from exc

    gpu = CuDF(annotate=nvtx.annotate, allocator=allocator)
    cpu = DuckDB()
    try:
        verify(cpu)
        expected = analyze(cpu, path.with_suffix(".jsonl"), 128_000_000)
    finally:
        cpu.connection.close()
    verify(gpu)
    if analyze(gpu, path, batch_bytes) != expected:
        raise ValueError("cuDF warm-up differed from DuckDB")

    gpu.runtime.profilerStart()
    try:
        with nvtx.annotate("loglab.analysis"):
            actual = analyze(gpu, path, batch_bytes)
    finally:
        gpu.runtime.profilerStop()
    if actual != expected:
        raise ValueError("Profiled cuDF answers differed from DuckDB")
    print(f"cuDF {gpu.version} on {gpu.gpu} matched DuckDB {cpu.version} in both passes.")


def storage_reads(process):
    # Linux distinguishes storage reads from bytes served by the page cache.
    if platform.system() != "Linux":
        return None
    try:
        return process.io_counters().read_bytes
    except (AttributeError, OSError, psutil.Error):
        return None


def measure(engine, path, batch_bytes):
    process = psutil.Process()
    stop = threading.Event()
    peaks = {"rss": 0, "vram": None}

    def sample():
        while True:
            peaks["rss"] = max(peaks["rss"], process.memory_info().rss)
            if isinstance(engine, CuDF):
                free, total = engine.device.mem_info
                peaks["vram"] = max(peaks["vram"] or 0, total - free)
            if stop.wait(0.01):
                return

    with ThreadPoolExecutor(max_workers=1) as sampler:
        monitor = sampler.submit(sample)
        try:
            reads_before = storage_reads(process)
            cpu_start = time.process_time()
            start = time.perf_counter()
            answers = analyze(engine, path, batch_bytes)
            elapsed = time.perf_counter() - start
            cpu_seconds = time.process_time() - cpu_start
            reads_after = storage_reads(process)
        finally:
            stop.set()
        monitor.result()
    read_bytes = None
    if reads_before is not None and reads_after is not None:
        read_bytes = reads_after - reads_before
    return answers, dict(seconds=elapsed, cpu_seconds=cpu_seconds, read_bytes=read_bytes, **peaks)


def run_engine(name, path, batch_bytes, allocator="default"):
    engine = DuckDB() if name == "cpu" else CuDF(allocator=allocator)
    verify(engine)
    record = dict(engine=engine.name, version=engine.version, status="passed", runs=[])
    if isinstance(engine, CuDF):
        record["allocator"] = allocator
        record["gpu"] = engine.gpu
        record["cuda_runtime"] = engine.runtime.runtimeGetVersion()
        record["cuda_driver_api"] = engine.runtime.driverGetVersion()
    if path is None:
        return record
    for _ in range(6):
        answers, sample = measure(engine, path, batch_bytes)
        record["runs"].append(sample)
        if answers != record.setdefault("answers", answers):
            record["status"] = "mismatch"
            break
    return record


def benchmark(selection, path, batch_bytes, allocator="default"):
    cpu = platform.processor()
    if Path("/proc/cpuinfo").exists():
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                cpu = line.partition(":")[2].strip()
                break
    result = dict(python=platform.python_version(), system=platform.platform(),
                  cpu=cpu, threads=psutil.cpu_count(),
                  ram=psutil.virtual_memory().total, batch_bytes=batch_bytes,
                  bytes=path.stat().st_size if path else 0, engines={})
    records = result["engines"]
    for name in (["cpu", "gpu"] if selection == "both" else [selection]):
        try:
            with ProcessPoolExecutor(max_workers=1, mp_context=get_context("spawn")) as pool:
                records[name] = pool.submit(run_engine, name, path, batch_bytes, allocator).result()
        except GPUUnavailable as exc:
            records[name] = dict(status="skipped", reason=str(exc))
        except Exception as exc:
            records[name] = dict(status="failed", reason=f"{type(exc).__name__}: {exc}")
    if selection == "both" and all(r["status"] == "passed" for r in records.values()):
        if records["cpu"].get("answers") != records["gpu"].get("answers"):
            result["comparison"] = "mismatch"
        else:
            result["comparison"] = "matched"
    return result


def report(result):
    if result.get("format") == "parquet":
        layout = (f"Parquet, {result['physical_bytes']:,} stored bytes, "
                  f"conversion {result['conversion_seconds']:.4f} s excluded")
    else:
        layout = f"batch target {result['batch_bytes']:,} bytes"
    lines = [
        "# CUDA LogLab benchmark", "",
        f"Input {result['bytes']:,} bytes, seed {result['seed']}, "
        f"{layout}.",
        f"Python {result['python']}, {result['system']}, {result['cpu']}, "
        f"{result['threads']} logical CPUs, {result['ram'] / 2**30:.1f} GiB RAM.", "",
    ]
    medians = {}
    for name, record in result["engines"].items():
        lines.extend([f"## {name.upper()} — {record['status']}", ""])
        if record["status"] != "passed":
            lines.extend([record.get("reason", "Repeated answers differed."), ""])
            continue
        runs = record["runs"]
        repeats = runs[1:]
        times = [run["seconds"] for run in repeats]
        median = statistics.median(times)
        medians[name] = median
        lines.extend([
            f"{record['engine']} {record['version']} {record.get('gpu', '')}".rstrip(),
            f"- First run {runs[0]['seconds']:.4f} s",
            f"- Median of five repeats {median:.4f} s",
            f"- Repeat range {min(times):.4f}–{max(times):.4f} s",
            f"- Throughput {result['bytes'] / 1e6 / median:.2f} MB/s",
            f"- Sampled peak RSS {max(r['rss'] for r in runs) / 2**20:.1f} MiB",
        ])
        if all(run.get("cpu_seconds") is not None for run in repeats):
            cpu_times = [run["cpu_seconds"] for run in repeats]
            lines.append(f"- Process CPU time per repeat {min(cpu_times):.4f}–{max(cpu_times):.4f} s")
        if all(run.get("read_bytes") is not None for run in repeats):
            reads = [run["read_bytes"] for run in repeats]
            lines.append(f"- Linux storage reads per repeat {min(reads):,}–{max(reads):,} bytes")
        if name == "gpu":
            lines.append(f"- GPU allocator {record.get('allocator', 'default')}")
            lines.append(f"- Sampled device-wide VRAM peak {max(r['vram'] for r in runs) / 2**20:.1f} MiB")
        lines.append("")
    if result.get("comparison") == "matched":
        lines.append(f"Answers matched. CPU/GPU median ratio {medians['cpu'] / medians['gpu']:.3f}×.")
    elif result.get("comparison") == "mismatch":
        lines.append("Answers differed between engines. Comparison failed.")
    return "\n".join(lines).rstrip() + "\n"
