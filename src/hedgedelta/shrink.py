"""Rewrite parquet files with stronger compression. The rows stay exactly the same: every new file is read back and
compared before it takes the old one's place, and it keeps the old time stamp, so the database does not load it again.

python -m hedgedelta.shrink DATA_FOLDER prices deals ..."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pyarrow.parquet as pq
from .system import Later

pd = Later("pandas")


def shrink(f: Path) -> int:
    """Bytes saved."""
    if pq.ParquetFile(f).metadata.num_row_groups and pq.ParquetFile(f).metadata.row_group(0).column(0).compression == "ZSTD":
        return 0
    before, df, tmp = f.stat(), pd.read_parquet(f), f.with_suffix(".shrink")
    try:
        df.to_parquet(tmp, index=False, compression="zstd", compression_level=15)
        if tmp.stat().st_size >= before.st_size:
            return 0
        pd.testing.assert_frame_equal(pd.read_parquet(tmp), df, check_exact=True)
        os.utime(tmp, ns=(before.st_atime_ns, before.st_mtime_ns))
        saved = before.st_size - tmp.stat().st_size
        if f.stat().st_mtime_ns != before.st_mtime_ns:  # changed meanwhile
            return 0
        tmp.replace(f)
        return saved
    finally:
        tmp.unlink(missing_ok=True)


def main(data: str, *datasets: str) -> int:
    n = sum(shrink(f) for d in datasets for f in sorted((Path(data) / d).rglob("*.parquet")))
    print(f"{n / 1e6:,.0f} MB saved")
    return n


if __name__ == "__main__":
    main(*sys.argv[1:])
