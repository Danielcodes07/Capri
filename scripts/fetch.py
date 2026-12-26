"""Resumable, verified downloads (standard library only; used by setup.py)."""
from __future__ import annotations

import hashlib
import shutil
import sys
import tarfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

CHUNK = 1 << 20
RETRIES = 8
USER_AGENT = "capri-setup/1.0"


class DownloadError(RuntimeError):
    pass


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def is_verified(path: Path, size: int | None, sha256: str | None) -> bool:
    if not path.is_file():
        return False
    if size is not None and path.stat().st_size != size:
        return False
    if sha256 is not None and sha256_of(path) != sha256:
        return False
    return path.stat().st_size > 0


def _progress(label: str, done: int, total: int | None) -> None:
    if total:
        pct = done * 100 // total
        sys.stdout.write(f"\r  {label}: {done / 1e6:7.1f} / {total / 1e6:.1f} MB ({pct}%)")
    else:
        sys.stdout.write(f"\r  {label}: {done / 1e6:7.1f} MB")
    sys.stdout.flush()


def _fetch_once(url: str, part: Path, label: str) -> int | None:
    existing = part.stat().st_size if part.exists() else 0
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    if existing:
        request.add_header("Range", f"bytes={existing}-")
    with urllib.request.urlopen(request, timeout=60) as response:
        resumed = response.status == 206
        if not resumed:
            existing = 0
        length = response.headers.get("Content-Length")
        total = existing + int(length) if length else None
        with part.open("ab" if resumed else "wb") as out:
            done = existing
            for block in iter(lambda: response.read(CHUNK), b""):
                out.write(block)
                done += len(block)
                _progress(label, done, total)
    sys.stdout.write("\n")
    return total


def download(url: str, dest: Path, size: int | None = None, sha256: str | None = None) -> Path:
    """Download url to dest, resuming a partial .part file, then verify size and hash.

    A file is only moved to its final name after it verifies, so a half-finished
    download never looks complete.
    """
    if is_verified(dest, size, sha256):
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        dest.unlink()
    part = dest.with_name(dest.name + ".part")
    last_error: Exception | None = None
    for attempt in range(1, RETRIES + 1):
        try:
            total = _fetch_once(url, part, dest.name)
            received = part.stat().st_size
            if size is not None and received > size:
                part.unlink()
                raise DownloadError(f"{dest.name}: received more bytes than expected; restarting")
            expected = size if size is not None else total
            if expected is not None and received < expected:
                raise DownloadError(f"{dest.name}: connection ended early ({received} of {expected} bytes); resuming")
            break
        except (urllib.error.URLError, TimeoutError, ConnectionError, DownloadError, OSError) as error:
            last_error = error
            print(f"\n  attempt {attempt}/{RETRIES} failed: {error}")
            time.sleep(min(2 ** attempt, 15))
    else:
        raise DownloadError(
            f"Could not download {dest.name} from {url}: {last_error}. "
            f"Check the internet connection, or download it by hand and place it at {dest}."
        )
    if not is_verified(part, size, sha256):
        part.unlink(missing_ok=True)
        raise DownloadError(f"{dest.name} failed verification (size or SHA-256); the partial file was deleted. Run setup again.")
    part.replace(dest)
    return dest


def extract(archive: Path, target: Path) -> None:
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(target)
    else:
        with tarfile.open(archive) as bundle:
            bundle.extractall(target, filter="data")
    for binary in target.rglob("llama-*"):
        if binary.is_file() and sys.platform != "win32":
            binary.chmod(binary.stat().st_mode | 0o111)
