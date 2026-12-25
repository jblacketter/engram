"""A secret is refused on every write path: nothing stored, nothing embedded,
and the value never repeated in a response, report, command output or log."""

import base64
import json
import logging
import socket
from io import StringIO
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client
from fastmcp import Client as FastMCPClient
from fastmcp.exceptions import ToolError
from rest_framework.test import APIClient

from core.models import AgentKey, Memory
from core.services import identity_service, memory_service, scoping, tagteam_ingest
from core.services.secret_scan import SecretFound
from ingestion.obsidian_importer import import_vault
from mcp_server.server import mcp
from mcp_server.tools import ingest as mcp_ingest
from mcp_server.tools import memory as mcp_memory
from mcp_server.tools import onboard as mcp_onboard

# Put together at run time so that secret scanners don't see a token here
RANDOM_PART = "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
SECRET = "gh" + "p_" + RANDOM_PART
VECTOR = [0.1] * 768

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def embed():
    with patch(
        "core.services.memory_service.embed", new_callable=AsyncMock, return_value=VECTOR
    ) as mock:
        yield mock


@pytest.fixture(autouse=True)
def logs_stay_clean(caplog):
    caplog.set_level(logging.DEBUG)
    yield
    assert RANDOM_PART.lower() not in caplog.text.lower()


@pytest.fixture
def blocked(embed):
    """Assert that a result refuses the secret and that nothing was written."""

    def verify(output, names_the_rule=True):
        text = output if isinstance(output, str) else json.dumps(output)
        assert RANDOM_PART.lower() not in text.lower()
        if names_the_rule:
            assert "looks like a GitHub token" in text
        embed.assert_not_called()
        assert Memory.objects.count() == 0

    return verify


def store(content="clean", **fields):
    """A row written around the service, as one from before this check would be."""
    return Memory.objects.create(content=content, embedding=VECTOR, **fields)


def b64(text):
    return base64.b64encode(text.encode()).decode()


# --- REST --------------------------------------------------------------------


@pytest.mark.parametrize(
    "fields",
    [
        {"content": f"one\ntwo {SECRET}"},
        {"content": "x", "tags": [SECRET]},
        {"content": "x", "source": SECRET},
        {"content": "x", "metadata": {"deep": [{"a": SECRET}]}},
        {"content": "x", "metadata": {SECRET: "a"}},
    ],
)
def test_rest_create(fields, blocked):
    response = APIClient().post("/api/memories/", fields, format="json")
    assert response.status_code == 400
    assert response.json()["code"] == "secret_detected"
    blocked(response.json())


def test_rest_patch_leaves_the_row_alone(embed):
    memory = store(tags=["a"])
    for fields in ({"content": SECRET}, {"tags": [SECRET]}, {"metadata": {"k": SECRET}}):
        response = APIClient().patch(f"/api/memories/{memory.pk}/", fields, format="json")
        assert (response.status_code, response.json()["code"]) == (400, "secret_detected")
        assert RANDOM_PART not in response.content.decode()
    embed.assert_not_called()
    memory.refresh_from_db()
    assert (memory.content, memory.tags, memory.metadata) == ("clean", ["a"], {})


def test_an_old_row_with_a_secret_can_still_be_changed():
    memory = store(SECRET)
    async_to_sync(memory_service.update_memory)(memory.pk, importance=0.9)
    async_to_sync(memory_service.update_memory)(memory.pk, tags=["old"])
    async_to_sync(memory_service.update_memory)(memory.pk, content="cleaned up")
    memory.refresh_from_db()
    assert (memory.importance, memory.tags, memory.content) == (0.9, ["old"], "cleaned up")


def test_disallowed_domain_name_is_withheld(blocked):
    plaintext, key_hash = scoping.generate_key()
    AgentKey.objects.create(
        name="a", key_hash=key_hash, default_domain="mine", allowed_domains=["mine"]
    )
    client = APIClient(HTTP_AUTHORIZATION=f"Bearer {plaintext}")
    body = {"content": "x", "tags": [f"domain:{SECRET}"]}
    written = client.post("/api/memories/", body, format="json")
    read = client.get("/api/memories/", {"tags": f"domain:{SECRET}"})
    for response in (written, read):
        assert response.status_code == 403
        assert "(name withheld)" in response.json()["error"]
        blocked(response.json(), names_the_rule=False)


@pytest.mark.parametrize(
    "fields",
    [
        {"content": 'password: "four words for testing"'},
        {"content": "password: 'a bc de fg'"},
        {"content": "x", "metadata": {"password": "four words for testing"}},
        {"content": "x", "metadata": {"login": {"password": "a bc de fg"}}},
    ],
)
def test_passphrases_with_spaces(fields, embed):
    with pytest.raises(SecretFound, match="looks like a password"):
        async_to_sync(memory_service.create_memory)(**fields)
    embed.assert_not_called()
    assert Memory.objects.count() == 0

    old = store(**fields)
    out = StringIO()
    with pytest.raises(SystemExit):
        call_command("scan_secrets", stdout=out)
    assert f"{old.pk}  " in out.getvalue() and "looks like a password" in out.getvalue()
    assert "words" not in out.getvalue() and "bc de" not in out.getvalue()


@pytest.mark.parametrize(
    "content,rule",
    [
        ("FlyV1 fm" + "2_" + RANDOM_PART, "a Fly.io token"),
        (f"fly secrets set SENDGRID={RANDOM_PART}", "a value in a secrets command"),
        (f"echo {RANDOM_PART} | fly secrets set A=-", "a value in a secrets command"),
        (f"ENCRYPTION_KEY={RANDOM_PART}", "a key or token"),
    ],
)
def test_fly_secrets(content, rule, embed):
    message = f"Blocked: content line 1 looks like {rule}. Remove it and try again."
    response = APIClient().post("/api/memories/", {"content": content}, format="json")
    assert response.status_code == 400
    assert response.json() == {"error": message, "code": "secret_detected"}
    reply = async_to_sync(mcp_memory.store_memory.fn)(content=content)
    assert reply.startswith(message) and RANDOM_PART not in reply
    embed.assert_not_called()
    assert Memory.objects.count() == 0

    old = store(content)
    out = StringIO()
    with pytest.raises(SystemExit):
        call_command("scan_secrets", stdout=out)
    assert f"{old.pk}  content line 1: looks like {rule}\n" in out.getvalue()
    assert RANDOM_PART not in out.getvalue()


# --- Files -------------------------------------------------------------------

LONG = "An ordinary sentence about nothing at all. " * 200


@pytest.mark.parametrize("name,text", [("n.md", LONG + SECRET), (f"{SECRET}.md", "x")])
def test_rest_file(name, text, blocked):
    from django.core.files.uploadedfile import SimpleUploadedFile

    upload = SimpleUploadedFile(name, text.encode())
    response = APIClient().post("/api/ingest/file/", {"file": upload}, format="multipart")
    assert (response.status_code, response.json()["code"]) == (400, "secret_detected")
    blocked(response.json())


def test_secret_in_a_file_extension(blocked):
    result = async_to_sync(mcp_ingest.ingest_file.fn)(b64("x"), f"notes.{SECRET}")
    blocked(result)


def test_secret_split_by_a_chunk_boundary_stores_nothing(blocked):
    text = f"{LONG}\n\nkey {SECRET}"
    cut = len(text) - 20
    with patch("ingestion.file_ingestor.chunk_text", return_value=[text[:cut], text[cut:]]):
        blocked(async_to_sync(mcp_ingest.ingest_file.fn)(b64(text), "n.md"))


def test_mixed_batch_keeps_the_clean_items():
    items = [
        {"type": "file", "filename": "a.md", "content_base64": b64("fine")},
        {"type": "file", "filename": "b.md", "content_base64": b64(SECRET)},
        {"type": "url", "url": f"https://example.com/?t={SECRET}"},
        {"type": "file", "filename": "c.md", "content_base64": b64("also fine")},
    ]
    response = APIClient().post("/api/ingest/batch/", {"items": items}, format="json")
    assert response.status_code == 200
    results = response.json()["results"]
    assert [r["status"] for r in results] == ["ok", "error", "error", "ok"]
    assert [r.get("code") for r in results] == [None, "secret_detected", "secret_detected", None]
    assert set(results[1]) == {"index", "type", "status", "error", "code"}
    assert RANDOM_PART not in response.content.decode()
    assert set(Memory.objects.values_list("content", flat=True)) == {"fine", "also fine"}


def test_batch_type_error_does_not_quote_the_input(blocked):
    body = {"items": [{"type": SECRET}]}
    response = APIClient().post("/api/ingest/batch/", body, format="json")
    assert response.status_code == 400
    blocked(response.json(), names_the_rule=False)


# --- URLs --------------------------------------------------------------------


class Web:
    """A stand-in for DNS and HTTP that records what was looked up."""

    def __init__(self, pages):
        self.pages, self.hosts, self.fetched = pages, [], []

    def getaddrinfo(self, host, *args):
        self.hosts.append(host)
        return [(2, 1, 6, "", ("93.184.216.34", 0))]

    def handle(self, request):
        self.fetched.append(str(request.url))
        return self.pages[str(request.url)]


@pytest.fixture
def web():
    site = Web({})
    real_client = httpx.AsyncClient

    def client(**kwargs):
        return real_client(transport=httpx.MockTransport(site.handle), **kwargs)

    with (
        # The name in this module only: the database driver uses socket too
        patch(
            "ingestion.url_scraper.socket", MagicMock(wraps=socket, getaddrinfo=site.getaddrinfo)
        ),
        patch("ingestion.url_scraper.httpx.AsyncClient", client),
    ):
        yield site


@pytest.mark.parametrize(
    "url",
    [
        f"https://example.com/?key={SECRET}",
        f"https://{SECRET}.example.com/",
        "https://example.com/?next=%2F" + SECRET.replace("_", "%5F"),
    ],
)
def test_blocked_url_is_never_resolved_or_fetched(url, web, blocked):
    response = APIClient().post("/api/ingest/url/", {"url": url}, format="json")
    assert response.status_code == 400
    if "code" in response.json():
        blocked(response.json())
    else:  # refused even earlier, as an invalid URL
        blocked(response.json(), names_the_rule=False)
    blocked(async_to_sync(mcp_ingest.store_from_url.fn)(url))
    assert (web.hosts, web.fetched) == ([], [])


@pytest.mark.parametrize("target", [f"/next?t={SECRET}", f"https://other.example/{SECRET}"])
def test_blocked_redirect_is_not_followed(target, web, blocked):
    web.pages["https://example.com/"] = httpx.Response(302, headers={"location": target})
    result = async_to_sync(mcp_ingest.store_from_url.fn)("https://example.com/")
    blocked(result)
    assert (web.hosts, web.fetched) == (["example.com"], ["https://example.com/"])


@pytest.mark.parametrize(
    "html",
    [f"<body><p>{LONG}</p><p>{SECRET}</p></body>", f"<title>{SECRET}</title><body>x</body>"],
)
def test_page_with_a_secret(html, web, blocked):
    web.pages["https://example.com/"] = httpx.Response(200, text=html)
    blocked(async_to_sync(mcp_ingest.store_from_url.fn)("https://example.com/"))


# --- MCP, vault, sync, digest ------------------------------------------------


def test_mcp_store_and_update(embed):
    memory = store()
    results = [
        async_to_sync(mcp_memory.store_memory.fn)(content=f"key {SECRET}"),
        async_to_sync(mcp_memory.update_memory.fn)(str(memory.pk), content=SECRET),
    ]
    for result in results:
        assert result == (
            "Blocked: content line 1 looks like a GitHub token. Remove it and try again. "
            "Do not encode, split or disguise the value to get it stored."
        )
    embed.assert_not_called()
    assert list(Memory.objects.values_list("content", flat=True)) == ["clean"]


@pytest.mark.parametrize(
    "arguments",
    [
        {"content": "x", "importance": SECRET},
        {"content": [f"a longer value that gets shortened in the middle {SECRET}"]},
        {"content": "x", SECRET: 1},
    ],
)
async def test_mcp_argument_errors_do_not_quote_the_input(arguments, embed):
    async with FastMCPClient(mcp) as client:
        with pytest.raises(ToolError, match="Invalid arguments") as caught:
            await client.call_tool("store_memory", arguments)
    message = str(caught.value)
    # No piece of it either: the framework's own message is cut in the middle
    assert not any(RANDOM_PART[i : i + 6] in message for i in range(len(RANDOM_PART) - 5))
    embed.assert_not_called()


def test_vault_import_skips_only_the_blocked_notes(tmp_path):
    (tmp_path / "ok.md").write_text("fine")
    (tmp_path / "body.md").write_text(f"{LONG}\n\n{SECRET}")
    (tmp_path / "front.md").write_text("---\npassword: letmein\n---\nbody")
    (tmp_path / f"{SECRET}.md").write_text("x")
    results = async_to_sync(import_vault)(str(tmp_path))
    assert {r["file"]: r.get("code") for r in results} == {
        "ok.md": None,
        "body.md": "secret_detected",
        "front.md": "secret_detected",
        "(name withheld)": "secret_detected",
    }
    assert RANDOM_PART not in json.dumps(results) and "letmein" not in json.dumps(results)
    assert Memory.objects.count() == 1


def test_ingest_command_output(tmp_path):
    for name, text in ((f"{SECRET}.md", "x"), ("n.md", SECRET), (f"{SECRET}.exe", "x")):
        path = tmp_path / name
        path.write_text(text)
        with pytest.raises(CommandError) as caught:
            call_command("ingest", file=str(path))
        assert RANDOM_PART not in str(caught.value)
    with pytest.raises(CommandError) as caught:
        call_command("ingest", file=str(tmp_path / f"missing-{SECRET}.md"))
    assert RANDOM_PART not in str(caught.value)
    assert Memory.objects.count() == 0


def test_identity_sync(tmp_path):
    (tmp_path / "context").mkdir()
    (tmp_path / "identity.md").write_text("first")
    async_to_sync(identity_service.sync)(tmp_path)
    (tmp_path / "identity.md").write_text(SECRET)
    (tmp_path / "context" / f"{SECRET}.md").write_text("x")
    report = async_to_sync(identity_service.sync)(tmp_path)
    assert [e.split(" line")[0] for e in report["errors"]] == [
        "identity.md: SecretFound: Blocked: content"
    ]
    assert len(report["rejected"]) == 1  # a name that is not a valid topic
    assert RANDOM_PART not in json.dumps(report)
    assert list(Memory.objects.values_list("content", flat=True)) == ["first"]


def test_tagteam_ingest(tmp_path, blocked):
    folder = tmp_path / "docs" / "handoffs"
    folder.mkdir(parents=True)
    rounds = [
        {"role": "lead", "action": "SUBMIT_FOR_REVIEW", "content": f"used {SECRET}"},
        {"role": "reviewer", "action": "APPROVE", "content": "ok"},
    ]
    text = "\n".join(json.dumps(r) for r in rounds)
    (folder / "phase-one_plan_rounds.jsonl").write_text(text)
    report = async_to_sync(tagteam_ingest.ingest_repo)(tmp_path, "proj")
    assert len(report["errors"]) == 1
    blocked(report)


def test_paths_in_command_and_tool_messages(tmp_path, settings, capsys):
    missing = tmp_path / SECRET
    settings.ENGRAM_IDENTITY_DIR = str(missing)
    with pytest.raises(SystemExit):
        call_command("sync_identity")
    reply = async_to_sync(mcp_onboard.sync_identity.fn)()
    assert "not found: (name withheld)" in reply
    with pytest.raises(SystemExit):
        call_command("ingest_tagteam_cycles", repo=str(missing))
    replies = [
        async_to_sync(mcp_onboard.onboard_agent.fn)(domain=SECRET),
        call_command("init_identity"),  # creates the directory
        call_command("init_identity"),
        call_command("ingest_tagteam_cycles", repo=str(missing), domain="proj"),
    ]
    shown = capsys.readouterr()
    assert "identity directory not found: (name withheld)" in shown.err
    assert "not a readable directory: (name withheld)" in shown.err
    assert "no rendered exports found under docs/handoffs/ in (name withheld)" in shown.out
    assert "nothing to do, (name withheld)" in shown.out
    assert RANDOM_PART not in shown.out + shown.err + reply + str(replies)


def test_digest(embed):
    store(SECRET, access_count=5)
    out, err = StringIO(), StringIO()
    with pytest.raises(SystemExit):
        call_command("maintenance", digest=True, stdout=out, stderr=err)
    assert "looks like a GitHub token" in err.getvalue()
    assert RANDOM_PART not in out.getvalue() + err.getvalue()
    embed.assert_not_called()
    assert Memory.objects.count() == 1


# --- Enrichment --------------------------------------------------------------


@pytest.fixture
def model():
    """Set what the language model answers to the tag and entity prompts."""
    replies = {"tags": {"tags": ["good-tag"]}, "entities": {"people": ["Ada Byron"]}}

    async def chat_json(system_prompt, content):
        return replies["tags" if "tag extraction" in system_prompt else "entities"]

    with (
        patch("intelligence.auto_tagger.chat_json", side_effect=chat_json) as tagger,
        patch("intelligence.entity_extractor.chat_json", side_effect=chat_json) as extractor,
    ):
        yield MagicMock(replies=replies, tagger=tagger, extractor=extractor)


BAD_TAGS = {"tags": ["good-tag", SECRET]}
BAD_ENTITIES = {"people": ["Ada Byron"], "projects": [SECRET]}


@pytest.mark.parametrize("automatic", [True, False])
@pytest.mark.parametrize("bad", ["tags", "entities"])
def test_one_blocked_enrichment_does_not_stop_the_other(bad, automatic, model, settings):
    model.replies[bad] = BAD_TAGS if bad == "tags" else BAD_ENTITIES
    err = StringIO()
    if automatic:
        settings.AUTO_ENRICH_ON_CREATE = True
        response = APIClient().post("/api/memories/", {"content": "fine"}, format="json")
        assert response.status_code == 201
        memory = Memory.objects.get()
    else:
        memory = store("fine")
        call_command("enrich", id=str(memory.pk), stdout=StringIO(), stderr=err)
        assert str(memory.pk) in err.getvalue()
        assert "looks like a GitHub token" in err.getvalue()
        assert RANDOM_PART not in err.getvalue()
        memory.refresh_from_db()
    assert memory.tags == ([] if bad == "tags" else ["good-tag"])
    people = memory.metadata.get("entities", {}).get("people")
    assert people == (["Ada Byron"] if bad == "tags" else None)


def test_an_old_row_with_a_secret_is_not_sent_to_the_model(model):
    memory = store(SECRET)
    err = StringIO()
    call_command("enrich", id=str(memory.pk), stdout=StringIO(), stderr=err)
    assert "Blocked: content line 1" in err.getvalue() and RANDOM_PART not in err.getvalue()
    model.tagger.assert_not_called()
    model.extractor.assert_not_called()
    memory.refresh_from_db()
    assert (memory.tags, memory.metadata) == ([], {})


@pytest.fixture
def ollama():
    """Answer the tag and entity prompts at the HTTP level."""
    replies = {"tags": '{"tags": ["good-tag"]}', "entities": '{"people": ["Ada Byron"]}'}

    async def post(self, url, json):
        prompt = json["messages"][0]["content"]
        text = replies["tags" if "tag extraction" in prompt else "entities"]
        request = httpx.Request("POST", url)
        return httpx.Response(200, json={"message": {"content": text}}, request=request)

    with patch("httpx.AsyncClient.post", post):
        yield replies


@pytest.mark.parametrize("bad", ["tags", "entities"])
def test_non_json_reply_with_a_secret_is_blocked_not_replaced(bad, ollama):
    """The fallback has something to offer for both fields, and must not run."""
    ollama[bad] = f"Sure! The key is {SECRET}"
    memory = store("Grace Hopper deploys python python")
    err = StringIO()
    call_command("enrich", id=str(memory.pk), stdout=StringIO(), stderr=err)
    assert "Blocked: the model reply looks like a GitHub token" in err.getvalue()
    memory.refresh_from_db()
    if bad == "tags":
        assert memory.tags == []
        assert memory.metadata["entities"]["people"] == ["Ada Byron"]
    else:
        assert memory.tags == ["good-tag"]
        assert memory.metadata == {}


def test_ordinary_non_json_reply_still_falls_back(ollama, caplog):
    ollama["tags"] = "Sure! Here are some tags"
    memory = store("python deploys python")
    call_command("enrich", id=str(memory.pk), stdout=StringIO(), stderr=StringIO())
    memory.refresh_from_db()
    assert "python" in memory.tags
    assert "non-JSON content (24 characters)" in caplog.text
    assert "Here are some tags" not in caplog.text


# --- Admin and scan_secrets --------------------------------------------------


def test_admin_can_view_and_delete_but_not_write():
    get_user_model().objects.create_superuser("root", password="x")
    client = Client()
    client.login(username="root", password="x")
    memory = store()
    change = f"/admin/core/memory/{memory.pk}/change/"
    for url in ("/admin/core/memory/add/", change):
        for extra in ({}, {"importance": "not a number", "created_at_0": "bad"}):
            response = client.post(url, {"content": SECRET, "source": SECRET, **extra})
            assert response.status_code == 403
            assert RANDOM_PART not in response.content.decode()
    memory.refresh_from_db()
    assert memory.content == "clean" and Memory.objects.count() == 1

    page = client.get(change)
    assert page.status_code == 200 and "clean" in page.content.decode()
    assert client.get("/admin/core/memory/").status_code == 200
    client.post(f"/admin/core/memory/{memory.pk}/delete/", {"post": "yes"})
    assert Memory.objects.count() == 0


def test_scan_secrets_command():
    clean = store()
    out = StringIO()
    call_command("scan_secrets", stdout=out)
    assert out.getvalue() == "1 memories scanned, 0 with possible secrets\n"

    bad = store(f"a\n{SECRET}", metadata={SECRET: 1})
    out = StringIO()
    with pytest.raises(SystemExit) as caught:
        call_command("scan_secrets", stdout=out)
    assert caught.value.code == 1
    assert out.getvalue().splitlines() == [
        f"{bad.pk}  content line 2: looks like a GitHub token",
        f"{bad.pk}  metadata: looks like a GitHub token",
        "2 memories scanned, 1 with possible secrets",
    ]
    assert str(clean.pk) not in out.getvalue()


def test_the_exception_does_not_carry_the_value():
    with pytest.raises(SecretFound) as caught:
        async_to_sync(memory_service.create_memory)(content=SECRET)
    assert RANDOM_PART not in repr(vars(caught.value)) + repr(caught.value.args)
