"""The detector: what it must catch, what it must leave alone, and its speed.

Fake secrets are put together at run time so that secret scanners, GitHub's push
protection included, do not see a token in this file.
"""

import random
import time

import pytest

from core.services import secret_scan
from core.services.secret_scan import SecretFound, check, check_document, check_url, find_secrets

BODY = "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8s9T0"

FORMATS = {
    "a private key": "-----BEGIN RSA PRIVATE " + "KEY-----",
    "an AWS access key": "AK" + "IA" + "ABCDEFGH12345678",
    "a GitHub token": "gh" + "p_" + BODY,
    "a GitLab token": "gl" + "pat-" + BODY[:20],
    "a Slack token": "xo" + "xb-" + "123456789012-" + BODY[:24],
    "a Slack webhook": "https://hooks.slack" + ".com/services/T0000/B0000/" + BODY[:24],
    "an Anthropic key": "sk-" + "ant-api03-" + BODY,
    "an OpenAI key": "sk-" + "proj-" + BODY,
    "a Google key": "AI" + "za" + BODY[:35],
    "a Stripe key": "sk_" + "live_" + BODY[:24],
    "a SendGrid key": "SG" + "." + BODY[:22] + "." + BODY,
    "an npm token": "np" + "m_" + BODY[:36],
    "a PyPI token": "py" + "pi-" + BODY + BODY,
    "a Hugging Face token": "h" + "f_" + BODY[:34],
    "an Atlassian token": "ATA" + "TT3" + BODY,
    "a Tailscale key": "ts" + "key-auth-" + BODY[:20],
    "an engram key": "eg" + "k_" + BODY,
    "a JWT": "ey" + "JhbGciOiJIUzI1NiJ9." + "eyJzdWIiOiIxIn0." + BODY,
    "a URL with a password": "postgres://app:" + "p4ssw0rd@db:5432/x",
    "an authorization header": "Authorization: Bear" + "er " + BODY,
}


@pytest.mark.parametrize("rule", FORMATS)
def test_known_formats(rule):
    text = f"first line\nused {FORMATS[rule]} here"
    assert (rule, 2) in [(f.rule, f.line) for f in find_secrets(text)]


@pytest.mark.parametrize(
    "text",
    [
        "password: letmein",
        "password: correct-horse-battery",
        '{"password": "opensesame"}',
        'password: "four words for testing"',
        "password = 'a bc de fg'",
        '{\\"password\\": \\"four words for testing\\"}',
        'passphrase: "it\'s a long, odd (one)"',
        '{\\"password\\": \\"opensesame\\"}',
        "DB_PASSWORD=letmein",
        "**Password:** Summer2026",
        "password:\u00a0letmein",
        "notes\r\npwd: letmein\r\nmore",
        'clientSecret = "ab12cd34ef"',
        "API_KEY=abcd1234efgh",
        "x-api-key: abcd1234efgh",
        "AccountKey=abC123abC123==;",
        "https://x.example/?token=abc12345xyz",
    ],
)
def test_assignments(text):
    assert find_secrets(text)


@pytest.mark.parametrize(
    "text",
    [
        "password: required for login",
        "- password: required",
        'password: "required for login"',
        'password: "Enter your password"',
        'password: "stored in 1Password"',
        'password: "<your password here>"',
        'url = "password=\'" + pw + "\' and more"',
        'password: "\nfour words for testing"',
        "the password is stored in 1Password",
        "password=os.environ['DB1_PASSWORD']",
        "password = form.password",
        "password: <secret>",
        "PASSWORD=${DB_PASSWORD1}",
        "password: ********",
        "password_file: /run/secrets/db1",
        "MCP_API_KEY=<your-mcp-key>",
        "DJANGO_SECRET_KEY=$(openssl rand -hex 32)",
        'api_key="..."',
        "token = get_token2(request)",
        "max_tokens: 10000000",
        "token_expires_at: 2026-12-24T00:00:00Z",
        "tokenizer: cl100k_base",
        "tagteam:token-mint:docs/handoffs/phase2_plan_rounds.jsonl",
        "https://user:<password>@host",
        "Authorization: Bearer <key>",
        "gh" + "p_" + "x" * 36,
        "task-sk-learn-pipeline",
    ],
)
def test_near_misses(text):
    assert find_secrets(text) == []


def test_check_covers_nested_metadata_keys_and_tags():
    secret = FORMATS["a GitHub token"]
    for fields, where in [
        ({"tags": ["ok", secret]}, "tags"),
        ({"metadata": {"a": [{"b": secret}]}}, "metadata"),
        ({"metadata": {secret: 1}}, "metadata"),
        ({"metadata": {"login": {"password": "opensesame"}}}, "metadata"),
        ({"metadata": {"password": ["opensesame"]}}, "metadata"),
        ({"metadata": {"password": "four words for testing"}}, "metadata"),
        ({"metadata": {"a": [{"db_password": "a bc de\nfg"}]}}, "metadata"),
        ({"content": f"one\ntwo\n{secret}"}, "content line 3"),
    ]:
        with pytest.raises(SecretFound) as caught:
            check(fields)
        assert str(caught.value).startswith(f"Blocked: {where} looks like a")
        assert secret not in str(caught.value) and "words" not in str(caught.value)
        assert "opensesame" not in str(caught.value)
    for value in ("required for login", "stored in 1Password", "<secret>", "", None, True):
        check({"metadata": {"password": value, "password_file": "/run/secrets/a b"}})
    check({"content": "clean", "tags": None, "metadata": {"n": 1, "ok": True, "none": None}})


def test_document_check_sees_a_secret_split_across_chunks():
    secret = FORMATS["a GitHub token"]
    text = f"start {secret} end"
    chunks = [text[:20], text[20:]]
    assert not any(find_secrets(chunk) for chunk in chunks)
    with pytest.raises(SecretFound):
        check_document(text, chunks)


def test_url_check_decodes():
    with pytest.raises(SecretFound):
        check_url("https://x.example/?next=%2Flogin%3Fpassword%3Dletmein")
    check_url("https://x.example/reset-password/guide?page=2")


def test_safe_output():
    secret = FORMATS["a GitHub token"]
    assert secret_scan.safe_label("notes.md") == "notes.md"
    assert secret_scan.safe_label(f"{secret}.md") == secret_scan.WITHHELD
    report = {"errors": [f"{secret}.md: bad", "fine"], "files": 2}
    assert secret_scan.safe_report(report) == {
        "errors": [secret_scan.MESSAGE_WITHHELD, "fine"],
        "files": 2,
    }
    # Our own refusal must survive the last line of defence
    for rule in FORMATS:
        message = str(SecretFound([("content line 3", rule), ("tags", "a password")]))
        assert secret_scan.safe_text(f"a.md: SecretFound: {message}") != (
            secret_scan.MESSAGE_WITHHELD
        )


SIZE = 10_000_000
UNITS = [
    "password",
    "password=",
    "password=${a}",
    'password="',
    "password=\"$ a password='",
    "token=abcdefghij",
    "token_",
    "eyJ",
    "eyJaaaaaaaa.",
    "sk-",
    "sk-aaaaaaaa-",
    "://a:",
    "authorization:",
    "a",
    "password: abcdefgh\n",
    "gh" + "p_",
]


def _prose():
    pick = random.Random(1).choice
    words = ["the", "token", "plan", "password", "https://a.b/c", "key: value", "sk-", "deploy"]
    line = " ".join(pick(words) for _ in range(20_000))
    return line * (SIZE // len(line))


@pytest.mark.parametrize("unit", [None, *UNITS])
def test_ten_megabytes_stay_fast(unit):
    text = _prose() if unit is None else unit * (SIZE // len(unit))
    started = time.process_time()
    find_secrets(text)
    # The target is 2 seconds on the development machine; CI runners are slower
    assert time.process_time() - started < 6
