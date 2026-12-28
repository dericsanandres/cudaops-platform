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

## License

[MIT](LICENSE)
