"""Tests for private, cross-process per-client posting locks.

The lock only serializes publishing attempts; content freshness remains the
separate responsibility of the posting engine's recent-history guard.
"""

import multiprocessing
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import post_lock
import run_client
from post_lock import PostLockUnavailable, client_post_lock


def _hold_lock(lock_dir, ready, release):
    """Hold a test lock in a child process to verify OS-level exclusion."""
    try:
        with client_post_lock(1, lock_dir) as acquired:
            ready.set()
            if acquired:
                release.wait(timeout=5)
    except Exception:
        ready.set()
        raise


class ClientPostLockTests(unittest.TestCase):
    """Verify lock privacy, cross-process exclusion, and fail-closed behavior."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.lock_dir = Path(self.temp_dir.name) / "locks"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_lock_directory_and_file_are_private(self):
        with client_post_lock(1, self.lock_dir) as acquired:
            self.assertTrue(acquired)
            self.assertEqual(stat.S_IMODE(self.lock_dir.stat().st_mode), 0o700)
            lock_path = self.lock_dir / "client_1.lock"
            self.assertEqual(stat.S_IMODE(lock_path.stat().st_mode), 0o600)

    def test_lock_blocks_another_process_until_release(self):
        context = multiprocessing.get_context("fork")
        ready = context.Event()
        release = context.Event()
        process = context.Process(target=_hold_lock, args=(self.lock_dir, ready, release))
        process.start()
        try:
            self.assertTrue(ready.wait(timeout=3), "child did not acquire the lock")
            with client_post_lock(1, self.lock_dir) as acquired:
                self.assertFalse(acquired)
        finally:
            release.set()
            process.join(timeout=3)
        self.assertEqual(process.exitcode, 0)
        with client_post_lock(1, self.lock_dir) as acquired:
            self.assertTrue(acquired)

    def test_unsafe_directory_fails_closed(self):
        self.lock_dir.mkdir(mode=0o755)
        self.lock_dir.chmod(0o755)
        with self.assertRaises(PostLockUnavailable):
            with client_post_lock(1, self.lock_dir):
                self.fail("unsafe lock directory must not be acquired")

    def test_symlinked_lock_file_fails_closed(self):
        self.lock_dir.mkdir(mode=0o700)
        target = Path(self.temp_dir.name) / "target.lock"
        target.touch(mode=0o600)
        (self.lock_dir / "client_1.lock").symlink_to(target)
        with self.assertRaises(PostLockUnavailable):
            with client_post_lock(1, self.lock_dir):
                self.fail("symlinked lock file must not be acquired")

    def test_invalid_client_id_is_rejected(self):
        with self.assertRaises(ValueError):
            with client_post_lock(0, self.lock_dir):
                self.fail("invalid client id must not be acquired")

    def test_unsafe_lock_path_fails_before_client_lookup_or_facebook_request(self):
        with tempfile.TemporaryDirectory() as directory:
            unsafe_dir = Path(directory) / "locks"
            unsafe_dir.mkdir(mode=0o755)
            unsafe_dir.chmod(0o755)
            with patch.object(post_lock, "POST_LOCK_DIR", unsafe_dir), \
                 patch.object(run_client, "get_client") as get_client, \
                 patch.object(run_client, "log_post_attempt") as log_attempt, \
                 patch.object(run_client.requests, "post") as facebook_post:
                with self.assertRaises(PostLockUnavailable):
                    run_client.do_post(1)
        get_client.assert_not_called()
        facebook_post.assert_not_called()
        self.assertEqual(log_attempt.call_args.args[2], "failure")
        self.assertIn("lock unavailable", log_attempt.call_args.args[3].lower())

    def test_busy_video_post_skips_before_video_generator(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(post_lock, "POST_LOCK_DIR", Path(directory)):
                with client_post_lock(1) as acquired:
                    self.assertTrue(acquired)
                    with patch("video_gen.generate_video_for_client") as generator:
                        with self.assertRaises(post_lock.PostAlreadyInProgress):
                            run_client.do_video_post(1)
                generator.assert_not_called()

    def test_busy_post_skips_before_client_lookup_or_facebook_request(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(post_lock, "POST_LOCK_DIR", Path(directory)):
                with client_post_lock(1) as acquired:
                    self.assertTrue(acquired)
                    with (
                        patch.object(run_client, "get_client", return_value=None) as get_client,
                        patch.object(run_client, "log_post_attempt") as log_attempt,
                        patch.object(run_client.requests, "post") as facebook_post,
                    ):
                        with self.assertRaises(post_lock.PostAlreadyInProgress):
                            run_client.do_post(1)
                get_client.assert_not_called()
                facebook_post.assert_not_called()
                log_attempt.assert_called_once()
                self.assertEqual(log_attempt.call_args.args[2], "skipped")
                self.assertIn("progress", log_attempt.call_args.args[3].lower())


if __name__ == "__main__":
    unittest.main()
