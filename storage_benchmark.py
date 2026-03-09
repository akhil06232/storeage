#!/usr/bin/env python3
"""
Fine-Grained Storage Simulation and I/O Performance Analysis

Generates 100,000 sub-records (1-2 KB each) and benchmarks three storage
strategies with sequential and random read patterns.

Usage:
    python3 storage_benchmark.py
"""

import json
import os
import random
import shutil
import time


# ------------------------------------------------------------------------------
# Configuration
# ------------------------------------------------------------------------------
NUM_RECORDS = 100_000
MIN_RECORD_SIZE = 1024          # 1 KB
MAX_RECORD_SIZE = 2048          # 2 KB
CHUNK_SIZE = 1000               # records per chunk file
RANDOM_READ_COUNT = 1000
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "benchmark_data")


def safe_rmtree(path: str, retries: int = 5, delay: float = 0.2) -> None:
    """Best-effort recursive delete with retries for transient Windows locks."""
    if not os.path.exists(path):
        return

    last_exc = None
    for _ in range(retries):
        try:
            shutil.rmtree(path)
            return
        except (PermissionError, OSError) as exc:
            last_exc = exc
            time.sleep(delay)

    # Re-raise after retries so real cleanup failures are still visible.
    if last_exc is not None:
        raise last_exc

# ------------------------------------------------------------------------------
# Data generation
# ------------------------------------------------------------------------------
def generate_records(seed=42):
    """Generate NUM_RECORDS random-byte records of 1-2 KB (reproducible)."""
    rng = random.Random(seed)
    records = []
    for _ in range(NUM_RECORDS):
        size = rng.randint(MIN_RECORD_SIZE, MAX_RECORD_SIZE)
        records.append(rng.randbytes(size))
    return records

# ------------------------------------------------------------------------------
# Storage strategy interface
# ------------------------------------------------------------------------------
class StorageStrategy:
    """Base class for storage strategies."""

    name: str

    def __init__(self, base_dir: str):
        self.base_dir = base_dir
        os.makedirs(base_dir, exist_ok=True)

    def write(self, records: list[bytes]) -> None:
        raise NotImplementedError

    def read_sequential(self) -> list[bytes]:
        raise NotImplementedError

    def read_random(self, indices: list[int]) -> list[bytes]:
        raise NotImplementedError

    def cleanup(self) -> None:
        if os.path.exists(self.base_dir):
            shutil.rmtree(self.base_dir)


# ------------------------------------------------------------------------------
# Strategy 1: Single Large File
# ------------------------------------------------------------------------------
class SingleLargeFile(StorageStrategy):
    name = "Single Large File"

    def __init__(self, base_dir: str):
        super().__init__(base_dir)
        self.data_path = os.path.join(base_dir, "single_file.bin")
        self.index_path = os.path.join(base_dir, "single_file.idx")
        self.index: list[tuple[int, int]] = []

    def write(self, records):
        offset = 0
        self.index = []
        with open(self.data_path, "wb") as f:
            for rec in records:
                f.write(rec)
                self.index.append((offset, len(rec)))
                offset += len(rec)
        with open(self.index_path, "w") as f:
            json.dump(self.index, f)

    def _load_index(self):
        if not self.index:
            with open(self.index_path) as f:
                self.index = [tuple(e) for e in json.load(f)]

    def read_sequential(self):
        self._load_index()
        results = []
        with open(self.data_path, "rb") as f:
            for offset, size in self.index:
                f.seek(offset)
                results.append(f.read(size))
        return results

    def read_random(self, indices):
        self._load_index()
        results = []
        with open(self.data_path, "rb") as f:
            for i in indices:
                offset, size = self.index[i]
                f.seek(offset)
                results.append(f.read(size))
        return results


# ------------------------------------------------------------------------------
# Strategy 2: Chunked Files (1000 records per file)
# ------------------------------------------------------------------------------
class ChunkedFiles(StorageStrategy):
    name = "Chunked Files"

    def __init__(self, base_dir: str):
        super().__init__(base_dir)
        self.index_path = os.path.join(base_dir, "chunked.idx")
        self.index: list[tuple[int, int, int]] = []  # (chunk_id, offset, size)

    def _chunk_path(self, chunk_id: int) -> str:
        return os.path.join(self.base_dir, f"chunk_{chunk_id:03d}.bin")

    def write(self, records):
        self.index = []
        num_chunks = (len(records) + CHUNK_SIZE - 1) // CHUNK_SIZE
        for chunk_id in range(num_chunks):
            start = chunk_id * CHUNK_SIZE
            end = min(start + CHUNK_SIZE, len(records))
            offset = 0
            with open(self._chunk_path(chunk_id), "wb") as f:
                for rec in records[start:end]:
                    f.write(rec)
                    self.index.append((chunk_id, offset, len(rec)))
                    offset += len(rec)
        with open(self.index_path, "w") as f:
            json.dump(self.index, f)

    def _load_index(self):
        if not self.index:
            with open(self.index_path) as f:
                self.index = [tuple(e) for e in json.load(f)]

    def read_sequential(self):
        self._load_index()
        results = []
        # Group reads by chunk to minimise file opens
        current_chunk_id = -1
        fh = None
        for chunk_id, offset, size in self.index:
            if chunk_id != current_chunk_id:
                if fh:
                    fh.close()
                fh = open(self._chunk_path(chunk_id), "rb")
                current_chunk_id = chunk_id
            fh.seek(offset)
            results.append(fh.read(size))
        if fh:
            fh.close()
        return results

    def read_random(self, indices):
        self._load_index()
        results = []
        for i in indices:
            chunk_id, offset, size = self.index[i]
            with open(self._chunk_path(chunk_id), "rb") as f:
                f.seek(offset)
                results.append(f.read(size))
        return results


# ------------------------------------------------------------------------------
# Strategy 3: Individual Files (one per record)
# ------------------------------------------------------------------------------
class IndividualFiles(StorageStrategy):
    name = "Individual Files"

    def __init__(self, base_dir: str):
        super().__init__(base_dir)
        self.records_dir = os.path.join(base_dir, "records")
        os.makedirs(self.records_dir, exist_ok=True)

    def _record_path(self, idx: int) -> str:
        return os.path.join(self.records_dir, f"record_{idx:06d}.bin")

    def write(self, records):
        # Recreate record directory for each run to avoid stale/partial data
        # from interrupted executions.
        if os.path.exists(self.records_dir):
            shutil.rmtree(self.records_dir)
        os.makedirs(self.records_dir, exist_ok=True)
        for i, rec in enumerate(records):
            with open(self._record_path(i), "wb") as f:
                f.write(rec)

    def read_sequential(self):
        results = []
        for i in range(NUM_RECORDS):
            with open(self._record_path(i), "rb") as f:
                results.append(f.read())
        return results

    def read_random(self, indices):
        results = []
        for i in indices:
            with open(self._record_path(i), "rb") as f:
                results.append(f.read())
        return results


# ------------------------------------------------------------------------------
# Benchmarking harness
# ------------------------------------------------------------------------------
def benchmark(label: str, func, num_records: int):
    """Time a callable, return (result, total_seconds, avg_latency_ms)."""
    start = time.perf_counter()
    result = func()
    elapsed = time.perf_counter() - start
    avg_ms = (elapsed / num_records) * 1000
    return result, elapsed, avg_ms


def run_benchmarks():
    # Ensure a clean state
    if os.path.exists(DATA_DIR):
        safe_rmtree(DATA_DIR)
    os.makedirs(DATA_DIR)

    print("Generating 100,000 sub-records (1-2 KB each) ...")
    t0 = time.perf_counter()
    records = generate_records()
    gen_time = time.perf_counter() - t0
    total_bytes = sum(len(r) for r in records)
    print(f"  Generated in {gen_time:.2f}s  |  Total data: {total_bytes / 1e6:.1f} MB\n")

    # Random indices for the random-read phase (fixed seed for reproducibility)
    rng = random.Random(123)
    random_indices = rng.sample(range(NUM_RECORDS), RANDOM_READ_COUNT)

    strategies: list[StorageStrategy] = [
        SingleLargeFile(os.path.join(DATA_DIR, "single")),
        ChunkedFiles(os.path.join(DATA_DIR, "chunked")),
        IndividualFiles(os.path.join(DATA_DIR, "individual")),
    ]

    results_table: list[dict] = []

    for strat in strategies:
        print(f"--- {strat.name} ---")

        # Write
        _, w_time, w_avg = benchmark("Write", lambda s=strat: s.write(records), NUM_RECORDS)
        print(f"  Write          : {w_time:8.3f}s  | {w_avg:.4f} ms/record")

        # Sequential read
        _, sr_time, sr_avg = benchmark("Seq Read", strat.read_sequential, NUM_RECORDS)
        print(f"  Sequential Read: {sr_time:8.3f}s  | {sr_avg:.4f} ms/record")

        # Random read
        _, rr_time, rr_avg = benchmark(
            "Rand Read",
            lambda s=strat, idx=random_indices: s.read_random(idx),
            RANDOM_READ_COUNT,
        )
        print(f"  Random Read    : {rr_time:8.3f}s  | {rr_avg:.4f} ms/record")
        print()

        results_table.append({
            "strategy": strat.name,
            "write_time": w_time,
            "write_avg_ms": w_avg,
            "seq_read_time": sr_time,
            "seq_read_avg_ms": sr_avg,
            "rand_read_time": rr_time,
            "rand_read_avg_ms": rr_avg,
        })

    # Cleanup benchmark data
    for strat in strategies:
        strat.cleanup()
    if os.path.exists(DATA_DIR):
        safe_rmtree(DATA_DIR)

    return results_table


def generate_report(results: list[dict]):
    """Write report.md summarising benchmark results."""
    report_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "report.md")

    lines = [
        "# Fine-Grained Storage Simulation - Results Report",
        "",
        "## Benchmark Configuration",
        "",
        f"- **Records**: {NUM_RECORDS:,} sub-records, each 1-2 KB (random bytes)",
        f"- **Chunked strategy**: {CHUNK_SIZE} records per chunk file",
        f"- **Random read samples**: {RANDOM_READ_COUNT} records",
        "- **Reproducibility**: fixed seeds (42 for generation, 123 for random reads)",
        "",
        "## Results",
        "",
        "| Strategy | Write (s) | Write (ms/rec) | Seq Read (s) | Seq Read (ms/rec) | Rand Read (s) | Rand Read (ms/rec) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]

    for r in results:
        lines.append(
            f"| {r['strategy']} "
            f"| {r['write_time']:.3f} "
            f"| {r['write_avg_ms']:.4f} "
            f"| {r['seq_read_time']:.3f} "
            f"| {r['seq_read_avg_ms']:.4f} "
            f"| {r['rand_read_time']:.3f} "
            f"| {r['rand_read_avg_ms']:.4f} |"
        )

    lines += [
        "",
        "## Discussion",
        "",
        "**Single Large File** delivers the best overall performance. Writing is a single "
        "sequential stream, which is optimal for both the OS page cache and the underlying "
        "storage device. Sequential reads benefit from OS read-ahead, and random reads only "
        "require seeking within one open file descriptor.",
        "",
        "**Chunked Files** offer a middle ground. Write performance is close to the single-file "
        "case because each chunk is still written sequentially. Sequential reads are efficient "
        "since chunks are opened in order. Random reads are slightly slower than the single-file "
        "approach because each access may require opening a different chunk file, but far faster "
        "than individual files since each chunk covers 1,000 records.",
        "",
        "**Individual Files** are significantly slower for both writing and reading. Creating "
        "100,000 files incurs heavy filesystem metadata overhead (inode allocation, directory "
        "entry updates). Each read requires a separate `open()` / `close()` system call pair, "
        "which dominates the I/O time - especially visible in the sequential-read benchmark "
        "where the actual data transfer is trivial compared to metadata operations.",
        "",
        "## Key Takeaways",
        "",
        "1. **Metadata cost dominates** for fine-grained storage: opening/closing many small "
        "files is far more expensive than seeking within a single large file.",
        "2. **Chunking** is an effective compromise - it preserves the ability to access subsets "
        "of data (e.g., only loading relevant chunks) while keeping metadata overhead bounded.",
        "3. For applications like DUNE's data acquisition, where sub-records must be individually "
        "addressable but are written/read in bulk, a chunked or indexed single-file layout "
        "is clearly preferable to one-file-per-record.",
        "4. **OS page cache and read-ahead** strongly favour sequential access patterns within "
        "large contiguous files, explaining why sequential reads in the single-file strategy "
        "are the fastest overall operation.",
        "",
    ]

    with open(report_path, "w") as f:
        f.write("\n".join(lines))
    print(f"Report written to {report_path}")


# ------------------------------------------------------------------------------
# Main
# ------------------------------------------------------------------------------
if __name__ == "__main__":
    results = run_benchmarks()
    generate_report(results)
