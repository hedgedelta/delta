"""Parquet storage, one file per (dataset, key). Re-runs skip files that exist."""
from __future__ import annotations

import time
from pathlib import Path
from .system import Later, replace

pd = Later("pandas")



def timed(df: pd.DataFrame) -> pd.DataFrame:
    """When each row arrived: `fetched_at` in UTC, as exact as this computer's clock. Rows that have it keep it.

    `fetched_approx` marks rows saved before this column existed; theirs is the time their file was last written."""
    df, now = df.copy(), pd.Series(pd.Timestamp(time.time_ns()), index=df.index, dtype="datetime64[ns]")
    df["fetched_at"] = df["fetched_at"].astype("datetime64[ns]").fillna(now) if "fetched_at" in df else now
    df["fetched_approx"] = [x is True or x == 1 for x in df["fetched_approx"].fillna(False)] if "fetched_approx" in df else False
    return df


def read_rows(p: Path) -> pd.DataFrame:
    """A file to which rows will be added: every row with the time it arrived."""
    df = pd.read_parquet(p)
    if "fetched_at" not in df:
        df["fetched_at"] = pd.Series(pd.Timestamp(p.stat().st_mtime_ns), index=df.index, dtype="datetime64[ns]")
        df["fetched_approx"] = True
    return df


class Store:
    def __init__(self, root: str | Path, csv: bool = False):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.csv = csv
        self.cache = self.root / "_cache"
        self.cache.mkdir(exist_ok=True)

    def path(self, dataset: str, key: str) -> Path:
        p = self.root / dataset / f"{key}.parquet"
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def exists(self, dataset: str, key: str) -> bool:
        return self.path(dataset, key).exists() and not self.is_partial(dataset, key)

    def is_partial(self, dataset: str, key: str) -> bool:
        """File made by `imc update` for a company whose history was never downloaded."""
        return self.path(dataset, key).with_suffix(".partial").exists()

    def write(self, df: pd.DataFrame, dataset: str, key: str, partial: bool = False) -> Path | None:
        if df is None or df.empty:
            return None
        df = _clean(df if dataset == "universe" else timed(df))
        p = self.path(dataset, key)
        tmp = p.with_suffix(".tmp")  # write-then-rename: an interrupted run never leaves a half file
        df.to_parquet(tmp, index=False, compression="zstd", compression_level=15)
        if partial:
            p.with_suffix(".partial").touch()
        replace(tmp, p)  # waits on Windows while somebody reads the old one
        if not partial:
            p.with_suffix(".partial").unlink(missing_ok=True)
        if self.csv:
            df.to_csv(p.with_suffix(".csv"), index=False)
        return p

    def read(self, dataset: str, pattern: str = "**/*.parquet") -> pd.DataFrame:
        files = sorted((self.root / dataset).glob(pattern))
        if not files:
            return pd.DataFrame()
        return pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    """Make columns parquet-safe: flatten nested values, normalise names."""
    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]
    df = df.loc[:, ~pd.Index(df.columns).duplicated()]
    for c in df.columns:
        if df[c].dtype == object:
            df[c] = df[c].map(lambda v: None if v is None else (v if isinstance(v, str) else str(v)))
    return df
