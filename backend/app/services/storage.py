"""Saving uploaded files to disk safely.

This module knows nothing about web requests. It receives a file-like object,
so it can be tested on its own and reused by the background worker later.
"""

import hashlib
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

# We read the upload this many bytes at a time, never the whole file at once.
CHUNK_SIZE = 1024 * 1024  # 1 MB

# The folder (inside the data folder) where uploaded files are kept.
UPLOAD_FOLDER = "uploads"

# Used when the client sends no usable filename.
DEFAULT_FILENAME = "upload.log"


class StorageError(Exception):
    """Base class for problems while saving an upload."""


class FileTooLargeError(StorageError):
    """The file is bigger than the allowed maximum."""

    def __init__(self, max_bytes: int) -> None:
        super().__init__(f"The file is larger than the limit of {max_bytes} bytes.")
        self.max_bytes = max_bytes


class EmptyFileError(StorageError):
    """The file has no content."""

    def __init__(self) -> None:
        super().__init__("The file is empty.")


@dataclass(frozen=True)
class StoredFile:
    """What we know about a file after saving it."""

    filename: str  # the cleaned name the user gave (a label only, never used as a path)
    relative_path: str  # where it lives, relative to the data folder, e.g. "uploads/ab12.upload"
    size_bytes: int
    sha256: str


def clean_filename(filename: str | None) -> str:
    """Turn whatever the client sent into a harmless label.

    - Folders are removed:   "../../etc/passwd" -> "passwd"
    - Odd characters become "_":   "a<b>.log" -> "a_b_.log"
    - Nothing usable left -> "upload.log"
    """
    if not filename:
        return DEFAULT_FILENAME

    # Windows paths use "\", others use "/". Treat both the same and keep the last part.
    name = filename.replace("\\", "/").split("/")[-1]

    # Keep letters, digits, dot, underscore, dash and space. Replace everything else.
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", name)

    # Remove spaces and dots from both ends (this also turns ".." into nothing).
    name = name.strip(" .")
    if not name:
        return DEFAULT_FILENAME

    # The database column holds 255 characters. Keep the END so the extension survives.
    return name[-255:]


def save_upload(
    stream: BinaryIO,
    filename: str | None,
    data_dir: Path,
    max_bytes: int,
    chunk_size: int = CHUNK_SIZE,
) -> StoredFile:
    """Save the stream to <data_dir>/uploads/ under a random name.

    Raises FileTooLargeError or EmptyFileError. In both cases nothing is left on disk.
    """
    upload_dir = data_dir / UPLOAD_FOLDER
    upload_dir.mkdir(parents=True, exist_ok=True)

    # A random name: no clashes between uploads, and the client's name is never a path.
    stored_name = f"{uuid.uuid4().hex}.upload"
    path = upload_dir / stored_name

    hasher = hashlib.sha256()
    size = 0

    try:
        with path.open("wb") as output:
            while True:
                chunk = stream.read(chunk_size)
                if not chunk:  # an empty result means the end of the file
                    break

                size += len(chunk)
                if size > max_bytes:
                    raise FileTooLargeError(max_bytes)

                hasher.update(chunk)
                output.write(chunk)

        if size == 0:
            raise EmptyFileError
    except Exception:
        # Do not leave a half-written or empty file behind. Then pass the error on.
        path.unlink(missing_ok=True)
        raise

    return StoredFile(
        filename=clean_filename(filename),
        relative_path=f"{UPLOAD_FOLDER}/{stored_name}",
        size_bytes=size,
        sha256=hasher.hexdigest(),
    )


def resolve_stored_path(data_dir: Path, relative_path: str) -> Path:
    """Turn a stored relative path ("uploads/ab12.upload") into the real file path.

    Raises StorageError if the result would be outside the data folder (for example
    "../secret.txt" or an absolute path), so a bad database row can never make us read
    some other file on the disk.
    """
    root = data_dir.resolve()
    path = (root / relative_path).resolve()
    if not path.is_relative_to(root):
        raise StorageError("The stored path points outside the data folder.")
    return path
