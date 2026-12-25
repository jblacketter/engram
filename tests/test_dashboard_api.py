"""Owner-only dashboard endpoints (Phase 14): guard, reads, writes, sync."""

import json
from unittest.mock import AsyncMock, patch

import pytest
from django.conf import settings as django_settings
from django.contrib.auth.models import User
from django.core.cache import cache
from rest_framework.test import APIClient

from api import dashboard_views, urls
from api.permissions import OwnerOnly
from core.models import AgentKey, Memory
from core.services import identity_service, scoping
from engram.settings import base as base_settings

OWNER_KEY = "owner-secret"

# (method, path, body, status an owner gets)
ROUTES = [
    ("get", "/api/projects/", None, 200),
    ("get", "/api/projects/engram/", None, 200),
    ("get", "/api/identity/", None, 200),
    ("get", "/api/identity/file/?path=identity.md", None, 200),
    (
        "put",
        "/api/identity/file/",
        {"path": "context/new.md", "content": "x", "base_sha256": None},
        200,
    ),
    ("post", "/api/identity/sync/", {}, 200),
    ("get", "/api/agent-keys/", None, 200),
    ("get", "/api/digests/", None, 200),
]
each_route = pytest.mark.parametrize("method,path,body,ok", ROUTES)


@pytest.fixture(autouse=True)
def embed():
    with patch("core.services.memory_service.embed", new_callable=AsyncMock) as m:
        m.return_value = [0.1] * 768
        yield m


@pytest.fixture(autouse=True)
def root(tmp_path, settings):
    settings.ENGRAM_IDENTITY_DIR = str(tmp_path)
    settings.REST_API_KEY = ""
    settings.EMBEDDING_PROVIDER = "ollama"
    (tmp_path / "context").mkdir()
    (tmp_path / "projects").mkdir()
    (tmp_path / "identity.md").write_text("I am me")
    cache.clear()  # throttle counters
    return tmp_path


@pytest.fixture
def seeded(transactional_db):
    make_memory("status", ["domain:engram", "type:project-status"])


def make_memory(content, tags, **kwargs):
    return Memory.objects.create(content=content, tags=tags, embedding=[0.1] * 768, **kwargs)


def call(method, path, body=None, client=None, **extra):
    extra.setdefault("HTTP_HOST", "localhost:8000")
    return getattr(client or APIClient(), method)(path, body, format="json", **extra)


def assert_untouched(root):
    assert not (root / "context" / "new.md").exists()
    assert not Memory.objects.filter(source="identity-sync").exists()


# --- Guard ------------------------------------------------------------------


def test_every_dashboard_route_is_owner_only_and_covered():
    views = {
        p.callback.view_class
        for p in urls.urlpatterns
        if p.callback.view_class.__module__ == dashboard_views.__name__
    }
    assert len(views) == 7
    assert all(v.permission_classes == [OwnerOnly] for v in views)


@each_route
def test_agent_key_denied(seeded, root, method, path, body, ok):
    plain, key_hash = scoping.generate_key()
    AgentKey.objects.create(
        name="a", key_hash=key_hash, default_domain="engram", allowed_domains=["engram"]
    )
    response = call(method, path, body, HTTP_AUTHORIZATION=f"Bearer {plain}")
    assert response.status_code == 403
    assert_untouched(root)


@each_route
def test_owner_key_allowed_from_anywhere(seeded, settings, method, path, body, ok):
    settings.REST_API_KEY = OWNER_KEY
    response = call(
        method,
        path,
        body,
        HTTP_AUTHORIZATION=f"Bearer {OWNER_KEY}",
        HTTP_HOST="engram.lan",
        REMOTE_ADDR="192.168.1.9",
    )
    assert response.status_code == ok, response.content


@each_route
def test_session_user_allowed_with_csrf(seeded, settings, method, path, body, ok):
    settings.REST_API_KEY = OWNER_KEY
    client = APIClient(enforce_csrf_checks=True)
    client.force_login(User.objects.create_user("me"))
    extra = {"HTTP_HOST": "engram.lan", "REMOTE_ADDR": "192.168.1.9"}
    if method != "get":
        assert call(method, path, body, client, **extra).status_code == 403
        client.cookies["csrftoken"] = "a" * 32
        extra["HTTP_X_CSRFTOKEN"] = "a" * 32
    assert call(method, path, body, client, **extra).status_code == ok


@each_route
def test_anonymous_denied_when_key_is_set(seeded, settings, root, method, path, body, ok):
    settings.REST_API_KEY = OWNER_KEY
    assert call(method, path, body).status_code == 403
    assert_untouched(root)


@each_route
def test_anonymous_loopback_denied_outside_development(
    seeded, settings, root, method, path, body, ok
):
    settings.DASHBOARD_ALLOW_ANONYMOUS_LOOPBACK = base_settings.DASHBOARD_ALLOW_ANONYMOUS_LOOPBACK
    assert call(method, path, body).status_code == 403
    assert_untouched(root)


def test_base_setting_is_off_and_ignores_the_environment():
    assert base_settings.DASHBOARD_ALLOW_ANONYMOUS_LOOPBACK is False
    source = open(base_settings.__file__).read()
    assert "DASHBOARD_ALLOW_ANONYMOUS_LOOPBACK = False" in source


@each_route
@pytest.mark.parametrize(
    "extra",
    [
        {},
        {"HTTP_ORIGIN": "http://localhost:8000"},
        {"HTTP_ORIGIN": "http://localhost:5173"},
        {"HTTP_HOST": "127.0.0.1:8000"},
        {"HTTP_HOST": "[::1]:8000", "REMOTE_ADDR": "::1"},
    ],
)
def test_anonymous_loopback_allowed_in_development(seeded, method, path, body, ok, extra):
    assert call(method, path, body, **extra).status_code == ok


@each_route
@pytest.mark.parametrize(
    "extra",
    [
        {"HTTP_ORIGIN": "https://evil.example"},
        {"HTTP_ORIGIN": "http://localhost:9999"},
        {"HTTP_ORIGIN": "null"},
        {"HTTP_HOST": "evil.example:8000"},
        {"HTTP_HOST": "localhost.evil.example"},
        {"REMOTE_ADDR": "192.168.1.9"},
        {"REMOTE_ADDR": "192.168.1.9", "HTTP_X_FORWARDED_FOR": "127.0.0.1"},
        {"REMOTE_ADDR": ""},
    ],
)
def test_anonymous_denied_unless_direct_loopback(seeded, root, method, path, body, ok, extra):
    assert call(method, path, body, **extra).status_code == 403
    assert_untouched(root)


def test_development_cors_is_not_open(client, db):
    assert not getattr(django_settings, "CORS_ALLOW_ALL_ORIGINS", False)
    header = "Access-Control-Allow-Origin"
    evil = client.get("/api/health/", HTTP_ORIGIN="https://evil.example")
    assert header not in evil.headers
    vite = client.get("/api/health/", HTTP_ORIGIN="http://localhost:5173")
    assert vite.headers[header] == "http://localhost:5173"


# --- Identity ---------------------------------------------------------------


def test_edit_then_stale_save_conflicts(db, root):
    loaded = call("get", "/api/identity/file/?path=identity.md").json()
    assert loaded["content"] == "I am me"
    body = {"path": "identity.md", "content": " v2\n", "base_sha256": loaded["sha256"]}
    saved = call("put", "/api/identity/file/", body)
    assert saved.status_code == 200
    assert (root / "identity.md").read_text() == " v2\n"  # whitespace kept
    stale = call("put", "/api/identity/file/", {**body, "content": "v3"})
    assert (stale.status_code, stale.json()["code"]) == (409, "conflict")
    assert (root / "identity.md").read_text() == " v2\n"
    assert not Memory.objects.exists()  # saving never syncs


@pytest.mark.parametrize(
    "body",
    [
        {"path": "identity.md", "content": "x"},  # base_sha256 omitted
        {"path": "../x.md", "content": "x", "base_sha256": None},
        {"path": "context/Bad Slug.md", "content": "x", "base_sha256": None},
        {"path": "context/a.md", "content": "a\x00b", "base_sha256": None},
    ],
)
def test_invalid_write_is_400(db, root, body):
    response = call("put", "/api/identity/file/", body)
    assert (response.status_code, response.json()["code"]) == (400, "invalid")
    assert (root / "identity.md").read_text() == "I am me"


def test_form_encoded_write_rejected(db, root):
    response = APIClient().put(
        "/api/identity/file/",
        "path=identity.md&content=x&base_sha256=",
        content_type="application/x-www-form-urlencoded",
        HTTP_HOST="localhost",
    )
    assert response.status_code == 415


def test_read_refusal_leaks_nothing(db, root):
    (root / ".git").mkdir()
    (root / ".git" / "config").write_text("TOPSECRET")
    (root / "context" / "alias.md").symlink_to(root / ".git" / "config")
    for path, expected in ((".git/config", 400), ("context/alias.md", 404)):
        response = call("get", f"/api/identity/file/?path={path}")
        assert response.status_code == expected
        assert b"TOPSECRET" not in response.content
    listing = call("get", "/api/identity/")
    assert b"config" not in listing.content
    assert {"path": "context/alias.md", "state": "linked", "reason": None} in listing.json()[
        "files"
    ]


def test_read_only_directory(db, root):
    root.chmod(0o555)
    try:
        assert call("get", "/api/identity/").json()["writable"] is False
        sha = call("get", "/api/identity/file/?path=identity.md").json()["sha256"]
        body = {"path": "identity.md", "content": "x", "base_sha256": sha}
        response = call("put", "/api/identity/file/", body)
        assert (response.status_code, response.json()["code"]) == (409, "read_only")
        assert (root / "identity.md").read_text() == "I am me"
    finally:
        root.chmod(0o755)


def test_missing_directory(db, root, settings):
    settings.ENGRAM_IDENTITY_DIR = str(root / "nope")
    assert call("get", "/api/identity/").json() == {
        "exists": False,
        "writable": False,
        "in_git": False,
        "files": [],
    }
    assert call("post", "/api/identity/sync/", {}).status_code == 404


def test_sync_reports_and_never_deletes(transactional_db, root):
    report = call("post", "/api/identity/sync/", {}).json()
    assert len(report["created"]) == 1
    (root / "identity.md").unlink()
    report = call("post", "/api/identity/sync/", {}).json()
    assert len(report["orphaned"]) == 1
    assert Memory.objects.count() == 1


def test_sync_busy_is_409(db):
    with patch.object(identity_service, "sync", side_effect=identity_service.IdentitySyncBusy()):
        response = call("post", "/api/identity/sync/", {})
    assert (response.status_code, response.json()["code"]) == (409, "sync_busy")


# --- Projects, keys, digests --------------------------------------------------


def test_project_detail(db):
    make_memory("s", ["domain:a/b", "type:project-status"])
    make_memory("c", ["domain:a/b", "type:checkpoint"])
    body = call("get", "/api/projects/a%2Fb/").json()
    assert body["status"]["content"] == "s"
    assert [c["content"] for c in body["checkpoints"]] == ["c"]
    assert call("get", "/api/projects/unknown/").status_code == 404


def test_agent_keys_never_expose_the_hash(db):
    _, key_hash = scoping.generate_key()
    AgentKey.objects.create(name="a", key_hash=key_hash, default_domain="d", allowed_domains=["d"])
    response = call("get", "/api/agent-keys/")
    assert set(response.json()[0]) == {
        "name",
        "default_domain",
        "allowed_domains",
        "is_active",
        "created_at",
        "last_used_at",
    }
    assert key_hash not in json.dumps(response.json())


def test_digests_newest_five(db):
    for i in range(6):
        make_memory(f"d{i}", ["type:digest"])
    make_memory("other", ["domain:x"])
    contents = [d["content"] for d in call("get", "/api/digests/").json()]
    assert contents == ["d5", "d4", "d3", "d2", "d1"]
