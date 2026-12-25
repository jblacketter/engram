"""The detector: what it must catch, what it must leave alone, and its speed.

Fake secrets are put together at run time so that secret scanners, GitHub's push
protection included, do not see a token in this file.
"""

import random
import re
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
    "a Fly.io token": "FlyV1 " + "fm" + "2_" + BODY,
    "a value in a secrets command": "fly secrets set NAME=value",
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


# --- Fly.io secrets ----------------------------------------------------------

FLY_TOKEN = "fm" + "2_" + BODY + "+/" + BODY + "=="
COMMAND = "a value in a secrets command"
SET = "fly secrets set "
IMPORT = "fly secrets import"
TABLE = "| Task | Command |\n|---|---|\n"


def rules(text):
    return {found.rule for found in find_secrets(text)}


@pytest.mark.parametrize(
    "text",
    [
        *(prefix + "_" + BODY for prefix in ("fm" + "1r", "fm" + "1a", "fm" + "2", "fo" + "1")),
        f"FlyV1 {FLY_TOKEN}",
        f'FLY_API_TOKEN="FlyV1 {FLY_TOKEN}"',
        f"{FLY_TOKEN},{FLY_TOKEN}",
        f"Authorization: FlyV1 {FLY_TOKEN}",
        "FlyV1 " + "new9_" + BODY,
    ],
)
def test_fly_tokens(text):
    assert "a Fly.io token" in rules(text)


@pytest.mark.parametrize(
    "arguments",
    [
        # Any value, whatever its name, length or looks
        *(f"NAME={value}" for value in ("ab", "1234", "8080", "production", "true", "secret")),
        "SENDGRID=abc A=$A",
        "A=$A SENDGRID=abc",
        "A=$A B=<b> C=abc",
        "A=$A \\\n  B=abc",
        "A=$A \\\r\n  B=abc",
        "-a app A=abc",
        "A=abc -a app",
        "--stage A=$A --app=app B=abc",
        '-a "my app; x" A=abc',
        "-a $(cat app; echo x) A=abc",
        "-a app 2>&1 A=abc",
        "-a app >out.txt A=abc",
        "-a a\\;b A=abc",
        "--app=a\\;b A=abc",
        "A+=abc",
        'A="two words"',
        "A='two words'",
        '"A=two words"',
        'A="never closed',
        # A reference is allowed only as the whole value
        "A=$A-suffix",
        "A=prefix$A",
        "A=${A:-abc}",
        'A=$A"abc"',
        "A=$A\\\nabc",
        "A=<a>b",
        "A=$abc!",
        "A=<abc",
        "A=***a",
        "A=(abc)",
        "A={{a}}b",
        "A=`echo abc`",
        # Command substitution
        "A=$(echo abc)",
        "A=$(print -r -- abc)",
        "A=$(some-tool abc)",
        "A=$(cat <<X\nabc\nX\n)",
        "A=$(cat f | base64)",
        "A=$(cat f; echo abc)",
        "A=$(cat $(echo abc))",
        "A=$(cat f)abc",
        "A=$(openssl rand -hex 32 abc)",
        # Standard input given on the command itself
        "A=- <<<abc",
        "A=- <<< 'two words'",
        "A=- <<X\nabc\nX\n",
        "A=- < <(echo abc)",
    ],
)
def test_literal_in_secrets_set(arguments):
    assert COMMAND in rules("Then run:\n" + SET + arguments)


FEEDS_WITH_LITERALS = [
    "echo abc |",
    "echo 'A=abc' |",
    "echo -n abc |",
    'echo "$A" abc |',
    "printf abc |",
    "printf '%s' abc |",
    "printf 'A=%s\\n' abc |",
    "echo abc \\\n  |",
    "echo abc |\n ",
    "echo abc |\\\n ",
    "print -r -- abc |",
    "some-tool abc |",
    "cat .env | base64 |",
    "echo abc | cat - |",
    "echo abc cat .env |",
    "echo abc\\; cat .env |",
    "(echo abc; cat .env) |",
    "cat <<X |",
    "echo abc |\n\n",
    "echo abc | # note\n# note\n",
    "echo abc | (cd x;",
    "echo abc | { cd x;",
    "<<<abc",
]


@pytest.mark.parametrize("command", [f"{SET}A=-", IMPORT, "flyctl -a app secrets --stage import"])
@pytest.mark.parametrize("feed", FEEDS_WITH_LITERALS)
def test_literal_piped_into_a_secrets_command(feed, command):
    assert COMMAND in rules(f"Then run:\n{feed} {command}\ndone")
    assert COMMAND in rules(f"```sh\n{feed} {command}\n```")


@pytest.mark.parametrize(
    "text",
    [
        f"{IMPORT} <<X\nA=abc\nX\n",
        f"{IMPORT} <<'X'\nA=$A\nB=abc\nX\n",
        f"{IMPORT} <<X\nA=" + '"""first\nsecond"""\nX\n',
        f"{IMPORT} <<X\nA=$A\nabc\nX\n",
        f"{IMPORT} <<-X -a app\n\tA=abc\n\tX\n",
        f"{IMPORT} <<X && echo done\nA=abc\nX\n",
        f"{IMPORT} <<X\nA=$A\n",  # never closed
        f"{IMPORT} <<X\nA=$A\nX \nB=abc\nX\n",  # a space keeps it open
        f"{IMPORT} <<X\n" + "A=$A\n" * 14_000 + "A=abc\nX\n",  # past the bound
        f"{IMPORT} <<X\n" + "A=$A\n" * 14_000 + "X\n",  # too long to vouch for
        SET + "A=$A " * 14_000 + "A=abc",
        "echo $A \\\n" + "$A \\\n" * 17_000 + f"| {IMPORT}",
        f"{IMPORT} <<<A=abc",
        # The second command on a line, and another tool with the same command
        f"{SET}A=$A && {SET}B=abc",
        f"{SET}A=$A; echo abc | {IMPORT}",
        "fly secrets -a app set A=abc",
        'fly secrets -a "$APP" set A=abc',
        "fly secrets -a 'my app' set A=abc",
        'fly secrets --app="myapp" set A=abc',
        "fly secrets --app=$(cat app) set A=abc",
        "fly secrets --stage --detach -a x --config y --debug --verbose set A=abc",
        "fly secrets -a secrets set A=abc",
        'fly secrets "set" A=abc',
        f'echo abc | {IMPORT[:-7]} -a "$APP" import',
        f'echo abc | {IMPORT[:-7]} --app="myapp" import',
        # The rest of the line that opens a here-document runs as well
        *(
            f"{IMPORT} <<X {rest}\nA=$A\nX\n"
            for rest in (
                f"&& {SET}B=abc",
                f"; {SET}B=abc",
                f"&& echo abc | {IMPORT}",
                f"&& {IMPORT} <<Y",
            )
        ),
        f"{IMPORT} <<X; echo abc |\nA=$A\nX\n{IMPORT}",
        f"{IMPORT} <<X && \\\n{SET}B=abc\nA=$A\nX\n",
        "doppler secrets set A=abc",
    ],
)
def test_literal_in_other_secrets_commands(text):
    assert COMMAND in rules(text)


@pytest.mark.parametrize(
    "text",
    [
        "SENDGRID and STRIPE_API_KEY are set on stage with fly secrets set.",
        "Use `fly secrets set` or `fly secrets import`, then A=1 applies.",
        'He said "run fly secrets set" and x=1.',
        "fly secrets list\nNAME | DIGEST | DATE\nDATABASE_URL | cdbe3268a82bfe993921b9ca | 17s ago",
        "fly secrets unset SENDGRID",
        "fly secrets deploy -a app",
        "from secrets import token_hex, choice\nx = 1",
        *(
            f"{SET}{arguments}"
            for arguments in (
                "A=-",
                "A=",
                "A=$A",
                'A="$A" B=${B} -a app',
                '"A=$A"',
                "A=$env:A",
                "A=<value> B='<two words>'",
                "A={{ value }}",
                "A=... B=*** C=xxxx D=…",
                "A=$(cat path/to/file)",
                "A=$(< ~/file.txt)",
                'A="$(openssl rand -hex 32)" B=$(openssl rand -base64 32)',
                "<NAME>=<value> -a <app>",
                "A=$A \\\n  --stage \\\n  B=$B",
                "A=$A > out.txt 2>&1",
                "A=- < file.txt",
                'A=- <<<"$A"',
                # Pairs after the command has ended belong to something else
                "A=$A\nB=abc",
                "A=$A; B=abc",
                "A=$A && B=abc make",
                "A=$A | tee a=abc",
                "A=$A # B=abc",
            )
        ),
        f"cat .env | {IMPORT}",
        f"$ cat .env | {IMPORT}",
        f"1. `cat .env | {IMPORT}` then x=1",
        f"make; cat path/.env \\\n  | {IMPORT} -a app",
        f"{IMPORT} < .env",
        f'echo "$A" | {SET}A=-',
        f"printf '%s' \"$A\" | {SET}A=-",
        f"printf 'A=%s\\n' \"$A\" | {IMPORT}",
        f'echo "A=$A" | {IMPORT}',
        f"true || {IMPORT}",
        'fly secrets -a "$APP" set A=$A',
        'fly secrets --app="myapp" set A=<value>',
        f'cat .env | {IMPORT[:-7]} -a "$APP" import',
        f"{IMPORT} <<X && echo done\nA=$A\nX\n",
        f"{IMPORT} <<X; echo done # note\nA=$A\nX\nB=abc",
        f"grep a b | sort; {IMPORT}",
        f"{IMPORT} <<X\n# note\n\nA=$A\nexport B=<b> # note\nX\nC=abc",
        f"  {IMPORT} <<'X'\n  A=$A\n  X\n",
        f"{IMPORT} <<-X\n\tA=$A\n\tX\n",
    ],
)
def test_secrets_commands_without_a_literal(text):
    assert COMMAND not in rules(text)


def test_table_and_pipeline_are_told_apart():
    """`|` separates cells in a real table only. The same row elsewhere is a
    pipeline, and an unknown command feeding it is refused."""
    row = f"| Load them | {IMPORT} |\n"
    assert not rules(TABLE + "| a | b |\n" + row)
    assert not rules(TABLE + f"| Load them | `cat .env \\| {IMPORT}` |\n")
    assert COMMAND in rules(row)
    assert COMMAND in rules("```sh\nsome-tool abc | " + IMPORT + "\n```")
    assert COMMAND in rules(TABLE + "\n```sh\nsome-tool abc | " + IMPORT + "\n```")
    assert COMMAND in rules("a | b\n" + row)
    # A literal in a real table is still refused
    for cell in (f"echo abc | {IMPORT}", f"`some-tool abc \\| {IMPORT}`", f"`{SET}A=abc`"):
        assert COMMAND in rules(f"{TABLE}| Load them | {cell} |\n")


@pytest.mark.parametrize(
    "text",
    [
        f"ENCRYPTION_KEY={BODY}",
        f'SIGNING_KEY: "{BODY}"',
        f"encryption_key: {BODY}",
        f"PUBLISH_KEY={BODY}",
        f"PUBLISHER_KEY={BODY}",
        f"PUBLISH_SIGNING_KEY={BODY}",
        f"REPUBLIC_KEY={BODY}",
        f"signing_key = '{BODY}'",
        f'{{"FERNET_KEY": "{BODY}="}}',
        f"APP_KEY={BODY}/+==",
    ],
)
def test_key_names(text):
    assert "a key or token" in rules(text)
    with pytest.raises(SecretFound):
        check({"metadata": {text.split("=")[0].split(":")[0].strip(' {"'): BODY}})


@pytest.mark.parametrize(
    "text",
    [
        f"VAPID_PUBLIC_KEY={BODY}",
        f"STRIPE_PUBLISHABLE_KEY={BODY}",
        f"PUBLIC_SIGNING_KEY={BODY}",
        f"public_encryption_key: {BODY}",
        f"cache_key = {BODY}",
        f"primary_key: {BODY}",
        "ENCRYPTION_KEY=<a value with 32 bytes>",
        "ENCRYPTION_KEY=${ENCRYPTION_KEY_2024_VALUE}",
        "SIGNING_KEY=os.environ.SIGNING_KEY_2024",
        "SIGNING_KEY=load_signing_key_v2(settings)",
        "SIGNING_KEY=/run/secrets/signing_key_2024.pem",
        "SORT_KEY=alphabetical-by-last-name",
        "SHORT_KEY=abc123",
    ],
)
def test_key_near_misses(text):
    assert not rules(text)
    name, value = re.split(r"\s*[=:]\s*", text, maxsplit=1)
    check({"metadata": {name: value}})


def test_finding_names_the_line_of_the_command():
    text = f"one\n{SET}A=$A\nthree\n{SET}\\\n  A=abc\n"
    assert [(f.rule, f.line) for f in find_secrets(text)] == [(COMMAND, 4)]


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
    "fm" + "2_",
    "fm" + "2_" + "a" * 18 + " ",
    "FlyV1 ",
    "A_KEY=",
    "A_KEY=" + "a" * 20 + " ",
    "secrets set ",
    "secrets set\n",
    "secrets set A=$A\n",
    "secrets set A=$A ",
    "secrets set A=- <<X\n",
    "secrets import <<X\n",
    "secrets import <<X\nA=$A\nX\n",
    "secrets import <<<",
    "\n",
    "\n" * 500 + "secrets import",
    "#\n" * 500 + "secrets import",
    "echo a | ",
    "echo a |\n",
    "echo $A | secrets import\n",
    "| secrets import |\n",
    "|---|\n| secrets import |\n",
    "secrets -a ",
    "secrets " + "-a a " * 12,
    'secrets -a "',
    "secrets import <<X; ",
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
