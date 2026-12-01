"""Serialize Facebook publishing attempts per client across local processes.

The Flask dashboard, n8n-triggered requests, and CLI can run concurrently on the
same Pi. An OS-level advisory lock prevents two attempts for one client from
passing the recent-history check at the same time. This is a concurrency guard,
not exactly-once delivery: an ambiguous Graph API timeout still needs manual
reconciliation before retrying.

Security invariants:
- Lock directory and files must be owned by the current service user.
- The directory is private (0700) and each lock file is private (0600).
- Symlinks, unsafe permissions, invalid paths, and lock errors fail closed.
- A busy lock is a normal non-blocking result; callers must not publish.
"""

from contextlib import contextmanager
import errno
import fcntl
import os
from pathlib import Path
import stat

POST_LOCK_DIR = Path.home() / ".hermes" / "fb-page-manager-post-locks"


class PostLockUnavailable(RuntimeError):
    """Raised when a safe per-client lock cannot be established."""


class PostAlreadyInProgress(RuntimeError):
    """Raised when another process already owns this client's publish lock."""


def _private_lock_file(client_id, lock_dir):
    """Open a verified private lock file, returning its descriptor or `None` if busy."""
    if isinstance(client_id, bool) or not isinstance(client_id, int) or client_id < 1:
        raise ValueError("Client id must be a positive integer")
    if not hasattr(os, "O_NOFOLLOW"):
        raise PostLockUnavailable("Safe no-follow file opening is unavailable")

    directory = Path(lock_dir)
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        directory_stat = os.lstat(directory)
    except OSError as error:
        raise PostLockUnavailable("Posting lock directory is unavailable") from error

    if (
        not stat.S_ISDIR(directory_stat.st_mode)
        or directory_stat.st_uid != os.geteuid()
        or stat.S_IMODE(directory_stat.st_mode) & 0o077
    ):
        raise PostLockUnavailable("Posting lock directory is not private and owner-controlled")

    lock_path = directory / f"client_{client_id}.lock"
    flags = os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW
    if hasattr(os, "O_CLOEXEC"):
        flags |= os.O_CLOEXEC
    descriptor = None
    try:
        descriptor = os.open(lock_path, flags, 0o600)
        file_stat = os.fstat(descriptor)
        if (
            not stat.S_ISREG(file_stat.st_mode)
            or file_stat.st_uid != os.geteuid()
            or stat.S_IMODE(file_stat.st_mode) & 0o077
        ):
            raise PostLockUnavailable("Posting lock file is not private and owner-controlled")
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(descriptor)
            descriptor = None
            return None
        except OSError as error:
            os.close(descriptor)
            descriptor = None
            if error.errno in (errno.EACCES, errno.EAGAIN):
                return None
            raise PostLockUnavailable("Posting lock could not be acquired") from error
        return descriptor
    except PostLockUnavailable:
        if descriptor is not None:
            os.close(descriptor)
        raise
    except OSError as error:
        if descriptor is not None:
            os.close(descriptor)
        raise PostLockUnavailable("Posting lock file is unavailable") from error


@contextmanager
def client_post_lock(client_id, lock_dir=None):
    """Yield whether this process exclusively holds the client's post lock.

    Pass `lock_dir` only for isolated tests; production uses the owner-only
    directory under the service user's Hermes home. The non-blocking behavior
    makes overlapping requests fail closed instead of waiting and timing out.
    """
    directory = POST_LOCK_DIR if lock_dir is None else Path(lock_dir)
    descriptor = _private_lock_file(client_id, directory)
    if descriptor is None:
        yield False
        return

    try:
        yield True
    finally:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        finally:
            os.close(descriptor)
