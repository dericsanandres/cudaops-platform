# CUDA LogLab

Source by dericsanandres. Imported from [cuda-loglab at `bc2c0b3`](https://github.com/dericsanandres/cuda-loglab/tree/bc2c0b3057fc0f1145606556188bbfbed90b4d55).

When does a laptop GPU beat a CPU at investigating infrastructure logs?

CUDA LogLab is a personal experiment in local log analysis. The first benchmark will compare DuckDB on the CPU with RAPIDS cuDF on an NVIDIA GeForce RTX 5060 Laptop GPU with 8 GB of VRAM.

**Phase I is in planning.** This workstream contains the experiment design. There is no runnable benchmark or measured speedup yet.

## The first investigation

Imagine a deployment goes wrong. You have logs from several services and want to know which service started returning errors first and when the failures spread.

Given the same synthetic JSON Lines files, both engines will answer three questions.

1. How many HTTP 5xx responses did each service return in each UTC minute?
2. When did each service first return a 5xx response?
3. Which three error codes occurred most often across those responses?

The first error is a lead for investigation. Establishing the cause requires more evidence.

## Phase I benchmark

| Step | Plan |
| --- | --- |
| Generate | Start with a small, deterministic fixture with known answers. Scale to 100 MB, 500 MB, 1 GB, 5 GB, 10 GB and 20 GB of synthetic logs. |
| Validate | Check both engines against the fixture, then compare sorted results at every size. Break frequency ties by error code. |
| Measure | Time the full path from opening the input to returning the answers. Include parsing, data transfers and merging results across batches. |
| Repeat | Report the first run separately from the median of five repeat runs. Record peak RAM and VRAM, batch size, software versions and hardware. |
| Explain | Identify where the GPU saves time, where the CPU wins and which workloads hit memory limits. Publish mismatches and failed runs alongside successful results. |

Use batches for inputs that exceed available memory. Keep raw logs and generated datasets local. Publish only reproducible commands, synthetic examples and aggregate results.

## First milestone

- [ ] Define the JSON Lines fields and hand-check the expected answers for one small fixture.
- [ ] Implement the DuckDB baseline.
- [ ] Implement the cuDF version and verify that batching preserves the answers.
- [ ] Run the comparison and publish the results.

Later experiments may include custom CUDA kernels, an interactive timeline and offline investigation summaries. The benchmark will guide which ones are worth building.

## License

[MIT](LICENSE)
