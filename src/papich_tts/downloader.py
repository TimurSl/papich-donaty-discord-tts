"""Automatic model downloads (Piper voices, Silero models)."""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path

import aiohttp

log = logging.getLogger(__name__)


class Downloader:
    def __init__(self) -> None:
        self._locks: dict[Path, asyncio.Lock] = {}

    def _lock(self, path: Path) -> asyncio.Lock:
        lock = self._locks.get(path)
        if lock is None:
            lock = self._locks[path] = asyncio.Lock()
        return lock

    async def ensure(self, url: str, dest: Path, *, min_size: int = 1) -> Path:
        """Download ``url`` to ``dest`` unless it already exists. Safe to call concurrently."""
        if dest.exists() and dest.stat().st_size >= min_size:
            return dest
        async with self._lock(dest):
            if dest.exists() and dest.stat().st_size >= min_size:
                return dest
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_name(dest.name + ".part")
            log.info("Downloading %s -> %s", url, dest)
            timeout = aiohttp.ClientTimeout(total=None, sock_connect=30, sock_read=120)
            async with aiohttp.ClientSession(timeout=timeout, trust_env=True) as session:
                async with session.get(url) as resp:
                    resp.raise_for_status()
                    total = int(resp.headers.get("Content-Length") or 0)
                    done = 0
                    next_report = 0.25
                    with open(tmp, "wb") as fh:
                        async for chunk in resp.content.iter_chunked(1 << 16):
                            fh.write(chunk)
                            done += len(chunk)
                            if total and done / total >= next_report:
                                log.info("  %s: %d%%", dest.name, int(done * 100 / total))
                                next_report += 0.25
            if tmp.stat().st_size < min_size:
                tmp.unlink(missing_ok=True)
                raise RuntimeError(f"downloaded file is too small: {url}")
            os.replace(tmp, dest)
            log.info("Downloaded %s (%.1f MiB)", dest.name, dest.stat().st_size / 2**20)
            return dest
