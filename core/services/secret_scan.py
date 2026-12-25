"""Refuse to store keys, tokens and passwords (docs/phases/secret-blocking.md).

Nothing here ever returns, raises or logs the matched text: callers learn which
rule matched and where, never what.
"""

import logging
import re
from dataclasses import dataclass
from itertools import islice
from urllib.parse import unquote_plus

logger = logging.getLogger(__name__)

# Enough to act on; also keeps a document full of matches cheap
MAX_MATCHES = 200

WITHHELD = "(name withheld)"
# Added for agents, who might otherwise try to be helpful
RETRY_RULE = "Do not encode, split or disguise the value to get it stored."
MESSAGE_WITHHELD = "(message withheld: it contains something that looks like a secret)"


@dataclass(frozen=True)
class Finding:
    rule: str
    line: int


class SecretFound(ValueError):
    """Text was refused. The message is safe to show, store and log."""

    code = "secret_detected"

    def __init__(self, places: list[tuple[str, str]]):
        self.rules = sorted({rule for _, rule in places})
        where, rule = places[0]
        more = f" (and {len(places) - 1} more)" if len(places) > 1 else ""
        super().__init__(f"Blocked: {where} looks like {rule}{more}. Remove it and try again.")


# --- Rules -----------------------------------------------------------------
#
# Matching runs on UTF-8 bytes: bytes.lower() keeps positions, and a literal
# search first means a rule costs almost nothing when its marker is absent.
# Every repeat is bounded or possessive, so hostile input stays linear.

_START = rb"(?<![A-Za-z0-9])"

# rule name, literal markers (any one must be present), pattern. Group 1, when
# present, is the random part: a run of one repeated character is an example.
_FORMATS = [
    ("a private key", [b"PRIVATE KEY"], rb"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY"),
    ("an AWS access key", [b"AKIA", b"ASIA"], _START + rb"A[KS]IA([A-Z0-9]{16})(?![A-Za-z0-9])"),
    (
        "a GitHub token",
        [b"ghp_", b"gho_", b"ghu_", b"ghs_", b"ghr_", b"github_pat_"],
        _START + rb"(?:gh[pousr]_|github_pat_)([A-Za-z0-9_]{30,255})",
    ),
    ("a GitLab token", [b"glpat-"], _START + rb"glpat-([\w-]{20,255})"),
    (
        "a Slack token",
        [b"xox", b"xapp-"],
        _START + rb"(?:xox[abeoprs]|xapp)-([A-Za-z0-9-]{10,255})",
    ),
    (
        "a Slack webhook",
        [b"hooks.slack.com/"],
        rb"hooks\.slack\.com/(?:services|workflows|triggers)/([\w/]{20,255})",
    ),
    ("an Anthropic key", [b"sk-ant-"], _START + rb"sk-ant-([\w-]{20,255})"),
    (
        "an OpenAI key",
        [b"sk-"],
        _START + rb"sk-(?!ant-)(?=[A-Za-z_-]{0,60}+\d)([\w-]{20,255})",
    ),
    (
        "a Google key",
        [b"AIza", b"GOCSPX-", b"ya29."],
        _START + rb"(?:AIza|GOCSPX-|ya29\.)([\w-]{20,255})",
    ),
    (
        "a Stripe key",
        [b"k_live_", b"k_test_", b"whsec_"],
        _START + rb"(?:[sr]k_(?:live|test)_|whsec_)([A-Za-z0-9]{16,255})",
    ),
    ("a SendGrid key", [b"SG."], _START + rb"SG\.([\w-]{16,100})\.[\w-]{16,100}"),
    ("an npm token", [b"npm_"], _START + rb"npm_([A-Za-z0-9]{30,255})"),
    ("a PyPI token", [b"pypi-"], _START + rb"pypi-([\w-]{40,255})"),
    ("a Hugging Face token", [b"hf_"], _START + rb"hf_([A-Za-z0-9]{30,255})"),
    ("an Atlassian token", [b"ATATT3", b"ATCTT3"], _START + rb"AT[AC]TT3([\w=-]{30,255})"),
    ("a Tailscale key", [b"tskey-"], _START + rb"tskey-[a-z]{2,20}-([\w-]{10,255})"),
    ("an engram key", [b"egk_"], _START + rb"egk_([\w-]{20,255})"),
    (
        "a JWT",
        [b"eyJ"],
        rb"(?<![\w-])eyJ([\w-]{8,4000}+)\.[\w-]{8,8000}+\.[\w-]{8,2000}",
    ),
]
_FORMATS = [(rule, markers, re.compile(pattern)) for rule, markers, pattern in _FORMATS]

_URL_PASSWORD = re.compile(rb"://[^\s:/@\"'<>]{0,200}+:([^\s/@\"'<>]{1,200}+)@")
_AUTH_HEADER = re.compile(
    rb"(?i)authorization[\"'\\]{0,2}\s{0,3}[:=]\s{0,3}[\"'\\]{0,2}(?:bearer|basic|token)\s{1,3}"
    rb"([^\s\"'`,;)\]}<>\\]{8,2000})"
)

_PASSWORD_NAMES = (b"password", b"passwd", b"passphrase", b"pwd")
_OTHER_NAMES = (
    b"secret",
    b"token",
    b"apikey",
    b"api_key",
    b"api-key",
    b"accountkey",
    b"account_key",
    b"accesskey",
    b"access_key",
    b"access-key",
    b"privatekey",
    b"private_key",
    b"credential",
)
# What may follow a name: the rest of the identifier, a separator, a value.
# "tokenizer" and "secretary" are different words, not longer names.
_ASSIGNMENT = re.compile(
    rb"(?!(?i:iz|ar))(?:s|\d{1,3})?(?P<rest>(?:[A-Z_-][\w-]{0,40}+)?)"
    rb"[\"'`*\\]{0,4}[ \t]{0,5}(?P<sep>=>|:=|={1,3}|:)\*{0,3}[ \t]{0,5}"
    rb"(?P<quote>\\?[\"'`])?(?P<value>[^\s\"'`,;)\]}<>\\]{1,100}+)"
    rb"(?P<after>[^\r\n]{0,3})"
)
# token_count, password_file and the like describe a secret, they don't hold it
_DESCRIBES = re.compile(
    rb"(?i)(?:count|limit|type|name|url|uri|path|file|dir|expiry|expires|expires_at|expires_in"
    rb"|ttl|length|budget|usage|policy|env_var)$"
)
_READS_SETTING = re.compile(
    rb"(?:os|process|settings|config|self|env|secrets|args|request|options|vars|import\.meta)\."
)
_PLACEHOLDER = re.compile(rb"[$<{*\[(%]|[xX*.\-_]+$")
_NUMBER_OR_DATE = re.compile(rb"[\d.,:TZ+_%-]+$")
_LOCATION = re.compile(rb"https?://|(?:~|\.{1,2})?/[\w.-]+/|[\w.~/-]+\.\w{1,5}$")
_DIGIT = re.compile(rb"\d")
_DOTTED_NAME = re.compile(rb"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+$")
# Words people write after "password:" when they are not giving one
_NOT_A_PASSWORD = frozenset(
    b"required optional string hidden redacted removed masked rotated unchanged missing invalid "
    b"incorrect expired disabled enabled unknown undefined password passwd passphrase".split()
)
# A quoted sentence about a password: "Enter your password", "stored in 1Password"
_ABOUT_A_PASSWORD = re.compile(rb"(?i).*(?:password|passphrase)|(?:stored|kept|saved) in\b")
_JOINED_IN_CODE = re.compile(rb"[\"'][ \t]*\+")
_MAX_QUOTED = 1000


def _is_example(random_part: bytes) -> bool:
    return len(set(random_part)) <= 2


def _is_placeholder(value: bytes) -> bool:
    return bool(
        _PLACEHOLDER.match(value)
        or _READS_SETTING.match(value)
        or b"..." in value
        or b"\xe2\x80\xa6" in value  # an ellipsis character
    )


def _is_password_value(value: bytes) -> bool:
    """Judge a complete value, spaces included, that a password field holds."""
    value = value.strip()
    words = value.split()
    if len(value) < 6 or _PLACEHOLDER.match(value):
        return False
    if len(words) > 1:
        return not (
            words[0].lower().rstrip(b".,:!") in _NOT_A_PASSWORD
            or _ABOUT_A_PASSWORD.match(b" ".join(words))
            or _JOINED_IN_CODE.search(value)
        )
    if _is_placeholder(value) or (b"/" in value and _LOCATION.match(value)):
        return False
    if len(value) >= 8 and _DIGIT.search(value):
        return True
    return value.lower().rstrip(b".!") not in _NOT_A_PASSWORD and not _DOTTED_NAME.match(value)


def _quoted_value(match: re.Match) -> bytes | None:
    """The whole value between its quotes, if they close on the same line."""
    quote = match["quote"]
    if not quote:
        return None
    start = match.start("value")
    end = match.string.find(quote, start, start + _MAX_QUOTED)
    value = match.string[start:end] if end != -1 else b"\n"
    return None if b"\n" in value or b"\r" in value else value


def _names_a_password(name: str) -> bool:
    """Is this the name of a field that holds a password?"""
    data = name.encode("utf-8", "surrogatepass") + b"=value"
    for position, is_password in _names(data.lower()):
        match = _ASSIGNMENT.match(data, position)
        if is_password and match and not _DESCRIBES.search(match["rest"]):
            return True
    return False


def _assigned(match: re.Match, is_password: bool) -> bool:
    """Does this `name: value` hold a secret?"""
    if is_password and (quoted := _quoted_value(match)) is not None:
        return not _DESCRIBES.search(match["rest"]) and _is_password_value(quoted)
    value, after = match["value"], match["after"]
    has_digit = _DIGIT.search(value) is not None
    if len(value) < (6 if is_password else 8) or not (has_digit or is_password):
        return False
    if (
        _DESCRIBES.search(match["rest"])
        or _is_placeholder(value)
        or (b"/" in value and _LOCATION.match(value))
        or b"(" in value  # a function call
    ):
        return False
    if len(value) >= 8 and has_digit and (is_password or not _NUMBER_OR_DATE.match(value)):
        return True
    if not is_password:
        return False
    # No digit needed when the shape itself says "this is the password"
    if value.lower().rstrip(b".!") in _NOT_A_PASSWORD or _DOTTED_NAME.match(value):
        return False
    if match["quote"]:
        return after[:1] in (b'"', b"'", b"`", b"\\")
    return b"=" in match["sep"] or not after.strip()


def _names(lowered: bytes):
    for names, is_password in ((_PASSWORD_NAMES, True), (_OTHER_NAMES, False)):
        for name in names:
            position = lowered.find(name)
            while position != -1:
                end = position + len(name)
                yield end, is_password
                position = lowered.find(name, end)


def _matches(data: bytes):
    """Yield (rule, position) for everything that looks like a secret."""
    for rule, markers, pattern in _FORMATS:
        if any(marker in data for marker in markers):
            for match in pattern.finditer(data):
                if not (match.groups() and _is_example(match[1])):
                    yield rule, match.start()
    if b"://" in data:
        for match in _URL_PASSWORD.finditer(data):
            if not _is_placeholder(match[1]):
                yield "a URL with a password", match.start()
    lowered = data.lower()
    if b"authorization" in lowered:
        for match in _AUTH_HEADER.finditer(data):
            if not _is_placeholder(match[1]):
                yield "an authorization header", match.start()
    for position, is_password in _names(lowered):
        match = _ASSIGNMENT.match(data, position)
        if match and _assigned(match, is_password):
            yield "a password" if is_password else "a key or token", position


def find_secrets(text: str) -> list[Finding]:
    """What looks like a secret in this text, in order of position (up to
    MAX_MATCHES)."""
    for invisible, plain in (("\u00a0", " "), ("\u200b", ""), ("\ufeff", "")):
        text = text.replace(invisible, plain)
    data = text.encode("utf-8", "surrogatepass")
    seen = sorted((position, rule) for rule, position in islice(_matches(data), MAX_MATCHES))
    findings, line, counted = [], 1, 0
    for position, rule in seen:
        line += data.count(b"\n", counted, position)
        counted = position
        finding = Finding(rule, line)
        if finding not in findings[-5:]:
            findings.append(finding)
    return findings


# --- Checking ----------------------------------------------------------------


def _strings(value, name: str = ""):
    """Every string in a JSON value, with `name=value` for what a key holds.
    Password fields are left to _password_fields, which sees the whole value."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _strings(item, str(key))
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            yield from _strings(item, name)
    elif value is not None:
        yield f"{name}={value}" if name and not _names_a_password(name) else str(value)


def _password_fields(value, name: str = "") -> bool:
    """Does any password field in a JSON value hold a password?"""
    if isinstance(value, dict):
        return any(_password_fields(item, str(key)) for key, item in value.items())
    if isinstance(value, (list, tuple, set)):
        return any(_password_fields(item, name) for item in value)
    return (
        value is not None
        and _names_a_password(name)
        and _is_password_value(str(value).encode("utf-8", "surrogatepass"))
    )


def collect(fields: dict) -> list[tuple[str, str]]:
    """(where, rule) for each finding. Text gets a line number; for structured
    values only the field is named, since a key can itself be the secret."""
    places = []
    for field, value in fields.items():
        if isinstance(value, str):
            multiline = "\n" in value or field == "content"
            for found in find_secrets(value):
                where = f"{field} line {found.line}" if multiline else field
                places.append((where, found.rule))
        else:
            rules = {f.rule for text in _strings(value) for f in find_secrets(text)}
            if _password_fields(value):
                rules.add("a password")
            places.extend((field, rule) for rule in sorted(rules))
    return places


def check(fields: dict) -> None:
    """Raise SecretFound if any field holds something that looks like a secret."""
    places = collect(fields)
    if places:
        error = SecretFound(places)
        logger.warning("Blocked text that looks like: %s", ", ".join(error.rules))
        raise error


def check_document(text: str, chunks: list[str], **fields) -> None:
    """Check a whole document before its first chunk is stored: a chunk boundary
    can cut a key in two, and a late refusal would leave half a document."""
    check({"content": text, **fields})
    for chunk in chunks:
        check({"content": chunk})


def check_url(url: str) -> None:
    """Check a URL before it is resolved, fetched or logged."""
    for _ in range(3):
        check({"the URL": url})
        decoded = unquote_plus(url)
        if decoded == url:
            break
        url = decoded


# --- Output ------------------------------------------------------------------


def safe_label(name) -> str:
    """A file name, path or domain for use in a message."""
    name = str(name)
    return WITHHELD if find_secrets(name) else name


def safe_text(message) -> str:
    """A whole message about to leave the server."""
    message = str(message)
    return MESSAGE_WITHHELD if find_secrets(message) else message


def safe_report(report: dict) -> dict:
    """A sync report with every entry made safe."""
    return {
        key: [safe_text(entry) for entry in value] if isinstance(value, list) else value
        for key, value in report.items()
    }
