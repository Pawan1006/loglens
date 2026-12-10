"""Remove secrets and personal data from log text, before anything is stored.

Pure functions: text in, text out. Redaction is best effort (regular expressions cannot
recognize everything), so treat it as one layer of protection, not a guarantee.

The order of the steps matters: secrets that are easy to recognize by their name or shape
come first, then the more general patterns (emails, IP addresses, card numbers).
"""

import ipaddress
import re

# What a removed value is replaced with. Square brackets make the placeholders easy to spot.
REDACTED_EMAIL = "[EMAIL]"
REDACTED_IP = "[IP]"
REDACTED_SECRET = "[SECRET]"
REDACTED_TOKEN = "[TOKEN]"
REDACTED_CARD = "[CARD]"
REDACTED_CREDENTIALS = "[CREDENTIALS]"
REDACTED_PRIVATE_KEY = "[PRIVATE_KEY]"

# Words that say "the value next to me is a secret".
SECRET_WORDS = (
    r"(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key"
    r"|credentials?|authorization)"
)

# A field NAME that ends with a secret word ("db_password", "x_api_key", "auth_token").
# "token_count" does not end with one, so it is kept.
SECRET_KEY = re.compile(SECRET_WORDS + "$", re.IGNORECASE)

# -----BEGIN RSA PRIVATE KEY----- ... -----END RSA PRIVATE KEY-----
# If the end line is missing (a cut-off message), everything to the end of the text goes.
PRIVATE_KEY_BLOCK = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)",
    re.DOTALL,
)

# postgres://admin:s3cret@db:5432/app  ->  the "admin:s3cret@" part
URL_CREDENTIALS = re.compile(r"(?<=://)[^\s/:@]+:[^\s/@]+@")

# password=abc   "db_password": "abc"   Authorization: Bearer abc   ?token=abc&page=2
# Groups: key (the name), sep (the quote, colon or equals sign), then the value.
SECRET_ASSIGNMENT = re.compile(
    rf"(?<![\w.\-])(?P<key>[\w.\-]*{SECRET_WORDS})"
    r"(?P<sep>\\?[\"']?\s*[:=]\s*)"
    r"(?:Bearer\s+|Basic\s+)?"
    r"(?:\"[^\"]*\"|'[^']*'|[^\s,;&]+)",
    re.IGNORECASE,
)

# "Bearer abc123..." on its own. The token must contain a digit, so "bearer authentication"
# in normal prose is not touched.
BEARER_TOKEN = re.compile(r"\b(Bearer)\s+(?=[\w.~+/=\-]*\d)[\w.~+/=\-]{8,}", re.IGNORECASE)

# A JSON Web Token: three dot-separated parts, the first starting with "eyJ".
JWT = re.compile(r"\beyJ[\w\-]{5,}\.[\w\-]{5,}\.[\w\-]*")

# Keys with a well-known shape: AWS, GitHub, Slack, and "sk-..." style API keys.
KNOWN_TOKEN = re.compile(
    r"\b(?:AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{20,}|xox[abprs]-[A-Za-z0-9\-]{10,}"
    r"|sk[\-_][A-Za-z0-9_\-]{20,})"
)

# The lookbehind makes the pattern start at the beginning of a word (this keeps it fast).
EMAIL_ADDRESS = re.compile(
    r"(?<![\w.%+\-])[\w.%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}"
)

# Candidates only: they are checked in code before anything is replaced.
IPV4_ADDRESS = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?!\w|\.\d)")
IPV6_CANDIDATE = re.compile(r"(?<![\w:])(?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f]{0,4}(?![\w:])")
CARD_CANDIDATE = re.compile(r"(?<![\w\-])(?:\d[ \-]?){12,18}\d(?![\w\-])")


def is_secret_key(key: str) -> bool:
    """True if a field name says the value is a secret ("db_password", "auth_token")."""
    return SECRET_KEY.search(key) is not None


def passes_luhn(digits: str) -> bool:
    """The Luhn checksum that real card numbers satisfy (it catches random digit strings)."""
    total = 0
    for position, character in enumerate(reversed(digits)):
        number = int(character)
        if position % 2 == 1:  # every second digit, counted from the right, is doubled
            number *= 2
            if number > 9:
                number -= 9
        total += number
    return total % 10 == 0


def replace_ipv4(match: re.Match[str]) -> str:
    """Replace an IPv4 candidate only if every part is 0-255 (999.300.1.1 is not an IP)."""
    text = match.group(0)
    if all(int(part) <= 255 for part in text.split(".")):
        return REDACTED_IP
    return text


def replace_ipv6(match: re.Match[str]) -> str:
    """Replace an IPv6 candidate only if Python accepts it ("12:00:00" is a time, not an IP)."""
    text = match.group(0)
    if not re.search(r"[0-9A-Fa-f]", text):  # "::" alone is not an address worth hiding
        return text
    try:
        ipaddress.IPv6Address(text)
    except ValueError:
        return text
    return REDACTED_IP


def replace_card(match: re.Match[str]) -> str:
    """Replace a card candidate only if it looks like a real card number."""
    text = match.group(0)
    digits = re.sub(r"\D", "", text)
    # Cards start with 2-6 and have 13-19 digits. This keeps epoch times (they start with 1).
    if 13 <= len(digits) <= 19 and digits[0] in "23456" and passes_luhn(digits):
        return REDACTED_CARD
    return text


def redact_text(text: str) -> str:
    """Return the text with secrets and personal data replaced by placeholders."""
    if not text:
        return text

    if "PRIVATE KEY" in text:
        text = PRIVATE_KEY_BLOCK.sub(REDACTED_PRIVATE_KEY, text)

    if "@" in text:
        text = URL_CREDENTIALS.sub(f"{REDACTED_CREDENTIALS}@", text)

    if ":" in text or "=" in text:
        text = SECRET_ASSIGNMENT.sub(lambda m: f"{m['key']}{m['sep']}{REDACTED_SECRET}", text)

    text = JWT.sub(REDACTED_TOKEN, text)
    text = BEARER_TOKEN.sub(lambda m: f"{m[1]} {REDACTED_TOKEN}", text)
    text = KNOWN_TOKEN.sub(REDACTED_TOKEN, text)

    if "@" in text:
        text = EMAIL_ADDRESS.sub(REDACTED_EMAIL, text)

    if ":" in text:  # IPv6 first, so its pieces are not mistaken for something else
        text = IPV6_CANDIDATE.sub(replace_ipv6, text)
    if "." in text:
        text = IPV4_ADDRESS.sub(replace_ipv4, text)

    return CARD_CANDIDATE.sub(replace_card, text)
