# CUDAOps

![CUDAOps shows a mountain landscape turning into Sobel edges, then compares DuckDB and cuDF on 10 GB and 20 GB of synthetic logs.](docs/assets/cudaops.gif)

**[Quick start](#quick-start) · [Architecture](#architecture) · [CUDA LogLab](#cuda-loglab) · [Benchmarks](#benchmarks) · [Kubernetes](#kubernetes) · [Static banner](docs/assets/cudaops.png)**

[![CI](https://img.shields.io/github/actions/workflow/status/dericsanandres/cudaops-platform/ci.yml?branch=main&label=CI&logo=githubactions&logoColor=white)](https://github.com/dericsanandres/cudaops-platform/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/dericsanandres/cudaops-platform?display_name=tag&color=91c93a)](https://github.com/dericsanandres/cudaops-platform/releases/latest)

I built CUDAOps to learn what happens around a CUDA kernel on a laptop GPU. How does a job reach the GPU? Can the CPU produce exactly the same answer? When does the time spent moving and parsing data outweigh the benefit of GPU execution?

| Experiment | What you can try | Stack |
| --- | --- | --- |
| [Image processing](#quick-start) | Upload a photo, follow the job through a queue and download a PNG of its edges. | Go, Redis Streams, C++, CUDA |
| [CUDA LogLab](#cuda-loglab) | Investigate synthetic HTTP failures and compare CPU and GPU answers across six dataset sizes. | Python, DuckDB, RAPIDS cuDF, Nsight Systems |

## Quick start

Run the image service from the repository root. The tested setup uses Docker Desktop with Compose v2 and the WSL2 backend. For GPU execution, follow the [Windows and WSL2 setup guide](docs/setup-wsl.md) to configure NVIDIA GPU access. Keep the display driver on Windows.

Choose one startup command. Use the default stack on a machine with a compatible NVIDIA GPU.

```bash
docker compose up --build
```

For CPU-only execution, include the Compose override.

```bash
docker compose -f compose.yaml -f compose.cpu.yaml up --build
```

See [the example environment file](.env.example) for configuration options. The API listens at `http://localhost:8080`. Prometheus runs on port `9090` and Grafana on port `3000`.

### Submit an image

In a second Bash terminal, use `curl` and `jq` to submit one PNG or JPEG up to 20 MiB. The example uses the static banner as input. Replace it with your own photo to try a different image.

```bash
(
  set -euo pipefail
  api=http://localhost:8080
  curl -fsS "$api/readyz"
  job=$(curl -fsS -F image=@docs/assets/cudaops.png -F device=auto "$api/v1/jobs")
  url="$api$(jq -er .status_url <<< "$job")"
  for attempt in {1..60}; do
    job=$(curl -fsS "$url")
    case "$(jq -r .status <<< "$job")" in
      succeeded)
        jq '{requested_device, used_device, fallback_used, queue_ms, processing_ms}' <<< "$job"
        curl -fsS "$url/result" -o edges.png
        exit 0
        ;;
      failed) jq . <<< "$job" >&2; exit 1 ;;
    esac
    sleep 1
  done
  echo "Still waiting for $url" >&2
  exit 1
)
```

Open `edges.png` to see the result. The banner uses green to highlight edges in the animation. The processor returns a grayscale edge map.

Use `device=cpu` or `device=cuda` to request a specific path. With `auto`, the worker falls back to CPU when CUDA is unavailable. An explicit CUDA request fails without a compatible device. A processing error after CUDA starts also fails the job.

## Architecture

The API writes the upload to shared storage and queues its metadata in Redis Streams. The worker reads the image, runs the Sobel processor and writes the result to the same volume. The API serves the PNG once the job succeeds.

```mermaid
flowchart LR
  Client[Client] -->|upload PNG or JPEG| API[Go API]
  API -->|write input| Storage[(Shared job storage)]
  API -->|enqueue job| Redis[(Redis Streams)]
  Redis --> Worker[Worker]
  Worker --> Select{Select device}
  Select -->|cuda or available auto| CUDA[CUDA Sobel processor]
  Select -->|cpu or fallback auto| CPU[CPU Sobel processor]
  CUDA -->|write result PNG| Storage
  CPU -->|write result PNG| Storage
  Client -->|poll status and retrieve result| API
  Prometheus[Prometheus] -.->|scrape| API
  Prometheus -.->|scrape| Worker
  Grafana[Grafana] -->|query| Prometheus
```

Prometheus scrapes the API and worker. The provisioned Grafana dashboard shows throughput, failures, queue latency, processing time and fallbacks. See the [worker failure runbook](docs/runbooks/worker-failures.md) for recovery steps.

## CUDA LogLab

LogLab runs independently of the image service. It reads synthetic JSON Lines and answers three questions about HTTP 5xx responses.

1. How many errors did each service return per UTC minute?
2. When did each service first return an error?
3. Which three application error codes occurred most often?

Start with the [CPU baseline](docs/workstreams/cuda-loglab/README.md#run-the-cpu-baseline) or [compare both engines](docs/workstreams/cuda-loglab/README.md#compare-with-the-gpu). The runner checks hand-calculated answers and merges partial results across batches so the input can exceed GPU memory.

## Benchmarks

I ran these experiments on an **ASUS TUF Gaming A16 FA608UM** with an AMD Ryzen 7 260 and an **NVIDIA GeForce RTX 5060 Laptop GPU with 8 GB of VRAM** under Ubuntu 24.04 on WSL2. The image processor targets `sm_120` (compute capability 12.0) and was validated with CUDA Toolkit 13.1.

### Sobel image processing

For one 4096 × 4096 image, CUDA achieved a **1.26× median speedup**. CPU had the lower p95. Timings include image decode, Sobel processing and PNG encoding, with one warm-up and 20 measured runs per device.

| Device | Median | p95 |
| --- | ---: | ---: |
| CPU | 6715.079 ms | **7613.211 ms** |
| CUDA | **5328.524 ms** | 8123.004 ms |

[Reproduce the image benchmark](docs/verification.md#honest-benchmark-record)

### Synthetic log analysis

DuckDB and cuDF returned identical answers at every size. Each time below is the median of five repeats after a separate first run. Lower is faster.

| Input | CPU · DuckDB | GPU · cuDF |
| --- | ---: | ---: |
| 100 MB | 0.380 s | **0.305 s** |
| 500 MB | **1.322 s** | 2.040 s |
| 1 GB | **2.746 s** | 3.734 s |
| 5 GB | 40.377 s | **32.298 s** |
| 10 GB | **26.461 s** | 35.193 s |
| 20 GB | 181.431 s | **147.802 s** |

At 20 GB, both engines counted **9,269,918** HTTP 5xx responses using 128 MB batches. DuckDB's repeats ranged from 63 to 281 seconds. The faster engine changed with input size, so this sweep leaves the crossover point open.

[Pooling and Parquet results](docs/workstreams/cuda-loglab/README.md#measured-results-on-the-rtx-5060-laptop) · [Full sweep and memory use](docs/workstreams/cuda-loglab/README.md#full-dataset-sweep) · [Batch tuning](docs/workstreams/cuda-loglab/README.md#choosing-a-gpu-batch-size) · [Nsight profiles](docs/workstreams/cuda-loglab/README.md#profile-a-gpu-pass-with-nsight-systems)

## Kubernetes

The [Helm deployment guide](docs/deploy-kubernetes.md) covers the API, worker, Redis, shared storage, GPU scheduling and optional Prometheus Operator resources. The chart defaults to the published v0.2.0 images.

- `ghcr.io/dericsanandres/cudaops-platform-api:0.2.0`
- `ghcr.io/dericsanandres/cudaops-platform-worker:0.2.0`

The [release notes](docs/releases/v0.2.0.md) and [verification record](docs/verification.md) include image digests and CPU-only kind acceptance.

## Verification and limits

- **Platform CI** runs Go race tests and vet, CPU processor tests, invalid-input and fallback checks, container smoke tests and Helm validation.
- **Local acceptance** covers byte-identical CPU and CUDA image output, PNG and JPEG uploads, worker interruption recovery, retry limits, Prometheus and Grafana. LogLab GPU benchmarks and profiles also run locally.
- **Deployment limits** include one image per worker at a time, a single Redis instance and no authentication, cancellation or retention policy. GPU scheduling in Kubernetes and Prometheus Operator alert routing remain unverified.

For development guidance, see [AGENTS.md](AGENTS.md) and the [Claude Code entry point](CLAUDE.md).

## License

[Platform license](LICENSE) · [CUDA LogLab license and attribution](docs/workstreams/cuda-loglab/LICENSE)

CUDAOps is an independent learning project and is not affiliated with, sponsored by, or endorsed by NVIDIA or ASUS. NVIDIA, GeForce, CUDA, ASUS, and TUF names and logos are trademarks of their respective owners.
