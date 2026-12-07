"""vietsub.core.fsio: a write either completes or leaves the previous file untouched."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from vietsub.core import fsio


class AtomicWriteTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="vietsub-fsio-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def leftovers(self):
        return [path.name for path in self.root.rglob("*") if path.name.endswith(".tmp")]

    def test_creates_parents_replaces_existing_content_and_leaves_no_temporary_file(self):
        target = self.root / "sâu" / "hơn" / "dữ liệu.bin"
        self.assertEqual(fsio.write_bytes_atomic(target, b"one"), target)
        self.assertEqual(target.read_bytes(), b"one")
        fsio.write_bytes_atomic(str(target), b"two")
        self.assertEqual(target.read_bytes(), b"two")
        self.assertEqual(self.leftovers(), [])

    def test_a_failed_replace_keeps_the_old_file_and_cleans_up(self):
        target = self.root / "config.json"
        target.write_bytes(b"old")
        with patch.object(os, "replace", side_effect=PermissionError("locked")), self.assertRaises(PermissionError):
            fsio.write_bytes_atomic(target, b"new")
        self.assertEqual(target.read_bytes(), b"old")
        self.assertEqual(self.leftovers(), [])

    def test_the_temporary_file_sits_next_to_the_target_with_the_requested_prefix(self):
        target = self.root / "queue.json"
        seen = []
        real_replace = os.replace

        def spy(source, destination):
            seen.append(Path(source))
            real_replace(source, destination)

        with patch.object(os, "replace", side_effect=spy):
            fsio.write_bytes_atomic(target, b"a")
            fsio.write_bytes_atomic(target, b"b", prefix="queue.json.")
        self.assertEqual([path.parent for path in seen], [self.root, self.root])
        self.assertRegex(seen[0].name, r"^\.queue\.json\.[0-9a-f]{32}\.tmp$")
        self.assertRegex(seen[1].name, r"^queue\.json\.[0-9a-f]{32}\.tmp$")

    def test_fsync_is_on_by_default_and_can_be_skipped(self):
        with patch.object(os, "fsync") as fsync:
            fsio.write_bytes_atomic(self.root / "a", b"x")
            self.assertEqual(fsync.call_count, 1)
            fsio.write_bytes_atomic(self.root / "b", b"x", fsync=False)
            self.assertEqual(fsync.call_count, 1)

    def test_the_guard_sees_every_touched_path_and_can_refuse_before_anything_is_written(self):
        target = self.root / "manifest.json"
        seen = []
        fsio.write_bytes_atomic(target, b"x", guard=seen.append)
        self.assertEqual(seen[0], target)
        self.assertEqual(seen.count(target), 2, "before creating the temporary file and right before the replace")
        temporary = [path for path in seen if path != target]
        self.assertEqual(len(set(temporary)), 1)
        self.assertTrue(temporary[0].name.endswith(".tmp"))

        def refuse(path):
            raise ValueError("unsafe path")

        with self.assertRaises(ValueError):
            fsio.write_bytes_atomic(self.root / "other" / "file", b"x", guard=refuse)
        self.assertFalse((self.root / "other").exists())

    def test_a_guard_that_fails_before_the_replace_keeps_the_old_file(self):
        target = self.root / "manifest.json"
        target.write_bytes(b"old")
        calls = []

        def guard(path):
            calls.append(path)
            if len(calls) == 3:          # target, temporary, then target again
                raise ValueError("path changed while writing")

        with self.assertRaises(ValueError):
            fsio.write_bytes_atomic(target, b"new", guard=guard)
        self.assertEqual(target.read_bytes(), b"old")
        self.assertEqual(self.leftovers(), [])

    def test_a_custom_opener_creates_the_temporary_file(self):
        opened = []

        def opener(temporary):
            opened.append(temporary)
            return os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)

        fsio.write_bytes_atomic(self.root / "private.json", b"{}", opener=opener)
        self.assertEqual(len(opened), 1)
        self.assertEqual((self.root / "private.json").read_bytes(), b"{}")

    def test_text_newlines_follow_open_semantics(self):
        fsio.write_text_atomic(self.root / "lf.txt", "a\nb\n")
        self.assertEqual((self.root / "lf.txt").read_bytes(), b"a\nb\n")
        fsio.write_text_atomic(self.root / "crlf.txt", "a\nb\n", newline="\r\n")
        self.assertEqual((self.root / "crlf.txt").read_bytes(), b"a\r\nb\r\n")
        fsio.write_text_atomic(self.root / "platform.txt", "a\n", newline=None)
        self.assertEqual((self.root / "platform.txt").read_bytes(), ("a" + os.linesep).encode())
        fsio.write_text_atomic(self.root / "vi.txt", "Tiếng Việt")
        self.assertEqual((self.root / "vi.txt").read_text(encoding="utf-8"), "Tiếng Việt")

    def test_json_is_serialized_before_any_file_is_touched(self):
        target = self.root / "data.json"
        fsio.write_json_atomic(target, {"tên": "Việt", "n": 1}, trailing_newline=True)
        self.assertEqual(target.read_text(encoding="utf-8"), '{\n  "tên": "Việt",\n  "n": 1\n}\n')
        fsio.write_json_atomic(target, {"a": [1, 2]}, indent=None, separators=(",", ":"))
        self.assertEqual(target.read_bytes(), b'{"a":[1,2]}')
        for bad in ({"x": object()}, {"x": float("nan")}):
            with self.subTest(bad=bad), self.assertRaises((TypeError, ValueError)):
                fsio.write_json_atomic(target, bad)
        self.assertEqual(target.read_bytes(), b'{"a":[1,2]}')
        self.assertEqual(self.leftovers(), [])
        fsio.write_json_atomic(target, {"x": float("nan")}, allow_nan=True)
        self.assertIn("NaN", target.read_text(encoding="utf-8"))
        self.assertEqual(json.loads((self.root / "data.json").read_text(encoding="utf-8").replace("NaN", "null")), {"x": None})

    def test_windows_replace_retries_transient_sharing_and_access_errors(self):
        target = self.root / "config.json"
        target.write_bytes(b"old")
        real_replace = os.replace
        errors = [
            PermissionError(13, "sharing violation", str(target), 32),
            PermissionError(13, "access denied", str(target), 5),
        ]
        attempts = []

        def flaky_replace(src, dst):
            attempts.append((src, dst))
            if errors:
                raise errors.pop(0)
            real_replace(src, dst)

        with (
            patch.object(fsio.os, "name", "nt"),
            patch.object(os, "replace", side_effect=flaky_replace),
            patch.object(fsio.time, "sleep") as sleep,
        ):
            fsio.write_bytes_atomic(target, b"new")

        self.assertEqual(target.read_bytes(), b"new")
        self.assertEqual(len(attempts), 3)
        delays = [call.args[0] for call in sleep.call_args_list]
        self.assertEqual(len(delays), 2)
        self.assertGreater(delays[1], delays[0])
        self.assertEqual(self.leftovers(), [])

    def test_windows_replace_caps_retries_at_eight_and_skips_non_retryable_winerror(self):
        target = self.root / "config.json"
        target.write_bytes(b"old")
        sharing_err = PermissionError(13, "sharing violation", str(target), 32)
        with (
            patch.object(fsio.os, "name", "nt"),
            patch.object(os, "replace", side_effect=sharing_err) as replace,
            patch.object(fsio.time, "sleep") as sleep,
            self.assertRaises(PermissionError),
        ):
            fsio.write_bytes_atomic(target, b"new")
        self.assertEqual(replace.call_count, 8)
        delays = [call.args[0] for call in sleep.call_args_list]
        self.assertEqual(len(delays), 7)
        self.assertEqual(delays, sorted(delays))
        self.assertGreater(delays[-1], delays[0])
        self.assertEqual(target.read_bytes(), b"old")
        self.assertEqual(self.leftovers(), [])

        other_err = PermissionError(13, "other permission error", str(target), 19)
        with (
            patch.object(fsio.os, "name", "nt"),
            patch.object(os, "replace", side_effect=other_err) as replace,
            patch.object(fsio.time, "sleep") as sleep,
            self.assertRaises(PermissionError),
        ):
            fsio.write_bytes_atomic(target, b"new")
        self.assertEqual(replace.call_count, 1)
        sleep.assert_not_called()


if __name__ == "__main__":
    unittest.main()
