# CUDA LogLab

## Scope

Focus Phase I on reproducible local CPU and GPU benchmarks. Keep the DuckDB baseline runnable without a GPU. Use synthetic logs for development and testing.

## Data handling

Keep generated inputs in `datasets/` and raw benchmark output in `results/`. Both directories are ignored. Never commit real service logs, credentials or machine-specific paths. Inspect staged files before committing.

## Verification

Check both implementations against known answers before comparing timings. Include a case where one service and minute span two batches. Report the engine actually used and record unavailable GPU checks as skipped.

This workstream currently contains documentation only. Run `git diff --check` for unstaged edits and `git diff --cached --check` for staged edits. Add verified setup, test and benchmark commands here as the implementation lands.
