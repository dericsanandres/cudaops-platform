import json

import pytest

from loglab.benchmark import benchmark, report
from loglab.data import check_input, generate
from loglab.engines import CuDF, DuckDB, GPUUnavailable, analyze, batches, verify
from loglab.fixture import fixture


def test_cpu_known_answers():
    verify(DuckDB())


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
