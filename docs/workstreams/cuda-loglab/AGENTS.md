# CUDA LogLab

## Scope

Focus Phase I on reproducible local CPU and GPU benchmarks. Keep the DuckDB baseline runnable without a GPU. Use synthetic logs for development and testing.

## Data handling

Keep generated inputs in `datasets/` and raw benchmark output in `results/`. Both directories are ignored. Never commit real service logs, credentials or machine-specific paths. Inspect staged files before committing.

## Verification

Check both implementations against known answers before comparing timings. Include a case where one service and minute span two batches. Report the engine actually used and record unavailable GPU checks as skipped.

From this directory, use the [setup instructions](README.md) and run `python -m pytest -q -rs` and `python -m loglab validate --engine cpu`. Repeat validation with `--engine both` in the GPU environment. Keep the CPU environment usable without RAPIDS.

Generate the seed-42 input once with `python -m loglab generate --size 100MB --seed 42`. Run `python -m loglab benchmark --size 100MB --engine cpu` and `python -m loglab report`. Check `git diff --check` and `git diff --cached --check` before delivery.
