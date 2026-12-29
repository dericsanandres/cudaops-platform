import json

import pytest

from loglab.benchmark import benchmark, report
from loglab.data import check_input, generate
from loglab.engines import CuDF, DuckDB, GPUUnavailable, analyze, batches, verify
from loglab.fixture import EXPECTED, fixture
from loglab.parquet import checked_parquet, convert


def test_cpu_known_answers():
    verify(DuckDB())


@pytest.fixture
def converted(tmp_path):
    source = tmp_path / "logs.jsonl"
    source.write_text("".join(json.dumps(row) + "\n" for row in fixture()))
    convert(source)
    return source


def test_parquet_answers_and_report(converted):
    path, seconds = checked_parquet(converted)
    result = benchmark("cpu", path, 128_000_000)
    assert result["engines"]["cpu"]["answers"] == EXPECTED
    result.update(seed=42, format="parquet", conversion_seconds=seconds,
                  physical_bytes=path.stat().st_size, batch_bytes=None, bytes=converted.stat().st_size)
    assert "conversion" in report(result)
    with pytest.raises(FileExistsError):
        convert(converted)


@pytest.mark.parametrize("suffix", [".jsonl", ".parquet"])
def test_changed_input_rejected(converted, suffix):
    with converted.with_suffix(suffix).open("ab") as stream:
        stream.write(b"x")
    with pytest.raises(ValueError, match="does not match"):
        checked_parquet(converted)


def test_failed_manifest_write_allows_retry(tmp_path, monkeypatch):
    path = tmp_path / "logs.jsonl"
    generate(path, 1000, 42)

    def fail_write(self, text):
        raise OSError("Disk full")

    with monkeypatch.context() as patch:
        patch.setattr(type(path), "write_text", fail_write)
        with pytest.raises(OSError, match="Disk full"):
            convert(path)
    convert(path)
    assert checked_parquet(path)[0].is_file()


@pytest.mark.parametrize("suffix", [".jsonl", ".parquet"])
def test_gpu_pool_matches_known_answers(converted, suffix):
    result = benchmark("gpu", converted.with_suffix(suffix), 128_000_000, "pool")
    gpu = result["engines"]["gpu"]
    if gpu["status"] == "skipped":
        pytest.skip(gpu["reason"])
    assert gpu["status"] == "passed", gpu
    assert gpu["answers"] == EXPECTED


def test_gpu_known_answers():
    try:
        engine = CuDF()
    except GPUUnavailable as exc:
        pytest.skip(str(exc))
    verify(engine)


def test_seed_and_batch_boundaries(tmp_path):
    first, second = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    for path in (first, second):
        generate(path, 4096, 42)
        check_input(path)
    assert first.read_bytes() == second.read_bytes()
    assert 4096 <= first.stat().st_size < 4300
    assert b"".join(batches(first, 200)) == first.read_bytes()
    with pytest.raises(FileExistsError):
        generate(first, 4096, 12)


@pytest.mark.parametrize("content", ["", json.dumps(list(fixture())[1])])
def test_no_errors(tmp_path, content):
    path = tmp_path / "input.jsonl"
    path.write_text(content)
    check_input(path)
    assert analyze(DuckDB(), path, 100) == {"counts": [], "first": [], "top": []}


@pytest.mark.parametrize("bad", [
    "{", "{}", "null", '{"timestamp":"2026-01-01"}',
    json.dumps(dict(next(fixture()), timestamp="2026-02-30T00:00:00.000Z")),
    json.dumps(dict(next(fixture()), error_code=None)),
    json.dumps(dict(next(fixture()), status=True)),
    '{"status":200,' + json.dumps(next(fixture()))[1:],
])
def test_bad_input_reports_line(tmp_path, bad):
    path = tmp_path / "invalid.jsonl"
    path.write_text(json.dumps(next(fixture())) + "\n" + bad)
    with pytest.raises(ValueError, match="line 2"):
        check_input(path)


def test_cpu_benchmark(tmp_path):
    path = tmp_path / "data.jsonl"
    generate(path, 1000, 42)
    result = benchmark("cpu", path, 1024)
    assert len(result["engines"]["cpu"]["runs"]) == 6
    markdown = report(dict(result, seed=42))
    assert "Throughput" in markdown
    assert "Process CPU time per repeat" in markdown
    assert "ratio" not in markdown


def test_report_excludes_first_run_and_handles_missing_counters():
    runs = [dict(seconds=n, rss=50, cpu_seconds=n * 2, read_bytes=0)
            for n in (100, 3, 1, 4, 2, 5)]
    record = dict(status="passed", runs=runs, engine="duckdb", version="test")
    result = dict(bytes=10, seed=42, batch_bytes=20, python="3", system="test",
                  cpu="test", threads=1, ram=100, engines={"cpu": record})
    markdown = report(result)
    assert "Median of five repeats 3.0000 s" in markdown
    assert "Repeat range 1.0000–5.0000 s" in markdown
    assert "Process CPU time per repeat 2.0000–10.0000 s" in markdown
    assert "Linux storage reads per repeat 0–0 bytes" in markdown

    for run in runs:
        del run["cpu_seconds"]
        del run["read_bytes"]
    legacy = report(result)
    assert "Repeat range 1.0000–5.0000 s" in legacy
    assert "storage reads" not in legacy
    assert "Process CPU time" not in legacy


def test_mismatch_suppresses_speedup():
    record = dict(status="passed", runs=[dict(seconds=1, rss=50, vram=60)] * 6,
                  engine="example", version="test")
    result = dict(bytes=10, seed=42, batch_bytes=20, python="3", system="test",
                  cpu="test", threads=1, ram=100, engines={"cpu": record, "gpu": record},
                  comparison="mismatch")
    assert "ratio" not in report(result)
    assert "differed" in report(result)
