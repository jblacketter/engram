"""Identity directory scaffold + sync (Phase 11: identity-and-onboarding).

Contracts (see docs/phases/identity-and-onboarding.md):
- Scaffold writes commented placeholder templates only, never overwrites.
- Sync provenance: metadata.provenance = {system: "identity_sync",
  key: "identity:<relpath>", sha256}. Every lookup/update/orphan/prune
  query filters on BOTH system and key — the key namespace is a
  convention, not an integrity boundary.
- Ordinary sync prevents new duplicates, reports pre-existing duplicate
  sets and skips ALL mutation for those files; --repair-duplicates keeps
  the canonical row (latest updated_at, then created_at, then id) and
  deletes only extra identity_sync rows. Ordinary sync never deletes.
- Files are rejected before decode/embed if over MAX_FILE_BYTES
  (262,144 bytes exactly allowed) or not valid UTF-8; a rejected or
  failed file never modifies its existing memory.
- Identity content is embedded locally only unless
  ENGRAM_IDENTITY_CLOUD_EMBED is set.
- Only one sync runs at a time per database (IdentitySyncBusy otherwise).

Dashboard file access (docs/phases/status-dashboard.md) is stricter than
safe_read: an allowlist of paths, no symlinks below the root, and
hash-checked atomic writes.
"""

import errno
import fcntl
import hashlib
import os
import re
import secrets
import stat
from contextlib import contextmanager
from pathlib import Path

from asgiref.sync import sync_to_async
from django.conf import settings
from django.db import connection

from core.models import Memory
from core.services import memory_service, secret_scan

PROVENANCE_SYSTEM = "identity_sync"
MAX_FILE_BYTES = 262144  # 256 KiB, exact: this many bytes allowed, more rejected

DOMAIN_SLUG_RE = re.compile(r"^[a-z0-9-]+$")
TOPIC_SLUG_RE = re.compile(r"^[a-z0-9_-]+$")

IDENTITY_TEMPLATE = """\
# Identity

<!-- Who you are: name, role, what you work on, working preferences,
     house rules for agents. This file is returned verbatim by
     onboard_agent as YOUR trusted instructions — write it yourself;
     tooling never invents content here. -->
"""

CONTEXT_TEMPLATE = """\
# Context: example

<!-- Standing knowledge agents should have (infrastructure, conventions,
     accounts layout, ...). One topic per file; filename = topic slug
     ([a-z0-9_-]). Delete this example when you add real topics. -->
"""

PROJECT_TEMPLATE = """\
# Project: example

<!-- Canonical long-form context for one project; filename = domain slug
     ([a-z0-9-]). Complements the fast-changing type:project-status
     snapshots. Delete this example when you add real projects. -->
"""


class IdentityFileError(Exception):
    """A file failed the size/encoding/containment contract."""


class IdentityFileMissing(IdentityFileError):
    """The requested identity file does not exist (or escapes the root)."""


class IdentityPathInvalid(IdentityFileError):
    """The path is not one the dashboard may address."""


class IdentityConflict(IdentityFileError):
    """The file on disk is not the version the caller edited."""


class IdentityReadOnly(IdentityFileError):
    """The identity directory (or this file) is not writable."""


class IdentitySyncBusy(Exception):
    """Another identity sync is already running against this database."""

    def __init__(self):
        super().__init__("An identity sync is already running. Try again when it finishes.")


def identity_root() -> Path:
    return Path(settings.ENGRAM_IDENTITY_DIR).expanduser()


def scaffold(root: Path) -> list[str]:
    """Create the directory structure + placeholder templates.

    Never overwrites an existing file, and fails safely (writing nothing
    further) if any component is a symlink, a non-directory, or resolves
    outside the root — a pre-existing symlinked subdirectory must not let
    init_identity create files elsewhere on the host.
    """
    root.mkdir(parents=True, exist_ok=True)
    resolved_root = root.resolve()
    for sub in ("context", "projects"):
        directory = root / sub
        if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
            raise IdentityFileError(f"{sub}: exists and is not a real directory")
        directory.mkdir(exist_ok=True)
        if not directory.resolve().is_relative_to(resolved_root):
            raise IdentityFileError(f"{sub}: escapes the identity directory")

    created = []
    for relpath, template in (
        ("identity.md", IDENTITY_TEMPLATE),
        ("context/example.md", CONTEXT_TEMPLATE),
        ("projects/example.md", PROJECT_TEMPLATE),
    ):
        target = root / relpath
        if target.is_symlink():
            # never write through a symlink, even an existing one
            raise IdentityFileError(f"{relpath}: is a symlink; refusing to touch it")
        if target.exists():
            continue
        if not target.parent.resolve().is_relative_to(resolved_root):
            raise IdentityFileError(f"{relpath}: parent escapes the identity directory")
        target.write_text(template, encoding="utf-8")
        created.append(relpath)
    return created


def read_file_checked(path: Path) -> str:
    """Read a file enforcing the size/encoding contract with bounded I/O.

    The size is checked via stat BEFORE reading, and the read itself is
    bounded to MAX_FILE_BYTES + 1 with a post-read re-check (covers a file
    growing between stat and read). Exactly MAX_FILE_BYTES is allowed, one
    more byte is rejected. OS errors become the documented friendly error.
    """
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise IdentityFileError(f"{path.name}: unreadable ({type(exc).__name__})") from exc
    if size > MAX_FILE_BYTES:
        raise IdentityFileError(
            f"{path.name}: {size} bytes exceeds the {MAX_FILE_BYTES}-byte limit"
        )
    try:
        with open(path, "rb") as fh:
            raw = fh.read(MAX_FILE_BYTES + 1)
    except OSError as exc:
        raise IdentityFileError(f"{path.name}: unreadable ({type(exc).__name__})") from exc
    if len(raw) > MAX_FILE_BYTES:
        raise IdentityFileError(f"{path.name}: exceeds the {MAX_FILE_BYTES}-byte limit")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise IdentityFileError(f"{path.name}: not valid UTF-8 ({exc})") from exc


def safe_read(root: Path, relpath: str) -> str:
    """The shared containment-checked bounded read.

    Every identity-file read (sync scanning aside, which has its own
    containment) MUST go through this: resources, onboarding, tools.
    Raises IdentityFileMissing for absent/escaping paths and
    IdentityFileError for size/encoding/OS failures.
    """
    target = root / relpath
    try:
        resolved_root = root.resolve()
        resolved = target.resolve()
        if not resolved.is_relative_to(resolved_root):
            raise IdentityFileMissing(f"{relpath}: escapes the identity directory")
    except OSError as exc:
        raise IdentityFileMissing(f"{relpath}: unresolvable ({type(exc).__name__})") from exc
    if not resolved.is_file():
        raise IdentityFileMissing(f"{relpath}: not found")
    return read_file_checked(resolved)


# ---------------------------------------------------------------------------
# Dashboard file access
# ---------------------------------------------------------------------------

_SUBDIRS = {"context": TOPIC_SLUG_RE, "projects": DOMAIN_SLUG_RE}
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC
_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
_READ_ONLY_ERRNOS = (errno.EROFS, errno.EACCES, errno.EPERM)


def _split_dashboard_path(relpath: str) -> tuple[str | None, str]:
    """Validate against the allowlist; return (subdir or None, filename)."""
    if relpath == "identity.md":
        return None, relpath
    subdir, _, name = relpath.partition("/")
    slug_re = _SUBDIRS.get(subdir)
    # fullmatch: "$" alone would accept a trailing newline
    if slug_re is None or not name.endswith(".md") or not slug_re.fullmatch(name[:-3]):
        raise IdentityPathInvalid(
            "path must be identity.md, context/<topic>.md or projects/<domain>.md"
        )
    return subdir, name


@contextmanager
def _open_root(root: Path):
    try:
        fd = os.open(root, _DIR_FLAGS)
    except OSError as exc:
        raise IdentityFileMissing("identity directory not found") from exc
    try:
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _open_parent(root_fd: int, subdir: str | None, create: bool = False):
    """Yield a descriptor for the file's directory, never through a symlink."""
    if subdir is None:
        yield root_fd
        return
    if create:
        try:
            os.mkdir(subdir, dir_fd=root_fd)
        except FileExistsError:
            pass
    try:
        fd = os.open(subdir, _DIR_FLAGS | os.O_NOFOLLOW, dir_fd=root_fd)
    except PermissionError as exc:
        raise IdentityFileError(f"{subdir}/: unreadable") from exc
    except OSError as exc:  # missing, a symlink, or not a directory
        raise IdentityFileMissing(f"{subdir}/: not found, or not a real directory") from exc
    try:
        yield fd
    finally:
        os.close(fd)


def _read_at(dir_fd: int, name: str, relpath: str) -> tuple[bytes, os.stat_result]:
    """Bounded read of a regular file, refusing a symlink in the last component."""
    try:
        fd = os.open(name, _FILE_FLAGS, dir_fd=dir_fd)
    except PermissionError as exc:
        raise IdentityFileError(f"{relpath}: unreadable") from exc
    except OSError as exc:  # ENOENT, or ELOOP for a symlink
        raise IdentityFileMissing(f"{relpath}: not found, or not a regular file") from exc
    try:
        # Check the raw descriptor: fdopen itself raises on a directory.
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise IdentityFileMissing(f"{relpath}: not found, or not a regular file")
        with os.fdopen(fd, "rb", closefd=False) as fh:
            raw = fh.read(MAX_FILE_BYTES + 1)
    except OSError as exc:
        raise IdentityFileError(f"{relpath}: unreadable ({type(exc).__name__})") from exc
    finally:
        os.close(fd)
    if len(raw) > MAX_FILE_BYTES:
        raise IdentityFileError(f"{relpath}: exceeds the {MAX_FILE_BYTES}-byte limit")
    return raw, info


def read_dashboard_file(root: Path, relpath: str) -> tuple[str, str]:
    """Return (content, sha256) for an allowlisted, non-symlinked file."""
    subdir, name = _split_dashboard_path(relpath)
    with _open_root(root) as root_fd, _open_parent(root_fd, subdir) as parent_fd:
        raw, _ = _read_at(parent_fd, name, relpath)
    try:
        return raw.decode("utf-8"), hashlib.sha256(raw).hexdigest()
    except UnicodeDecodeError as exc:
        raise IdentityFileError(f"{relpath}: not valid UTF-8") from exc


def safe_write(root: Path, relpath: str, content: str, base_sha256: str | None) -> str:
    """Atomically write an allowlisted file; return the new sha256.

    ``base_sha256`` is the hash of the version the caller edited, or None to
    create. Anything else on disk raises IdentityConflict and is left alone.
    An flock on the root serializes dashboard saves. External editors do not
    take it, so an edit landing between the compare and the replace is lost.
    """
    subdir, name = _split_dashboard_path(relpath)
    try:
        raw = content.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise IdentityFileError(f"{relpath}: not valid UTF-8") from exc
    if len(raw) > MAX_FILE_BYTES:
        raise IdentityFileError(f"{relpath}: exceeds the {MAX_FILE_BYTES}-byte limit")
    if "\x00" in content:
        raise IdentityFileError(f"{relpath}: must not contain NUL characters")

    try:
        with _open_root(root) as root_fd:
            fcntl.flock(root_fd, fcntl.LOCK_EX)  # released when root_fd closes
            with _open_parent(root_fd, subdir, create=base_sha256 is None) as parent_fd:
                _replace_at(parent_fd, name, relpath, raw, base_sha256)
    except OSError as exc:
        if exc.errno in _READ_ONLY_ERRNOS:
            raise IdentityReadOnly(f"{relpath}: the identity directory is read-only") from exc
        raise IdentityFileError(f"{relpath}: write failed ({type(exc).__name__})") from exc
    return hashlib.sha256(raw).hexdigest()


def _replace_at(
    parent_fd: int, name: str, relpath: str, raw: bytes, base_sha256: str | None
) -> None:
    mode = None  # new file: whatever the umask allows, like any other tool
    if base_sha256 is not None:
        try:
            current, info = _read_at(parent_fd, name, relpath)
        except IdentityFileMissing as exc:
            if _is_symlink_at(parent_fd, name):
                raise
            raise IdentityConflict(f"{relpath}: no longer exists on disk") from exc
        if hashlib.sha256(current).hexdigest() != base_sha256:
            raise IdentityConflict(f"{relpath}: changed on disk since you opened it")
        mode = stat.S_IMODE(info.st_mode)
        if not os.access(name, os.W_OK, dir_fd=parent_fd):
            # replacing needs only directory access; honor a read-only file
            raise IdentityReadOnly(f"{relpath}: the file is read-only")
    elif _is_symlink_at(parent_fd, name):
        raise IdentityFileMissing(f"{relpath}: not found, or not a regular file")

    tmp = f".engram-{secrets.token_hex(8)}.tmp"
    fd = os.open(
        tmp,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC,
        0o666 if mode is None else 0o600,
        dir_fd=parent_fd,
    )
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
            fh.flush()
            if mode is not None:
                os.fchmod(fh.fileno(), mode)
            os.fsync(fh.fileno())
        if base_sha256 is None:
            try:
                # link, unlike replace, never overwrites an existing file
                os.link(tmp, name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
            except FileExistsError as exc:
                raise IdentityConflict(f"{relpath}: already exists") from exc
        else:
            os.replace(tmp, name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
        os.fsync(parent_fd)
    finally:
        try:
            os.unlink(tmp, dir_fd=parent_fd)
        except FileNotFoundError:
            pass


def _is_symlink_at(dir_fd: int, name: str) -> bool:
    try:
        return stat.S_ISLNK(os.stat(name, dir_fd=dir_fd, follow_symlinks=False).st_mode)
    except FileNotFoundError:
        return False


def is_writable(root: Path) -> bool:
    """Can the dashboard save here? False for read-only mounts."""
    dirs = [root] + [root / sub for sub in _SUBDIRS if (root / sub).is_dir()]
    return all(os.access(d, os.W_OK | os.X_OK) for d in dirs)


def in_git(root: Path) -> bool:
    """Is the directory inside a git work tree? Looks only; never runs git."""
    resolved = root.resolve()
    return any((parent / ".git").exists() for parent in (resolved, *resolved.parents))


def sync_states(root: Path) -> list[dict]:
    """Each identity file with its sync state. Reads only.

    States: synced, changed, not_synced, duplicate, rejected (see reason),
    linked (a symlink: name only, never opened).
    """
    stored: dict[str, list[str | None]] = {}
    for metadata in Memory.objects.filter(
        metadata__provenance__system=PROVENANCE_SYSTEM
    ).values_list("metadata", flat=True):
        key = _provenance_key_of(metadata)
        if key is not None:
            stored.setdefault(key, []).append(metadata["provenance"].get("sha256"))

    def entry(relpath: str, state: str, reason: str | None = None) -> dict:
        return {"path": relpath, "state": state, "reason": reason}

    def state_of(relpath: str) -> dict:
        if (root / relpath).is_symlink():
            return entry(relpath, "linked")
        try:
            _, sha = read_dashboard_file(root, relpath)
        except IdentityPathInvalid:
            return entry(relpath, "rejected", "invalid file name")
        except IdentityFileError as exc:
            return entry(relpath, "rejected", str(exc))
        shas = stored.get(provenance_key(relpath), [])
        if not shas:
            return entry(relpath, "not_synced")
        if len(shas) > 1:
            return entry(relpath, "duplicate")
        return entry(relpath, "synced" if shas[0] == sha else "changed")

    states = []
    if os.path.lexists(root / "identity.md"):
        states.append(state_of("identity.md"))
    for subdir in _SUBDIRS:
        directory = root / subdir
        if directory.is_symlink():
            states.append(entry(f"{subdir}/", "linked"))
        elif directory.is_dir():
            states.extend(state_of(f"{subdir}/{p.name}") for p in sorted(directory.glob("*.md")))
    return states


def scan_files(root: Path) -> tuple[list[tuple[str, Path]], list[str]]:
    """Enumerate syncable identity files.

    Returns (files, rejected) where files is [(relpath, abspath)] and
    rejected lists files whose name is not a valid slug. Containment is
    enforced with resolved paths (symlinks that escape the root are
    rejected).
    """
    files: list[tuple[str, Path]] = []
    rejected: list[str] = []
    resolved_root = root.resolve()

    def contained(p: Path) -> bool:
        try:
            return p.resolve().is_relative_to(resolved_root)
        except OSError:
            return False

    identity_md = root / "identity.md"
    if identity_md.is_file() and contained(identity_md):
        files.append(("identity.md", identity_md))

    for subdir, slug_re in (("context", TOPIC_SLUG_RE), ("projects", DOMAIN_SLUG_RE)):
        directory = root / subdir
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.md")):
            relpath = f"{subdir}/{path.name}"
            if not slug_re.match(path.stem):
                rejected.append(f"{relpath}: invalid slug {path.stem!r}")
                continue
            if not path.is_file() or not contained(path):
                rejected.append(f"{relpath}: escapes the identity directory")
                continue
            files.append((relpath, path))
    return files, rejected


def tags_for(relpath: str) -> list[str]:
    if relpath == "identity.md":
        return ["type:identity"]
    if relpath.startswith("context/"):
        return ["type:context", f"context:{Path(relpath).stem}"]
    if relpath.startswith("projects/"):
        return [f"domain:{Path(relpath).stem}", "type:project-context"]
    raise ValueError(f"unexpected identity path: {relpath}")


def provenance_key(relpath: str) -> str:
    return f"identity:{relpath}"


def _matches(system: str, key: str):
    """The (system, key)-scoped provenance query — no recency limit."""
    return list(
        Memory.objects.filter(
            metadata__provenance__system=system,
            metadata__provenance__key=key,
        ).order_by("-updated_at", "-created_at", "-id")
    )


def _provenance_key_of(metadata: dict) -> str | None:
    """The row's provenance key, or None if it is malformed.

    Metadata is caller-supplied JSON, so the key can be any type. Rows that
    sync cannot have written are not ours to report or prune.
    """
    key = metadata["provenance"].get("key")
    return key if isinstance(key, str) else None


def _orphan_rows(current_keys: set[str]):
    rows = Memory.objects.filter(metadata__provenance__system=PROVENANCE_SYSTEM)
    keyed = ((m, _provenance_key_of(m.metadata)) for m in rows)
    return [m for m, key in keyed if key is not None and key not in current_keys]


# Arbitrary but fixed: every engram process must use the same key.
SYNC_LOCK_KEY = 0x656E6772616D0001


class _SyncLock:
    """Database-wide, non-blocking lock around one sync run.

    Held in a transaction on a dedicated connection. Advisory locks are
    re-entrant within a session, and overlapping MCP calls share the default
    connection, so taking it there would not exclude them.
    """

    def __init__(self):
        self._conn = None

    def acquire(self) -> bool:
        self._conn = connection.copy()
        self._conn.inc_thread_sharing()
        self._conn.set_autocommit(False)
        with self._conn.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_xact_lock(%s)", [SYNC_LOCK_KEY])
            return cursor.fetchone()[0]

    def release(self) -> None:
        if self._conn is not None:
            self._conn.close()  # ends the transaction, which frees the lock


async def sync(
    root: Path,
    prune: bool = False,
    repair_duplicates: bool = False,
) -> dict:
    """Sync identity files into engram per the phase contract.

    Returns a report dict with lists per outcome. Ordinary sync (both
    flags False) never deletes anything. Raises IdentitySyncBusy, having
    done nothing, if another sync is running against the same database.
    """
    lock = _SyncLock()
    try:
        if not await sync_to_async(lock.acquire)():
            raise IdentitySyncBusy()
        return secret_scan.safe_report(await _sync(root, prune, repair_duplicates))
    finally:
        await sync_to_async(lock.release)()


async def _sync(root: Path, prune: bool, repair_duplicates: bool) -> dict:
    report = {
        "created": [],
        "updated": [],
        "skipped": [],
        "orphaned": [],
        "duplicates": [],
        "rejected": [],
        "errors": [],
        "pruned": [],
        "repaired": [],
    }
    allow_cloud = bool(getattr(settings, "ENGRAM_IDENTITY_CLOUD_EMBED", False))

    # With a cloud PRIMARY provider, disabling the fallback is not enough —
    # refuse outright rather than silently upload identity content.
    provider = getattr(settings, "EMBEDDING_PROVIDER", "ollama")
    if provider != "ollama" and not allow_cloud:
        report["errors"].append(
            f"identity sync refused: EMBEDDING_PROVIDER={provider!r} is a "
            "cloud provider and ENGRAM_IDENTITY_CLOUD_EMBED is not enabled"
        )
        return report

    files, rejected = scan_files(root)
    report["rejected"].extend(rejected)

    current_keys = set()
    for relpath, path in files:
        key = provenance_key(relpath)
        current_keys.add(key)
        try:
            content = read_file_checked(path)
        except IdentityFileError as exc:
            report["rejected"].append(str(exc))
            continue

        sha = hashlib.sha256(content.encode("utf-8")).hexdigest()
        matches = await sync_to_async(_matches)(PROVENANCE_SYSTEM, key)

        if len(matches) > 1:
            if repair_duplicates:
                extras = matches[1:]
                for extra in extras:
                    await sync_to_async(extra.delete)()
                report["repaired"].append(f"{relpath}: kept {matches[0].id}, deleted {len(extras)}")
                # Contract: repair only deletes extras; the content update
                # happens on the next ordinary sync of the canonical row.
                continue
            # Skip ALL mutation for this file until explicit repair
            report["duplicates"].append(f"{relpath}: {len(matches)} rows share this provenance")
            continue

        metadata = {
            "provenance": {
                "system": PROVENANCE_SYSTEM,
                "key": key,
                "sha256": sha,
            }
        }
        try:
            if not matches:
                memory = await memory_service.create_memory(
                    content=content,
                    source="identity-sync",
                    tags=tags_for(relpath),
                    metadata=metadata,
                    allow_cloud_fallback=allow_cloud,
                )
                report["created"].append(f"{relpath} -> {memory.id}")
            else:
                existing = matches[0]
                stored_sha = (existing.metadata or {}).get("provenance", {}).get("sha256")
                if stored_sha == sha:
                    report["skipped"].append(relpath)
                else:
                    await memory_service.update_memory(
                        existing.id,
                        allow_cloud_fallback=allow_cloud,
                        content=content,
                        tags=tags_for(relpath),
                        metadata=metadata,
                    )
                    report["updated"].append(f"{relpath} -> {existing.id}")
        except Exception as exc:  # embed failure etc. — existing row untouched
            report["errors"].append(
                f"{secret_scan.safe_label(relpath)}: {type(exc).__name__}: {exc}"
            )

    orphans = await sync_to_async(_orphan_rows)(current_keys)
    for orphan in orphans:
        key = (orphan.metadata or {}).get("provenance", {}).get("key", "?")
        orphan_id = orphan.id  # delete() clears the pk
        if prune:
            await sync_to_async(orphan.delete)()
            report["pruned"].append(f"{key} ({orphan_id})")
        else:
            report["orphaned"].append(f"{key} ({orphan_id})")

    return report
