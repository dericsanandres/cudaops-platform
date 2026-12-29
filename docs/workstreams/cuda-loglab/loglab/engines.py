"""Return the same compact, sorted answers from both engines."""

import io
import json
from collections import Counter
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory

from .fixture import EXPECTED, fixture


def batches(path, batch_bytes, annotate=nullcontext):
    with path.open("rb") as stream:
        while True:
            with annotate("loglab.read"):
                chunk = stream.read(batch_bytes)
                if not chunk:
                    return
                if not chunk.endswith(b"\n"):
                    chunk += stream.readline()
            yield chunk


class DuckDB:
    name = "duckdb"
    annotate = nullcontext

    def __init__(self):
        import duckdb

        self.version = duckdb.__version__
        self.connection = duckdb.connect()

    def partial(self, chunk):
        rows = self.connection.read_json(
            io.BytesIO(chunk), format="newline_delimited",
            columns={"timestamp": "VARCHAR", "service": "VARCHAR",
                     "status": "INTEGER", "error_code": "VARCHAR"},
        )
        return self.aggregate(rows)

    def parquet(self, path):
        yield self.aggregate(self.connection.read_parquet(str(path)))

    def aggregate(self, rows):
        return rows.query("logs", """
            SELECT service, left("timestamp", 16), error_code, count(*), min("timestamp")
            FROM logs WHERE status BETWEEN 500 AND 599
            GROUP BY 1, 2, 3
        """).fetchall()


class GPUUnavailable(RuntimeError):
    pass


class CuDF:
    name = "cudf"

    def __init__(self, annotate=nullcontext, allocator="default"):
        self.annotate = annotate
        try:
            import cupy
        except ImportError as exc:
            raise GPUUnavailable(str(exc)) from exc

        try:
            if cupy.cuda.runtime.getDeviceCount() == 0:
                raise GPUUnavailable("No CUDA devices detected")
            self.device = cupy.cuda.Device(0)
            self.runtime = cupy.cuda.runtime
            self.device.use()
            self.device.synchronize()
            self.gpu = cupy.cuda.runtime.getDeviceProperties(0)["name"].decode()
        except cupy.cuda.runtime.CUDARuntimeError as exc:
            # CUDA driver missing/insufficient (35) or no visible device (100).
            if exc.status not in (35, 100):
                raise
            raise GPUUnavailable(str(exc)) from exc
        if allocator == "pool":
            import rmm

            self.pool = rmm.mr.PoolMemoryResource(
                rmm.mr.CudaMemoryResource(), initial_pool_size=128 * 2**20
            )
            rmm.mr.set_current_device_resource(self.pool)
        try:
            import cudf
        except ModuleNotFoundError as exc:
            if exc.name != "cudf":
                raise
            raise GPUUnavailable(str(exc)) from exc
        self.cudf = cudf
        self.version = cudf.__version__

    def partial(self, chunk):
        with self.annotate("loglab.json"):
            frame = self.cudf.read_json(
                io.BytesIO(chunk), lines=True, engine="cudf", compression=None,
                dtype={"timestamp": "str", "service": "str", "error_code": "str",
                       "status": "int32", "latency_ms": "int64"},
            )
        return self.aggregate(frame)

    def parquet(self, path):
        from pyarrow.parquet import read_metadata

        groups = read_metadata(path).num_row_groups
        # Eight full groups hold 983,040 rows, close to a 128 MB JSONL batch.
        for start in range(0, groups, 8):
            with self.annotate("loglab.parquet"):
                frame = self.cudf.read_parquet(
                    str(path), row_groups=list(range(start, min(start + 8, groups))),
                    columns=["timestamp", "service", "status", "error_code"],
                )
            yield self.aggregate(frame)

    def aggregate(self, frame):
        with self.annotate("loglab.aggregate"):
            errors = frame[frame.status.between(500, 599)]
            if not len(errors):
                return []
            errors["minute"] = errors.timestamp.str.slice(0, 16)
            keys = ["service", "minute", "error_code"]
            grouped = errors.groupby(keys).agg({"status": "count", "timestamp": "min"})
            result = grouped.reset_index()[keys + ["status", "timestamp"]]
        with self.annotate("loglab.to_host"):
            columns = result.to_arrow().to_pydict()
        return zip(*columns.values())


def analyze(engine, path, batch_bytes):
    counts = Counter()
    codes = Counter()
    first = {}
    if path.suffix == ".parquet":
        partials = engine.parquet(path)
    else:
        partials = (engine.partial(chunk) for chunk in batches(path, batch_bytes, engine.annotate))
    for partial in partials:
        with engine.annotate("loglab.merge"):
            for service, minute, code, count, earliest in partial:
                counts[service, minute] += count
                codes[code] += count
                first[service] = min(first.get(service, earliest), earliest)
    if isinstance(engine, CuDF):
        engine.device.synchronize()
    ranking = sorted(codes, key=lambda code: (-codes[code], code))
    return {
        "counts": [[service, minute + "Z", counts[service, minute]]
                   for service, minute in sorted(counts)],
        "first": [[service, first[service]] for service in sorted(first)],
        "top": [[code, codes[code]] for code in ranking[:3]],
    }


def verify(engine):
    with TemporaryDirectory() as directory:
        path = Path(directory) / "fixture.jsonl"
        path.write_text("".join(json.dumps(row) + "\n" for row in fixture()))
        for batch_bytes in (1, path.stat().st_size):
            if analyze(engine, path, batch_bytes) != EXPECTED:
                raise ValueError(f"{engine.name} failed known answers at {batch_bytes} bytes")
