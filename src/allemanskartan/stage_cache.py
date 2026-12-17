"""Content-addressed build outputs with atomic publication.

Each stage output is a folder `<cache>/stages/<stage>/<key>` with a `cache.json` manifest. A
build holds a shared lease on the cache; `clean` and `prune` take it exclusively. Reusing an
output touches its manifest, so the manifest's modification time is the output's last use
(#195).
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import shutil
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from .tools import sha256_file

STAGES = (
    "convert",
    "extract",
    "split",
    "dem",
    "compile",
    "offline",
    "vector",
    "terrain",
    "search",
    "foot-graph",
    "car-graph",
)
FINGERPRINTS = "fingerprints"
# Outputs used this recently are never pruned: they belong to the latest builds.
RECENT_S = 24 * 3600


def key(value) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _stamp(path: Path) -> list[int]:
    status = path.stat()
    return [
        status.st_dev,
        status.st_ino,
        status.st_size,
        status.st_mtime_ns,
        status.st_ctime_ns,
    ]


class CacheBusy(RuntimeError):
    """A build holds the cache."""


@dataclass(frozen=True)
class Entry:
    """One cached stage output, or a temporary folder a build left behind (`stale`)."""

    stage: str
    path: Path
    bytes: int
    used: float  # last use, seconds since the epoch
    stale: bool = False


@dataclass
class PrunePlan:
    remove: list[Entry]
    keep: list[Entry]

    @property
    def freed(self) -> int:
        return sum(e.bytes for e in self.remove)

    @property
    def kept(self) -> int:
        return sum(e.bytes for e in self.keep)


def _size(path: Path) -> int:
    return sum(p.lstat().st_size for p in path.rglob("*") if p.is_file() and not p.is_symlink())


@dataclass(frozen=True)
class Artifact:
    path: Path
    key: str
    record: dict
    cached: bool


class StageCache:
    def __init__(self, cache: Path):
        self.root = cache / "stages"

    @contextmanager
    def lease(self, *, exclusive: bool = False, wait: bool = True) -> Iterator[None]:
        """Hold the cache: shared for a build, exclusive to remove outputs. With `wait=False`
        an exclusive lease that a build holds raises CacheBusy instead of waiting."""
        self.root.mkdir(parents=True, exist_ok=True)
        with (self.root / ".lock").open("a") as lock:
            flags = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
            try:
                fcntl.flock(lock, flags | (0 if wait else fcntl.LOCK_NB))
            except BlockingIOError:
                raise CacheBusy(f"a build is using {self.root}") from None
            yield

    def stages(self) -> list[str]:
        """The stage folders present: the known stages first, then any others."""
        if not self.root.is_dir():
            return []
        found = {
            p.name
            for p in self.root.iterdir()
            if p.is_dir() and not p.name.startswith(".") and p.name != FINGERPRINTS
        }
        return [s for s in STAGES if s in found] + sorted(found - set(STAGES))

    def fingerprint(self, path: Path) -> str:
        """Reuse a content digest while the file's identity and metadata match."""
        path = path.resolve()
        stamp = _stamp(path)
        folder = self.root / "fingerprints"
        folder.mkdir(parents=True, exist_ok=True)
        record_file = folder / f"{key(str(path))}.json"
        try:
            data = json.loads(record_file.read_text())
            if data["stamp"] == stamp:
                return data["sha256"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        digest = sha256_file(path)
        if _stamp(path) != stamp:
            raise OSError(f"{path} changed while calculating its checksum")
        with NamedTemporaryFile(mode="w", dir=folder, delete=False) as tmp:
            temp = Path(tmp.name)
            try:
                json.dump({"stamp": stamp, "sha256": digest}, tmp)
                tmp.close()
                temp.replace(record_file)
            finally:
                temp.unlink(missing_ok=True)
        return digest

    def run(self, stage: str, inputs, produce: Callable[[Path], dict]) -> Artifact:
        cache_key = key([1, stage, inputs])
        parent = self.root / stage
        parent.mkdir(parents=True, exist_ok=True)
        target = parent / cache_key
        with (parent / f".{cache_key}.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            manifest = target / "cache.json"
            try:
                data = json.loads(manifest.read_text())
                if all((target / p).stat().st_size == size for p, size in data["files"].items()):
                    os.utime(manifest)  # the last use, for `prune` (#195)
                    return Artifact(target, cache_key, data["record"], True)
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                pass
            with TemporaryDirectory(prefix=".build-", dir=parent) as tmp:
                staging = Path(tmp) / "output"
                staging.mkdir()
                record = produce(staging)
                files = {
                    p.relative_to(staging).as_posix(): p.stat().st_size
                    for p in staging.rglob("*")
                    if p.is_file()
                }
                (staging / "cache.json").write_text(json.dumps({"record": record, "files": files}))
                if target.exists():
                    shutil.rmtree(target)
                staging.rename(target)
                return Artifact(target, cache_key, record, False)

    def info(self) -> dict[str, dict[str, int]]:
        return {
            name: {
                "entries": sum(p.is_dir() and not p.name.startswith(".") for p in folder.iterdir()),
                "bytes": sum(p.stat().st_size for p in folder.rglob("*") if p.is_file()),
            }
            for name in self.stages()
            if (folder := self.root / name).is_dir()
        }

    def entries(self) -> list[Entry]:
        """Every stage output with its size and last use, and the `.build-*` folders of
        builds that did not finish. Call it with a lease held."""
        out = []
        for stage in self.stages():
            for p in (self.root / stage).iterdir():
                if not p.is_dir():
                    continue
                if p.name.startswith(".build-"):
                    out.append(Entry(stage, p, _size(p), p.stat().st_mtime, stale=True))
                elif not p.name.startswith("."):
                    manifest = p / "cache.json"
                    used = (manifest if manifest.is_file() else p).stat().st_mtime
                    out.append(Entry(stage, p, _size(p), used))
        return out

    def plan_prune(
        self,
        *,
        older_than_s: float | None = None,
        max_bytes: int | None = None,
        now: float | None = None,
    ) -> PrunePlan:
        """Which outputs `prune` removes: those not used for `older_than_s` seconds, then the
        least recently used until the rest fit in `max_bytes`. Outputs used within RECENT_S
        always stay; the folders of unfinished builds always go. Call it with a lease held."""
        now = time.time() if now is None else now
        entries = sorted(self.entries(), key=lambda e: e.used)
        remove = [e for e in entries if e.stale]
        rest = [e for e in entries if not e.stale]
        old = [] if older_than_s is None else [e for e in rest if now - e.used > older_than_s]
        old = [e for e in old if now - e.used > RECENT_S]
        remove += old
        rest = [e for e in rest if e not in old]
        if max_bytes is not None:
            total = sum(e.bytes for e in rest)
            for e in list(rest):  # least recently used first
                if total <= max_bytes:
                    break
                if now - e.used > RECENT_S:
                    remove.append(e)
                    rest.remove(e)
                    total -= e.bytes
        return PrunePlan(remove, rest)

    def prune(self, plan: PrunePlan) -> None:
        """Remove the planned outputs. Raises CacheBusy while a build holds the cache, and
        removes nothing that was used after the plan was made."""
        with self.lease(exclusive=True, wait=False):
            for e in plan.remove:
                if not e.path.is_dir():
                    continue
                manifest = e.path / "cache.json"
                if not e.stale and manifest.is_file() and manifest.stat().st_mtime > e.used:
                    continue  # reused since the plan was made
                shutil.rmtree(e.path)
                (e.path.parent / f".{e.path.name}.lock").unlink(missing_ok=True)

    def clean(self) -> None:
        with self.lease(exclusive=True):
            for name in (*self.stages(), FINGERPRINTS):
                folder = self.root / name
                if folder.is_dir():
                    shutil.rmtree(folder)


def publish(source: Path, target: Path) -> None:
    """Copy a complete artifact into place without exposing a partial map."""
    with NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
        name = Path(tmp.name)
        try:
            with source.open("rb") as stream:
                shutil.copyfileobj(stream, tmp)
            tmp.close()
            name.replace(target)
        finally:
            name.unlink(missing_ok=True)
