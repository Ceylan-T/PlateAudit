"""Bounded, descriptor-relative read-only access to an archival root.

Symlinks, hardlinks, special files, aliasing and unsupported platforms fail
closed. File bytes are checked for ordinary changes during reads; this is not
a filesystem snapshot or an authenticity guarantee.
"""
import os
from pathlib import Path
import stat

from .audit import InputError

MAX_BYTES = 64 * 1024 * 1024
MAX_PATHS = 4096


def validate_relative(path):
    """Accept only literal portable slash-separated relative paths."""
    if (not isinstance(path, str) or len(path) > 4096 or
            any(c in path for c in "\\:\x00") or
            any(ord(c) < 32 or ord(c) == 127 or 0xd800 <= ord(c) <= 0xdfff for c in path) or
            any(part in ("", ".", "..") for part in path.split("/"))):
        raise InputError("unsafe archive relative path")
    return path


def _supported():
    return (os.name == "posix" and all(hasattr(os, flag) for flag in
            ("O_DIRECTORY", "O_NOFOLLOW", "O_NONBLOCK")) and os.open in os.supports_dir_fd)


def _open_root(root):
    # Never resolve links. Directory components including root's ancestors are
    # opened one-by-one without following symlinks, pins survive renames.
    absolute = Path(root).absolute()
    if ".." in absolute.parts or absolute.anchor != "/":
        raise InputError("unsafe archival root")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for component in absolute.parts[1:]:
            child = os.open(component, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except Exception:
        os.close(fd)
        raise


def _stamp(s):
    return s.st_dev, s.st_ino, s.st_nlink, s.st_mode, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def _read(root_fd, path, remaining, identities):
    parent = os.dup(root_fd)
    parts = path.split("/")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        for component in parts[:-1]:
            child = os.open(component, flags, dir_fd=parent)
            os.close(parent)
            parent = child
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    except FileNotFoundError:
        return None
    finally:
        os.close(parent)
    try:
        a = os.fstat(fd)
        identity = (a.st_dev, a.st_ino)
        if not stat.S_ISREG(a.st_mode) or a.st_nlink != 1:
            raise InputError(f"{path}: archive entry must be a regular single-link file")
        if identity in identities:
            raise InputError(f"{path}: alias of another archive entry")
        if a.st_size > remaining:
            raise InputError("archive exceeds cumulative byte limit")
        chunks = bytearray()
        while len(chunks) <= remaining:
            data = os.read(fd, min(1024 * 1024, remaining - len(chunks) + 1))
            if not data:
                break
            chunks.extend(data)
        if len(chunks) > remaining:
            raise InputError("archive exceeds cumulative byte limit")
        if _stamp(a) != _stamp(os.fstat(fd)) or len(chunks) != a.st_size:
            raise InputError(f"{path}: archive entry changed during read")
        identities.add(identity)
        return bytes(chunks)
    finally:
        os.close(fd)


def read_root_files(root, paths, max_bytes=MAX_BYTES):
    """Return exact bytes or None for absent paths, bounded collectively.

    Reject repeated paths and any ambiguous/unsafe source rather than produce
    a partial success report. Root must already exist.
    """
    if not _supported():
        raise InputError("secure archive reads are unsupported on this platform")
    if type(max_bytes) is not int or not 0 <= max_bytes <= MAX_BYTES:
        raise InputError("invalid archive byte limit")
    if isinstance(paths, str):
        raise InputError("archive paths must be a sequence")
    keys = []
    seen = set()
    for path in paths:
        validate_relative(path)
        if path in seen:
            raise InputError("duplicate archive path")
        if len(keys) >= MAX_PATHS:
            raise InputError("archive exceeds path count limit")
        keys.append(path)
        seen.add(path)
    identities = set()
    result = {}
    remaining = max_bytes
    try:
        root_fd = _open_root(root)
        try:
            for path in keys:
                value = _read(root_fd, path, remaining, identities)
                result[path] = value
                if value is not None:
                    remaining -= len(value)
        finally:
            os.close(root_fd)
    except OSError as exc:
        raise InputError(f"unsafe or unreadable archive entry: {exc.strerror}") from exc
    return result
