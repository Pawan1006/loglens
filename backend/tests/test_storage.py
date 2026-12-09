"""Tests for saving uploaded files."""

import hashlib
from io import BytesIO
from pathlib import Path

import pytest

from app.services.storage import (
    EmptyFileError,
    FileTooLargeError,
    clean_filename,
    save_upload,
)


def test_clean_filename_keeps_normal_names() -> None:
    assert clean_filename("app.log") == "app.log"
    assert clean_filename("my file-1.txt") == "my file-1.txt"


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("../../etc/passwd", "passwd"),
        ("C:\\Users\\me\\app.log", "app.log"),
        ("/var/log/syslog", "syslog"),
    ],
)
def test_clean_filename_removes_folders(given: str, expected: str) -> None:
    assert clean_filename(given) == expected


def test_clean_filename_replaces_odd_characters() -> None:
    assert clean_filename("a<b>:c?.log") == "a_b__c_.log"


@pytest.mark.parametrize("given", [None, "", "..", "   "])
def test_clean_filename_uses_default_when_nothing_is_left(given: str | None) -> None:
    assert clean_filename(given) == "upload.log"


def test_save_writes_the_file_and_measures_it(tmp_path: Path) -> None:
    data = b"hello\nworld\n"

    # chunk_size=4 makes the loop run several times, so we test the chunking too.
    stored = save_upload(BytesIO(data), "app.log", tmp_path, max_bytes=1000, chunk_size=4)

    assert stored.filename == "app.log"
    assert stored.size_bytes == len(data)
    assert stored.sha256 == hashlib.sha256(data).hexdigest()
    assert stored.relative_path.startswith("uploads/")
    assert (tmp_path / stored.relative_path).read_bytes() == data


def test_stored_name_does_not_use_the_clients_filename(tmp_path: Path) -> None:
    stored = save_upload(BytesIO(b"x"), "../../evil.log", tmp_path, max_bytes=1000)

    assert "evil" not in stored.relative_path
    saved_in = (tmp_path / stored.relative_path).resolve().parent
    assert saved_in == (tmp_path / "uploads").resolve()  # it stayed inside our folder


def test_same_filename_twice_does_not_clash(tmp_path: Path) -> None:
    first = save_upload(BytesIO(b"one"), "app.log", tmp_path, max_bytes=1000)
    second = save_upload(BytesIO(b"two"), "app.log", tmp_path, max_bytes=1000)

    assert first.relative_path != second.relative_path
    assert (tmp_path / first.relative_path).read_bytes() == b"one"
    assert (tmp_path / second.relative_path).read_bytes() == b"two"


def test_file_exactly_at_the_limit_is_accepted(tmp_path: Path) -> None:
    stored = save_upload(BytesIO(b"0123456789"), "a.log", tmp_path, max_bytes=10, chunk_size=3)

    assert stored.size_bytes == 10


def test_too_large_file_is_rejected_and_removed(tmp_path: Path) -> None:
    with pytest.raises(FileTooLargeError) as problem:
        save_upload(BytesIO(b"0123456789A"), "a.log", tmp_path, max_bytes=10, chunk_size=3)

    assert problem.value.max_bytes == 10
    assert list((tmp_path / "uploads").iterdir()) == []  # nothing left behind


def test_empty_file_is_rejected_and_removed(tmp_path: Path) -> None:
    with pytest.raises(EmptyFileError):
        save_upload(BytesIO(b""), "a.log", tmp_path, max_bytes=10)

    assert list((tmp_path / "uploads").iterdir()) == []
