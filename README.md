# Fine-Grained Storage Simulation and I/O Performance Analysis

## Prerequisites

- Python 3.10+ (standard library only — no external dependencies)

## How to Run

```bash
python3 storage_benchmark.py
```

The script will:
1. Generate 100,000 random sub-records (1–2 KB each, fixed seed for reproducibility)
2. Benchmark three storage strategies (Single Large File, Chunked Files, Individual Files)
3. Measure write, sequential-read, and random-read performance for each
4. Print a results table to stdout
5. Write a summary report to `report.md`

A temporary `benchmark_data/` directory is created during execution and cleaned up automatically.

## Output

- **stdout**: benchmark timings (total time and average latency per record)
- **report.md**: one-page summary with results table and discussion
