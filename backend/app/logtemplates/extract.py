"""Turn a log message into a template: the same sentence with its variable parts masked.

"Connection timeout after 5000 ms (table=orders)" becomes
"Connection timeout after <NUM> ms (table=<VAL>)".

Pure functions. Every pattern starts at a word boundary or after a lookbehind, so a very long
message cannot make the matching slow.
"""

import hashlib
import re

# (pattern, replacement), applied in this order: the specific kinds come before the general ones.
RULES: list[tuple[re.Pattern[str], str]] = [
    # 123e4567-e89b-12d3-a456-426614174000
    (re.compile(r"\b[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}\b"), "<UUID>"),
    # 10.0.0.12
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b"), "<IP>"),
    # 0x7ffd1234abcd
    (re.compile(r"\b0[xX][0-9a-fA-F]+\b"), "<HEX>"),
    # deadbeefcafebabe (needs a letter a to f, so a long plain number stays a number)
    (re.compile(r"\b(?=\d*[a-fA-F])[0-9a-fA-F]{12,}\b"), "<HEX>"),
    # a1b2c3d4e5: letters and digits mixed, 8 characters or more
    (re.compile(r"\b(?=[A-Za-z]*\d)(?=\d*[A-Za-z])[A-Za-z\d]{8,}\b"), "<ID>"),
    # table=orders  (the value is masked, the name is kept).
    # A value that is already masked (<...>) or a redaction placeholder ([SECRET]) is skipped.
    (re.compile(r"(?<![\w.-])([\w.-]+)=(?![<\[])[^\s,;)\]}]+"), r"\1=<VAL>"),
    # 5000, 2.4.1, 85%, 850ms  (not the digits inside a word, like sha256)
    (re.compile(r"(?<![\w<])\d+(?:[.,]\d+)*(?!\d)"), "<NUM>"),
]


def extract_template(message: str) -> str:
    """Mask the variable parts of a message and tidy the spaces."""
    text = message
    for pattern, replacement in RULES:
        text = pattern.sub(replacement, text)
    return " ".join(text.split())


def template_hash(template: str) -> str:
    """A short fingerprint of a template (64 characters), used to find it quickly."""
    return hashlib.sha256(template.encode("utf-8")).hexdigest()
