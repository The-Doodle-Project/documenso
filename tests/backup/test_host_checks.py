"""The two read-only host checks: installed files against the checkout, and database volumes nothing uses."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

BACKUP = Path(__file__).resolve().parents[2] / "backup"
INSTALLED = BACKUP / "check-installed.sh"
VOLUMES = BACKUP / "check-db-volumes.sh"


def destinations():
    """(source, installed path) for every file install-restic.sh copies, read from the installer itself."""
    text = (BACKUP / "install-restic.sh").read_text()
    names = dict(re.findall(r'^(\w+_DIR)="(/[^"]*)"', text, re.M))
    found = []
    for source, target in re.findall(r'^install -m \d+(?: -o root -g root)? "\$\{SRC_DIR\}/([^"]+)"\s+"([^"]+)"', text, re.M):
        if source == "backup.env.example":  # a template for a file the operator edits
            continue
        target = re.sub(r"\$\{(\w+)\}", lambda m: names[m.group(1)], target)
        if target.endswith("/"):
            target += Path(source).name
        found.append((source, target))
    return found


class Installed(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for source, target in destinations():
            copy = self.root / target.lstrip("/")
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(BACKUP / source, copy)

    def check(self):
        return subprocess.run(["bash", str(INSTALLED)], capture_output=True, text=True,
                              env={**os.environ, "ROOT_DIR": str(self.root)})

    def test_installer_was_read(self):
        self.assertGreaterEqual(len(destinations()), 13)

    def test_matching_host_passes(self):
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_every_installed_file_is_compared(self):
        for source, target in destinations():
            with self.subTest(source):
                copy = self.root / target.lstrip("/")
                copy.write_text("old\n")
                result = self.check()
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(f"DIFFERS {target}", result.stdout)
                copy.unlink()
                self.assertIn(f"MISSING {target}", self.check().stdout)
                shutil.copyfile(BACKUP / source, copy)


# Stands in for docker: VOLUMES lists the volumes, USED names those a running container mounts.
FAKE_DOCKER = """#!/usr/bin/env bash
[ -z "${BROKEN:-}" ] || exit 1
case "$1 $2" in
  "volume ls") for v in $VOLUMES; do echo "$v"; done ;;
  "ps -q") v="${4#volume=}"; case " $USED " in *" $v "*) echo abc123 ;; esac ;;
  *) exit 64 ;;
esac
"""


class Volumes(unittest.TestCase):
    def check(self, volumes, used="", **extra):
        with tempfile.TemporaryDirectory() as tmp:
            docker = Path(tmp) / "docker"
            docker.write_text(FAKE_DOCKER)
            docker.chmod(0o755)
            env = {**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}", "VOLUMES": volumes, "USED": used, **extra}
            return subprocess.run(["bash", str(VOLUMES)], capture_output=True, text=True, env=env)

    def test_volume_in_use_passes(self):
        result = self.check("documenso-db other", used="documenso-db")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_unused_volume_is_reported(self):
        result = self.check("documenso-db old_documenso-db other", used="documenso-db")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stdout.split(), ["UNUSED", "old_documenso-db"])

    def test_no_volume_at_all_passes(self):
        self.assertEqual(self.check("other").returncode, 0)

    def test_docker_failure_is_not_a_pass(self):
        self.assertEqual(self.check("documenso-db", BROKEN="1").returncode, 2)


if __name__ == "__main__":
    unittest.main()
