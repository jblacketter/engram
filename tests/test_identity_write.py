"""Dashboard file access: path allowlist, atomic writes, sync states."""

import hashlib
import os
import threading
from unittest.mock import AsyncMock, patch

import pytest
from asgiref.sync import async_to_sync

from core.models import Memory
from core.services.identity_service import (
    MAX_FILE_BYTES,
    IdentityConflict,
    IdentityFileError,
    IdentityFileMissing,
    IdentityPathInvalid,
    IdentityReadOnly,
    in_git,
    is_writable,
    provenance_key,
    read_dashboard_file,
    safe_write,
    sync,
    sync_states,
)


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def root(tmp_path):
    root = tmp_path / "identity"
    for sub in ("context", "projects", ".git"):
        (root / sub).mkdir(parents=True)
    (root / "identity.md").write_text("me")
    (root / "README.md").write_text("SECRET")
    (root / ".git" / "config").write_text("SECRET")
    (root / "context" / "notes.txt").write_text("SECRET")
    (tmp_path / "outside.md").write_text("SECRET")
    return root


BAD_PATHS = [
    "",
    ".git/config",
    "README.md",
    "context/notes.txt",
    "context/../identity.md",
    "../outside.md",
    "/etc/passwd",
    "identity.md\n",
    "context/a.md\n",
    "context/a\n.md",
    "context/a/b.md",
    "context/.md",
    "context/A.md",
    "projects/a_b.md",
]


@pytest.mark.parametrize("path", BAD_PATHS)
def test_disallowed_paths(root, path):
    with pytest.raises(IdentityPathInvalid) as exc:
        read_dashboard_file(root, path)
    assert "SECRET" not in str(exc.value)
    before = sorted(p for p in root.rglob("*"))
    with pytest.raises(IdentityPathInvalid):
        safe_write(root, path, "x", None)
    assert sorted(p for p in root.rglob("*")) == before


@pytest.mark.parametrize("target", [".git/config", "identity.md", "../outside.md", "missing"])
def test_symlinked_file_refused(root, target):
    link = root / "context" / "alias.md"
    link.symlink_to(root / target)
    with pytest.raises(IdentityFileMissing) as exc:
        read_dashboard_file(root, "context/alias.md")
    assert "SECRET" not in str(exc.value) and target not in str(exc.value)
    for base in (None, sha("SECRET"), sha("me")):
        with pytest.raises(IdentityFileMissing):
            safe_write(root, "context/alias.md", "pwned", base)
    assert link.is_symlink()
    assert (root / "identity.md").read_text() == "me"
    assert (root.parent / "outside.md").read_text() == "SECRET"


def test_symlinked_subdirectory_refused(root):
    (root / "context" / "notes.txt").unlink()
    (root / "context").rmdir()
    elsewhere = root / "projects"
    (elsewhere / "a.md").write_text("SECRET")
    (root / "context").symlink_to(elsewhere)
    with pytest.raises(IdentityFileMissing):
        read_dashboard_file(root, "context/a.md")
    with pytest.raises(IdentityFileMissing):
        safe_write(root, "context/new.md", "x", None)
    assert not (elsewhere / "new.md").exists()


def test_symlinked_root_is_allowed(root, tmp_path):
    link = tmp_path / "link"
    link.symlink_to(root)
    safe_write(link, "identity.md", "new", sha("me"))
    assert read_dashboard_file(link, "identity.md") == ("new", sha("new"))


def test_fifo_does_not_hang(root):
    os.mkfifo(root / "context" / "pipe.md")
    with pytest.raises(IdentityFileMissing):
        read_dashboard_file(root, "context/pipe.md")


def test_edit_preserves_mode_and_leaves_no_temp_files(root):
    (root / "identity.md").chmod(0o600)
    assert safe_write(root, "identity.md", "né\n", sha("me")) == sha("né\n")
    assert (root / "identity.md").read_text(encoding="utf-8") == "né\n"
    assert (root / "identity.md").stat().st_mode & 0o777 == 0o600
    assert not list(root.rglob("*.tmp"))


@pytest.mark.parametrize("umask,mode", [(0o077, 0o600), (0o022, 0o644)])
def test_new_files_respect_the_umask(root, umask, mode):
    previous = os.umask(umask)
    try:
        safe_write(root, "context/new.md", "private", None)
        (root / "identity.md").chmod(0o640)
        safe_write(root, "identity.md", "x", sha("me"))
        assert os.umask(umask) == umask  # not changed process-wide
    finally:
        os.umask(previous)
    assert (root / "context" / "new.md").stat().st_mode & 0o777 == mode
    assert (root / "identity.md").stat().st_mode & 0o777 == 0o640


def test_directory_named_like_a_file(root):
    (root / "context" / "archive.md").mkdir()
    before = len(os.listdir("/dev/fd"))
    for _ in range(5):
        with pytest.raises(IdentityFileMissing):
            read_dashboard_file(root, "context/archive.md")
    assert len(os.listdir("/dev/fd")) == before  # no leaked descriptors
    with pytest.raises(IdentityConflict):
        safe_write(root, "context/archive.md", "x", None)


def test_create_makes_missing_subdirectory(root):
    (root / "projects").rmdir()
    safe_write(root, "projects/engram.md", "p", None)
    assert (root / "projects" / "engram.md").read_text() == "p"


@pytest.mark.parametrize("base", [None, sha("older")])
def test_conflict_leaves_file_alone(root, base):
    with pytest.raises(IdentityConflict):
        safe_write(root, "identity.md", "x", base)
    assert (root / "identity.md").read_text() == "me"
    assert not list(root.rglob("*.tmp"))


def test_editing_a_deleted_file_conflicts(root):
    with pytest.raises(IdentityConflict):
        safe_write(root, "context/gone.md", "x", sha("old"))
    assert not (root / "context" / "gone.md").exists()


def test_size_limit_counts_bytes(root):
    safe_write(root, "context/max.md", "a" * MAX_FILE_BYTES, None)
    assert (root / "context" / "max.md").stat().st_size == MAX_FILE_BYTES
    for content in ("a" * (MAX_FILE_BYTES + 1), "é" * (MAX_FILE_BYTES // 2 + 1)):
        with pytest.raises(IdentityFileError):
            safe_write(root, "identity.md", content, sha("me"))
    assert (root / "identity.md").read_text() == "me"


@pytest.mark.parametrize("content", ["a\x00b", "\ud800"])
def test_unstorable_content_refused(root, content):
    with pytest.raises(IdentityFileError):
        safe_write(root, "identity.md", content, sha("me"))
    assert (root / "identity.md").read_text() == "me"


def test_read_only_root_and_file(root):
    (root / "identity.md").chmod(0o444)
    with pytest.raises(IdentityReadOnly):
        safe_write(root, "identity.md", "x", sha("me"))
    (root / "identity.md").chmod(0o644)
    root.chmod(0o555)
    try:
        assert not is_writable(root)
        with pytest.raises(IdentityReadOnly):
            safe_write(root, "identity.md", "x", sha("me"))
    finally:
        root.chmod(0o755)
    assert is_writable(root)
    assert (root / "identity.md").read_text() == "me"


@pytest.mark.parametrize("path,base", [("identity.md", sha("me")), ("context/new.md", None)])
def test_concurrent_saves_have_one_winner(root, path, base):
    barrier = threading.Barrier(8)
    results = []

    def save(i):
        barrier.wait()
        try:
            safe_write(root, path, f"v{i}", base)
            results.append(f"v{i}")
        except IdentityConflict:
            results.append(None)

    threads = [threading.Thread(target=save, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    winners = [r for r in results if r]
    assert len(results) == 8 and len(winners) == 1
    assert (root / path).read_text() == winners[0]


def test_in_git(tmp_path):
    (tmp_path / "repo" / "identity").mkdir(parents=True)
    assert not in_git(tmp_path / "repo" / "identity")
    (tmp_path / "repo" / ".git").write_text("gitdir: x")  # worktree style
    assert in_git(tmp_path / "repo" / "identity")


@pytest.mark.django_db
def test_sync_states(root):
    def row(path, content, system="identity_sync"):
        provenance = {"system": system, "key": provenance_key(path), "sha256": sha(content)}
        Memory.objects.create(
            content=content, embedding=[0.1] * 768, metadata={"provenance": provenance}
        )

    files = {"synced": "s", "changed": "new", "dup": "d", "other-system": "o"}
    for name, content in files.items():
        (root / "context" / f"{name}.md").write_text(content)
    row("context/synced.md", "s")
    row("context/changed.md", "old")
    row("context/dup.md", "d")
    row("context/dup.md", "d")
    row("context/other-system.md", "o", system="something-else")
    (root / "context" / "Bad.md").write_text("x")
    (root / "context" / "archive.md").mkdir()
    (root / "context" / "binary.md").write_bytes(b"\xff\xfe")
    (root / "context" / "alias.md").symlink_to(root / "identity.md")
    (root / "projects").rmdir()
    (root / "projects").symlink_to(root / "context")

    states = {s["path"]: s["state"] for s in sync_states(root)}
    assert states == {
        "identity.md": "not_synced",
        "context/synced.md": "synced",
        "context/changed.md": "changed",
        "context/dup.md": "duplicate",
        "context/other-system.md": "not_synced",
        "context/Bad.md": "rejected",
        "context/archive.md": "rejected",
        "context/binary.md": "rejected",
        "context/alias.md": "linked",
        "projects/": "linked",
    }


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("key", [["a"], {"a": 1}, 7, None])
def test_malformed_provenance_is_ignored(root, key):
    bad = Memory.objects.create(
        content="bad",
        embedding=[0.1] * 768,
        metadata={"provenance": {"system": "identity_sync", "key": key}},
    )
    with patch("core.services.memory_service.embed", new=AsyncMock(return_value=[0.1] * 768)):
        assert [s["state"] for s in sync_states(root)] == ["not_synced"]
        report = async_to_sync(sync)(root, prune=True)
    assert len(report["created"]) == 1
    assert report["orphaned"] == report["pruned"] == report["errors"] == []
    assert Memory.objects.filter(pk=bad.pk).exists()
    assert [s["state"] for s in sync_states(root)] == ["synced"]
