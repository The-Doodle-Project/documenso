"""The restore rehearsal checks the stack folders the newest snapshot was given, not a list typed into it."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "backup" / "restore-rehearsal.sh"

# Stands in for restic. A restore copies the files under RESTORED (what "the snapshot" holds) into the target.
FAKE_RESTIC = """#!/usr/bin/env bash
case "$1 $*" in
  snapshots*--json*) cat "$SNAPSHOTS" ;;
  stats*) echo '{"total_size": 1}' ;;
  restore*) while [ "$1" != "--target" ]; do shift; done; mkdir -p "$2" && cp -R "$RESTORED/." "$2" ;;
esac
"""


class Stacks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.live = self.root / "live"
        self.restored = self.root / "snapshot"
        self.live.mkdir()
        self.restored.mkdir()

    def stack(self, name, files=("docker-compose.yml",), restored=None, live=True):
        """A stack folder on the host (live) and what the snapshot holds of it (restored, default: all)."""
        folder = self.live / name
        kept = self.restored / str(folder).lstrip("/")
        for f in files:
            if live:
                folder.mkdir(exist_ok=True)
                (folder / f).write_text("x\n")
        for f in files if restored is None else restored:
            kept.mkdir(parents=True, exist_ok=True)
            (kept / f).write_text("x\n")
        return str(folder)

    def rehearse(self, paths, older=()):
        stubs = {"id": "#!/bin/sh\necho 0\n", "flock": "#!/bin/sh\nexit 0\n", "docker": "#!/bin/sh\nexit 0\n",
                 "restic": FAKE_RESTIC}
        for name, body in stubs.items():
            (self.root / name).write_text(body)
            (self.root / name).chmod(0o755)
        (self.root / "backup.env").write_text('PG_CONTAINERS=""\n')  # the script reads it under `set -u`
        (self.root / "snapshots.json").write_text(json.dumps([
            {"time": "2026-01-01T03:00:00Z", "paths": list(older)},
            {"time": "2026-01-02T03:00:00Z", "paths": list(paths)},
        ]))
        env = os.environ | {
            "PATH": f"{self.root}:{os.environ['PATH']}", "CONFIG_FILE": str(self.root / "backup.env"),
            "LOCK_FILE": str(self.root / "lock"), "WORK_DIR": str(self.root / "work"),
            "STACK_ROOT": str(self.live), "SNAPSHOTS": str(self.root / "snapshots.json"),
            "RESTORED": str(self.restored),
        }
        done = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=30)
        # The proxy and certificate checks fail here (there is none); only the stack lines are looked at.
        return [line for line in done.stdout.splitlines() if "stack" in line]

    def failed(self, lines):
        return [line for line in lines if "FAIL" in line]

    def test_the_stacks_of_the_newest_snapshot_are_checked(self):
        gone = str(self.live / "docs-stack")
        lines = self.rehearse([self.stack("a-stack"), self.stack("b-stack", ("compose.yaml",))], older=[gone])
        self.assertEqual(self.failed(lines), [])
        self.assertIn("a-stack", "\n".join(lines))
        self.assertIn("b-stack", "\n".join(lines))
        self.assertNotIn("docs-stack", "\n".join(lines))

    def test_a_compose_file_that_did_not_come_back_fails(self):
        path = self.stack("a-stack", ("docker-compose.yml", "docker-compose.image.yml"), restored=("docker-compose.yml",))
        failed = self.failed(self.rehearse([path]))
        self.assertEqual(len(failed), 1, failed)
        self.assertIn("docker-compose.image.yml", failed[0])

    def test_a_listed_stack_with_nothing_restored_fails(self):
        path = self.stack("a-stack", restored=(), live=False)
        self.assertTrue(self.failed(self.rehearse([path])))

    def test_a_stack_without_a_compose_file_needs_its_files(self):
        self.assertEqual(self.failed(self.rehearse([self.stack("e-stack", (".env",))])), [])

    def test_no_stack_in_the_list_fails(self):
        failed = self.failed(self.rehearse(["/etc/oltp-relay"]))
        self.assertTrue(any("no stack folder" in line for line in failed), failed)


if __name__ == "__main__":
    unittest.main()
