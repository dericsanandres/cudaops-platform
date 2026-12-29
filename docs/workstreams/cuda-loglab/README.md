# CUDA LogLab

Source by dericsanandres. Imported from [cuda-loglab at `bc2c0b3`](https://github.com/dericsanandres/cuda-loglab/tree/bc2c0b3057fc0f1145606556188bbfbed90b4d55).

When does a laptop GPU beat a CPU at investigating infrastructure logs?

CUDA LogLab compares DuckDB on the CPU with RAPIDS cuDF on the GPU using the same synthetic HTTP logs. The target machine has an NVIDIA GeForce RTX 5060 Laptop GPU with 8 GB of VRAM.

## Run the CPU baseline

Use Python 3.12 on Linux or Ubuntu 24.04 under WSL2. From the platform root, create an isolated environment and keep generated files on the Linux filesystem. These examples use [uv](https://docs.astral.sh/uv/).

```bash
cd docs/workstreams/cuda-loglab
export LOGLAB_HOME="$HOME/.local/share/cudaops-loglab"
uv venv --python 3.12 "$LOGLAB_HOME/cpu"
source "$LOGLAB_HOME/cpu/bin/activate"
uv pip install -r requirements.txt
python -m pytest -q -rs
python -m loglab validate --engine cpu
python -m loglab generate --size 100MB --seed 42
python -m loglab benchmark --size 100MB --engine cpu
python -m loglab report
```

Reuse existing inputs. Generation refuses to overwrite a dataset. Set the same `LOGLAB_HOME` in each shell. By default the CLI uses this workstream directory. Inputs live in `datasets/` and timestamped JSON runs in `results/`. The report command writes a Markdown summary beside the latest JSON run.

## Compare with the GPU

Check `nvidia-smi` inside WSL and confirm [RAPIDS compatibility](https://docs.rapids.ai/install/) with CUDA 13. From the same directory, use a separate environment and the existing input.

```bash
uv venv --python 3.12 "$LOGLAB_HOME/gpu"
source "$LOGLAB_HOME/gpu/bin/activate"
uv pip install -r requirements-gpu.txt
python -m pytest -q -rs
python -m loglab validate --engine both
python -m loglab benchmark --size 100MB --engine both
python -m loglab report
```

An unavailable GPU is reported as skipped (exit 2). Execution failures and mismatches return exit 1. Only matching answers qualify for a speedup calculation. Use `--engine gpu` for a standalone cuDF run. Try `--batch-mb 32` if GPU memory is tight. The default is 128 decimal MB, extended through the last complete line.

To scale up, replace `100MB` in both generation and benchmarking commands with `500MB`, `1GB`, `5GB`, `10GB` or `20GB`. Generate one size at a time. Check free space on both the WSL and Windows disks. A custom seed must match across commands.

## Compare memory pooling and Parquet

Use the GPU environment above. JSON Lines and the default cuDF allocator remain the defaults. Run `convert` once per input. It validates the JSON Lines, then writes Snappy Parquet and a checksum manifest beside it. It refuses to replace either file. Keep the original input for verification.

```bash
python -m loglab benchmark --size 100MB --engine both --allocator pool
python -m loglab convert --size 100MB
python -m loglab benchmark --size 100MB --engine both --format parquet
python -m loglab benchmark --size 100MB --engine both --format parquet --allocator pool
python -m loglab report
```

The pool starts with 128 MiB of device memory and can grow. RMM retains memory for reuse until the process exits. Choose `--engine gpu` or `both` for pooling. The CPU environment also supports Parquet conversion and CPU benchmarks without RAPIDS.

DuckDB scans Parquet directly. cuDF reads the four query columns in groups of up to eight row groups (normally 983,040 rows). Use `--batch-mb` only with JSON Lines. Throughput uses the original JSON byte count for both formats. Conversion time covers DuckDB reading JSON and writing Parquet, excluding validation, checksums and engine startup. The CLI checks both files against the manifest before timing. Use trusted local datasets and manifests.

### Reproduce the comparison

Use seed 42. Generate missing inputs before running this loop. The study converts missing Parquet files and reuses verified conversions. It needs a GPU and space for two CUDA contexts. A failed answer check stops the study.

```bash
for size in 100MB 1GB 5GB; do
  python -m loglab.study --size "$size" || break
done
```

Each size starts separate processes for DuckDB, default cuDF and pooled cuDF. They run one at a time, first on JSON Lines and then on Parquet in that order. Each subsequent round reverses the entire sequence. All six cases must match the first DuckDB JSON result on warm-up and five repeats. The study prints median seconds and saves individual samples and answers to `results/study-*.json`. Its device-wide memory samples include both resident GPU processes. Use isolated benchmark commands above for memory comparisons.

To compare allocation counts, repeat the [Nsight capture](#profile-a-gpu-pass-with-nsight-systems) with `--allocator pool` after `--batch-mb 128` and a fresh output directory. Compare `cuda_api_sum` for the two captures. Use `--format parquet` in place of `--batch-mb 128` to profile Parquet against a DuckDB JSON reference.

### Measured results on the RTX 5060 laptop

On December 29, 2026, DuckDB 2.0.1 and cuDF 26.12.00 ran under WSL2 with Python 3.12.3. All three answers matched for every pass in the table. Each cell is the median of five timed repeats in seconds, excluding the first pass. Lower is better.

| JSON input | DuckDB JSON | cuDF JSON | Pooled cuDF JSON | DuckDB Parquet | cuDF Parquet | Pooled cuDF Parquet | Convert once |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 100 MB | 0.2549 | 0.2772 | 0.2353 | 0.0159 | 0.0579 | 0.0414 | 0.2985 |
| 1 GB | 3.4859 | 3.8649 | 3.0228 | 0.1305 | 0.7535 | 0.5088 | 2.3191 |
| 5 GB | 35.3949 | 41.1567 | 37.4788 | 0.7514 | 3.8189 | 2.3589 | 43.9810 |

**1 GB median query time** (each full block is approximately 0.1 seconds)

```text
DuckDB JSON          ███████████████████████████████████      3.49 s
cuDF JSON            ███████████████████████████████████████  3.86 s
Pooled cuDF JSON     ██████████████████████████████           3.02 s
DuckDB Parquet       █                                        0.13 s
cuDF Parquet         ████████                                 0.75 s
Pooled cuDF Parquet  █████                                    0.51 s
```

Pooling shortened the median 1 GB JSON pass by 22%. Default cuDF took 3.66–4.94 s and pooled cuDF took 2.70–3.09 s. The corresponding sampled device memory peaks were 1,705 and 2,125 MiB. These samples include other allocations and can miss short peaks. The pool can retain allocations from JSON while reading Parquet.

In separate Nsight Systems captures of the warmed 1 GB JSON pass, default cuDF made 2,056 calls each to `cudaMalloc` and `cudaFree`. Pooled cuDF made zero calls to either during capture. Each trace recorded 1,800 GPU kernels and matched DuckDB. The pool was initialized before capture. This comparison counts runtime calls and does not establish how much elapsed time each call saved.

**When does conversion pay off?** Divide the one-time conversion cost by the median seconds saved per query on the same engine and round up. At 100 MB the estimate is two queries for all three configurations. At 1 GB it is one. For example, DuckDB needed about 2.45 seconds to convert and query once, against 3.49 seconds to read JSON directly. The 1 GB source became a 60.8 MB Parquet file. These estimates assume repeated identical queries and exclude validation, checksum reads and startup. They compare complete reader implementations, including different batching and column selection.

At 5 GB the same calculation gives two queries for each configuration. Treat this estimate cautiously. The single 5 GB conversion overlapped an earlier benchmark and input validation, which could inflate its cost. The timed study ran separately. DuckDB on Parquet had the lowest median at every size tested here.

**5 GB JSON repeat ranges** (seconds, rounded)

```text
                    0        10        20        30        40        50
DuckDB                                             |---●-----------|       31.1–47.2
cuDF                                            |------------●-----------| 28.0–52.9
Pooled cuDF                        |---------------------●-----------|     15.0–49.2
```

Dots mark medians. The overlapping ranges leave the 5 GB effect of pooling uncertain. Default cuDF recorded between zero and 3.92 GB of Linux storage reads per repeat. This machine had 7.4 GiB of WSL memory. With that much timing variation, the study stopped before 10 GB and 20 GB. The earlier JSON-only sweep below uses a different protocol.

### Investigate the 5 GB timing spread

On December 29, 2026, three separate conversions of the same seed-42 JSON input took **21.65, 23.46 and 24.24 seconds** with no other LogLab job running. Each used a fresh temporary destination and the standard conversion timer after the source checksum read. DuckDB returned the original study answers for each output. Substituting 23.46 s for the overlapping 43.98 s conversion changes the estimated break-even point from two queries to one for all three configurations at their original medians. The fastest JSON repeats can still favor querying the source directly.

To isolate the file cache, run pooled cuDF alone at 128 MB with one warm-up. Before each pass, either read the file sequentially in 8 MB chunks (P) or ask Linux to discard only that file's cached pages with `POSIX_FADV_DONTNEED` (D). Use D P P D D P P D. Exclude preparation and check each result against DuckDB on the verified Parquet file. Sum host elapsed time in the existing `loglab.read` and `loglab.json` ranges using `time.perf_counter()`. These intervals include allocations and waits.

| Preparation | Linux storage reads per pass | Total seconds, in run order within group | Read range (s) | JSON range (s) |
| --- | ---: | --- | ---: | ---: |
| Discard | 5 GB | 24.04, 21.70, 20.95, 15.83 | 7.94–16.66 | 6.27–6.67 |
| Pre-read | 0 GB | 31.17, 11.64, 12.18, 11.91 | 5.00–23.71 | 5.88–6.46 |

All answers matched. The slowest pass read zero bytes from storage. Its read stage alone took 23.71 seconds. Preparing the cache helped the median but could not explain that outlier.

A separate read-only test scanned the cached source in 128 MB chunks. It alternated Python `read` and `readinto` in the order fresh, reuse, reuse, fresh, repeated twice. Each scan consumed the full file with zero Linux storage reads. Fresh chunks took 2.18–5.62 s and about 1.22 million minor page faults per scan. Reading into one preallocated byte array took 0.84–0.92 s and zero to two minor faults. This test excluded line handling and GPU analysis.

#### Test buffer reuse through cuDF

An in-memory prototype compared the existing reader with a reusable `io.BytesIO` on the same pooled GPU. The prototype preallocated 128 MB plus 1,024 bytes per pass, filled the first 128 MB through `readinto` on a writable view, released the view, appended the remainder of the line when needed, truncated to the valid length and rewound before passing the buffer directly to cuDF. The same buffer served the next batch after aggregation. This changes both the file read and the handoff to cuDF.

Pre-read the source before every pass. Warm each reader once, then use the same alternating order as the read-only test. All ten analyses matched the DuckDB reference and recorded zero storage reads. Timings exclude the pre-read.

| Reader | Four timed passes (s) | Median (s) | Read range (s) | JSON range (s) |
| --- | --- | ---: | ---: | ---: |
| Existing | 12.022, 11.928, 17.835, 11.492 | 11.975 | 4.96–10.70 | 5.79–6.27 |
| Reusable buffer | 4.200, 4.381, 4.408, 5.036 | 4.395 | 0.72–0.77 | 2.96–3.09 |

The prototype reduced median analysis time by **63%** in this cached trial. The earlier mixed-engine study included storage reads and multiple resident processes. Its timings cannot serve as the baseline for this comparison. The default reader remains unchanged. Test uncached reads, batch boundaries and repeated buffer use across cuDF versions before adopting the prototype.

## The first investigation

Imagine a deployment goes wrong. You have logs from several services and want to know which service started returning errors first and when the failures spread.

Given the same synthetic JSON Lines files, both engines will answer three questions.

1. How many HTTP 5xx responses did each service return in each UTC minute?
2. When did each service first return a 5xx response?
3. Which three error codes occurred most often across those responses?

The first error is a lead for investigation. Establishing the cause requires more evidence.

Each line is a JSON object. For example:

```json
{"timestamp":"2026-01-01T10:15:30.123Z","service":"payment","status":503,"error_code":"DB_TIMEOUT","latency_ms":1520}
```

The generator emits 250 events per simulated second. An hourly surge starts at payment and reaches api-gateway, auth, inventory and notification at one-minute intervals. Each timestamp is UTC with millisecond precision. The query counts HTTP 500–599 responses and ranks their application error codes by descending count, then alphabetically. Services without a 5xx response are omitted.

## Phase I benchmark

| Step | Plan |
| --- | --- |
| Generate | Start with a small, deterministic fixture with known answers. Scale to 100 MB, 500 MB, 1 GB, 5 GB, 10 GB and 20 GB of synthetic logs. |
| Validate | Check both engines against the fixture, then compare sorted results at every size. Break frequency ties by error code. |
| Measure | Time the full path from opening the input to returning the answers. Include parsing, data transfers and merging results across batches. |
| Repeat | Report the first run separately from the median of five repeat runs. Record peak RAM and VRAM, batch size, software versions and hardware. |
| Explain | Identify where the GPU saves time, where the CPU wins and which workloads hit memory limits. Publish mismatches and failed runs alongside successful results. |

Use batches for inputs that exceed available memory. Keep raw logs and generated datasets local. Publish only reproducible commands, synthetic examples and aggregate results.

## Reading the results

The runner checks the input once before starting a fresh process per engine. Each engine checks a hand-calculated example in one batch and one record at a time. The first measured run therefore uses an initialized engine and may benefit from the filesystem cache. Each timed run reopens and parses the dataset, groups records, transfers partial results to the host and merges the answers. A CPU/GPU median ratio above 1 means the GPU was faster.

Memory samples are taken at approximately 10 ms intervals. RSS covers the engine process. VRAM covers the entire device including other applications. Short peaks can be missed.

Read the median alongside the fastest and slowest repeats. The JSON records each pass separately. Process CPU time sums work across threads and can exceed elapsed time. Linux storage reads count bytes the kernel attributes to the process fetching data from storage. A cached input can show zero bytes even when the engine parses the entire file. Reports omit counters unavailable on the host or absent from older runs.

## Recorded 100 MB comparison

On 2026-12-28, DuckDB 2.0.1 and cuDF 26.12.0 analyzed the same seed-42 dataset (100,000,045 bytes) under WSL2 with Python 3.12.3, an AMD Ryzen 7 260, 16 logical CPUs, 7.4 GiB of WSL RAM and an RTX 5060 Laptop GPU. All three answers matched across engines and batch sizes.

| Engine | Batch target | First run | Median of five | Throughput | Peak RSS | Peak VRAM |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| DuckDB | 32 MB | 0.5674 s | 0.2943 s | 339.76 MB/s | 695.3 MiB | — |
| cuDF | 32 MB | 2.5060 s | 0.4002 s | 249.87 MB/s | 948.5 MiB | 1265.4 MiB |
| DuckDB | 128 MB | 0.4519 s | 0.3071 s | 325.64 MB/s | 737.8 MiB | — |
| cuDF | 128 MB | 0.4177 s | 0.2647 s | 377.81 MB/s | 1018.0 MiB | 1537.4 MiB |

DuckDB had the lower median with four batches. cuDF had the lower median with one batch (1.16× CPU/GPU ratio). An earlier single-batch trial using automatic compression detection favored DuckDB (0.75×). The winner varied between trials, so these results leave the crossover size open.

## Full dataset sweep

On 2026-12-28, the same laptop and software ran all six sizes with seed 42 and 128 MB batches. DuckDB ran first at each size. Both engines returned identical answers to all three queries at every size, including 9,269,918 HTTP 5xx responses at 20 GB.

cuDF had the lower median at 100 MB, 5 GB and 20 GB. DuckDB led at 500 MB, 1 GB and 10 GB. The lead changed several times, so this sweep establishes no reliable crossover size.

Each row covers one first run and five repeats. The range and median use the repeats. Throughput uses the actual byte count and median time. Memory columns show sampled peaks in MiB.

| Input | Engine | First (s) | Median (s) | Repeat range (s) | MB/s | RSS | Device VRAM |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 100 MB | DuckDB | 0.628 | 0.380 | 0.284–0.485 | 263.0 | 827.7 | — |
| 100 MB | cuDF | 0.544 | 0.305 | 0.293–0.314 | 327.5 | 1015.4 | 1537.4 |
| 500 MB | DuckDB | 1.928 | 1.322 | 1.171–1.810 | 378.3 | 905.0 | — |
| 500 MB | cuDF | 1.777 | 2.040 | 1.963–2.568 | 245.1 | 1072.1 | 1703.4 |
| 1 GB | DuckDB | 5.369 | 2.746 | 2.547–3.872 | 364.1 | 947.9 | — |
| 1 GB | cuDF | 4.060 | 3.734 | 3.499–6.086 | 267.8 | 1073.1 | 1703.4 |
| 5 GB | DuckDB | 47.388 | 40.377 | 38.248–42.550 | 123.8 | 973.7 | — |
| 5 GB | cuDF | 50.873 | 32.298 | 31.025–45.638 | 154.8 | 1090.5 | 1703.4 |
| 10 GB | DuckDB | 27.354 | 26.461 | 26.112–26.796 | 377.9 | 999.2 | — |
| 10 GB | cuDF | 35.319 | 35.193 | 35.045–35.606 | 284.1 | 1109.4 | 1703.4 |
| 20 GB | DuckDB | 328.105 | 181.431 | 63.027–281.449 | 110.2 | 1046.2 | — |
| 20 GB | cuDF | 126.234 | 147.802 | 145.768–179.284 | 135.3 | 1074.1 | 1703.4 |

The first 20 GB attempt ended when the terminal session stopped. The table uses a complete retry on the same input. cuDF's median was 1.23× faster by the CPU/GPU time ratio, but DuckDB's repeats ranged from 63 to 281 seconds. DuckDB also finished 10 GB sooner than 5 GB. The measurements do not isolate the cause of this variation.

To reproduce the sweep after GPU setup, reuse any existing seed-42 files and generate missing sizes. Allow about 38 GB for the six inputs.

```bash
for size in 100MB 500MB 1GB 5GB 10GB 20GB; do
  if [ ! -f "${LOGLAB_HOME:-.}/datasets/logs-${size}-42.jsonl" ]; then
    python -m loglab generate --size "$size" --seed 42 || break
  fi
  python -m loglab benchmark --size "$size" --engine both --seed 42 --batch-mb 128 || break
  python -m loglab report || break
done
```

## Choosing a GPU batch size

Start with **128 MB** on this laptop. On the 5 GB input it beat 512 MB in four of five rounds and used about half the sampled device memory. For the 1 GB input, 512 MB beat 128 MB in all five rounds and reduced median time by 4.3%. The larger setting is worth trying when that small gain justifies the extra memory.

With the GPU environment active and the 1 GB seed-42 input available, run the larger batch size with:

```bash
python -m loglab benchmark --size 1GB --seed 42 --engine gpu --batch-mb 512
python -m loglab report
```

### Batch trials on 2026-12-28

These trials used the same laptop, software and seed as the full sweep. For each input, a single process checked the fixture, computed the DuckDB reference with 128 MB batches, then reused one cuDF engine across batch settings. All 42 GPU passes matched the reference. Each row excludes the first pass from the timing range and median. The peak includes all six passes.

| Input | Batch | First (s) | Median (s) | Five repeats (s) | Device VRAM (MiB) |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 GB | 64 MB | 4.620 | 4.326 | 3.776–4.506 | 1411 |
| 1 GB | 128 MB | 3.692 | 3.353 | 3.259–7.351 | 1703 |
| 1 GB | 256 MB | 3.486 | 3.292 | 3.060–3.438 | 2285 |
| 1 GB | 512 MB | 3.633 | 3.209 | 2.443–3.714 | 3463 |
| 5 GB | 128 MB | 39.744 | 19.994 | 14.370–43.225 | 1703 |
| 5 GB | 256 MB | 46.864 | 36.596 | 13.911–43.615 | 2285 |
| 5 GB | 512 MB | 40.518 | 27.797 | 20.514–44.287 | 3463 |

Batch order varied between rounds to limit the effect of changes over time. To reproduce the order, call `loglab.benchmark.measure` once per entry using the same engine and multiply each MB value by 1,000,000. The first row is the initial pass per setting.

| Round | 1 GB order (MB) | 5 GB order (MB) |
| --- | --- | --- |
| Initial | 64, 128, 256, 512 | 256, 128, 512 |
| 1 | 128, 512, 64, 256 | 128, 256, 512 |
| 2 | 256, 64, 512, 128 | 512, 256, 128 |
| 3 | 64, 128, 256, 512 | 256, 512, 128 |
| 4 | 512, 256, 128, 64 | 128, 512, 256 |
| 5 | 128, 256, 512, 64 | 512, 128, 256 |

### Timing variability

In the earlier 20 GB sweep, DuckDB's five repeats fell from 281.45 to 63.03 seconds in consecutive runs before cuDF started. The fixed CPU-first order makes changing machine conditions a possible influence on the observed ratio.

In the 5 GB batch trials, the fastest and slowest 256 MB repeats both recorded zero Linux storage reads. Process CPU time rose from 13.48 to 45.72 seconds between those two samples. Storage reads alone cannot explain that spread. These counters cover the whole process and do not isolate CPU frequency, GPU clocks or individual parsing and transfer costs. Treat the batch choices as local observations.

## Profile a GPU pass with Nsight Systems

Use the GPU environment, a generated seed-42 input and [Nsight Systems](https://docs.nvidia.com/nsight-systems/UserGuide/) on the WSL path. Run from this workstream directory. The command below creates a new trace directory under the local results folder.

```bash
export LOGLAB_HOME="${LOGLAB_HOME:-$PWD}"
mkdir -p "$LOGLAB_HOME/results"
traces=$(mktemp -d "$LOGLAB_HOME/results/nsys-XXXXXX")
nsys profile --sample=none --cpuctxsw=none --trace=cuda,nvtx \
  --capture-range=cudaProfilerApi --capture-range-end=stop --export=sqlite \
  -o "$traces/loglab" python -m loglab profile --size 1GB --batch-mb 128
nsys stats --report nvtx_sum,nvtx_kern_sum:base,cuda_gpu_kern_sum:base,cuda_gpu_mem_time_sum,cuda_api_sum \
  "$traces/loglab.sqlite"
```

The `profile` command checks the input, verifies both engines on the fixture and computes a DuckDB reference with 128 MB batches. It checks a full cuDF warm-up before starting capture and checks the recorded pass afterward. Accept a trace only when both passes match. The `.nsys-rep` file opens in the Nsight Systems timeline. The SQLite export supports offline analysis.

Use the `loglab.analysis` duration as the denominator for host stage percentages. Nested NVTX ranges overlap with their parents. GPU kernel and copy durations can overlap host work, so adding them to wall time would double-count work. Use the ordinary benchmark for speed comparisons.

### Where the 1 GB pass spent time

On 2026-12-28, Nsight Systems 2026.5.2 captured the seed-42 input on the same WSL2 laptop. The order was 128, 512, 512 and 128 MB. A documentation check overlapped the last capture, so a clean rerun replaces it below. All five captures and their warm-ups matched DuckDB.

JSON ingestion occupied 59–63% of elapsed time and reading complete batches occupied 28–35%. The JSON range includes input wrapping, cuDF parsing, allocation, transfers and waits. The read range includes buffer allocation and cached file access. The table shows host ranges in milliseconds. The total also includes work outside those ranges, such as final synchronization and sorting.

| Batch | Total | Read | JSON | Filter and group | Convert to host | Merge |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 128 MB | 3129.62 | 880.58 | 1979.02 | 157.01 | 23.22 | 6.87 |
| 512 MB | 2827.46 | 899.79 | 1787.98 | 57.04 | 9.37 | 6.42 |
| 512 MB | 2651.89 | 939.91 | 1575.92 | 58.80 | 6.74 | 6.39 |
| 128 MB | 3384.94 | 1124.26 | 2006.09 | 142.18 | 21.96 | 6.95 |

Across these four captures, GPU kernels totaled 378–413 ms per pass. Nsight attributed 99.0–99.4% of that kernel time to launches within `loglab.json`. Host-to-device copies totaled 124–158 ms, while device-to-host copies took about 1 ms or less. The small aggregated result was cheap to return.

Each 128 MB pass made 2,056 calls each to `cudaMalloc` and `cudaFree`, compared with 514 each at 512 MB. Combined host time in those calls fell from about 1.05 s to 0.75–0.76 s. Those calls can include waits. The traces point to allocation reuse during ingestion as a candidate for a controlled experiment.

## License

[MIT](LICENSE)
