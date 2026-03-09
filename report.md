# Fine-Grained Storage Simulation — Results Report

## Benchmark Configuration

- **Records**: 100,000 sub-records, each 1–2 KB (random bytes)
- **Chunked strategy**: 1000 records per chunk file
- **Random read sample**: 1000 records
- **Reproducibility**: fixed seeds (42 for generation, 123 for random reads)

## Results

| Strategy | Write (s) | Write (ms/rec) | Seq Read (s) | Seq Read (ms/rec) | Rand Read (s) | Rand Read (ms/rec) |
|---|---:|---:|---:|---:|---:|---:|
| Single Large File | 0.122 | 0.0012 | 0.026 | 0.0003 | 0.008 | 0.0075 |
| Chunked Files | 0.197 | 0.0020 | 0.041 | 0.0004 | 0.023 | 0.0233 |
| Individual Files | 10.727 | 0.1073 | 4.065 | 0.0406 | 0.040 | 0.0399 |

## Discussion

**Single Large File** delivers the best overall performance. Writing is a single
sequential stream, which is optimal for both the OS page cache and the underlying
storage device. Sequential reads benefit from OS read-ahead, and random reads only
require seeking within one open file descriptor.

**Chunked Files** offer a middle ground. Write performance is close to the single-file
case because each chunk is still written sequentially. Sequential reads are efficient
since chunks are opened in order. Random reads are slightly slower than the single-file
approach because each access may require opening a different chunk file, but far faster
than individual files since each chunk covers 1,000 records.

**Individual Files** are significantly slower for both writing and reading. Creating
100,000 files incurs heavy filesystem metadata overhead (inode allocation, directory
entry updates). Each read requires a separate `open()` / `close()` system call pair,
which dominates the I/O time — especially visible in the sequential-read benchmark
where the actual data transfer is trivial compared to metadata operations.

## Key Takeaways

1. **Metadata cost dominates** for fine-grained storage: opening/closing many small
   files is far more expensive than seeking within a single large file.
2. **Chunking** is an effective compromise — it preserves the ability to access subsets
   of data (e.g., only loading relevant chunks) while keeping metadata overhead bounded.
3. For applications like DUNE's data acquisition, where sub-records must be individually
   addressable but are written/read in bulk, a chunked or indexed single-file layout
   is clearly preferable to one-file-per-record.
4. **OS page cache and read-ahead** strongly favour sequential access patterns within
   large contiguous files, explaining why sequential reads in the single-file strategy
   are the fastest overall operation.
