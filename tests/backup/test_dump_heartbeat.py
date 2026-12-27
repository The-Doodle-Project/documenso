"""The backup heartbeat needs a database dump (TDP-1709). Runs the real script with stand-ins for restic and docker."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "backup/doodlessd-backup.sh"

# Stands in for docker: one database container, `up`, that dumps cleanly. Any other name is not running.
FAKE_DOCKER = """#!/usr/bin/env bash
case "$*" in
  "inspect -f {{.State.Running}} up") echo true ;;
  inspect*) echo false ;;
  *printenv*) echo postgres ;;
  *pg_dumpall*) echo "-- PostgreSQL database cluster dump complete" ;;
esac
"""

FAKE_OTLP = """otlp_warn_if_disabled() { :; }
otlp_log() { echo "log $1 $3" >> "$OTLP_OUT"; }
otlp_gauge() { echo "gauge $1" >> "$OTLP_OUT"; }
"""


class Heartbeat(unittest.TestCase):
    def run_backup(self, containers):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir, lib = root / "bin", root / "lib"
            bin_dir.mkdir(), lib.mkdir()
            stubs = {
                "docker": FAKE_DOCKER,
                "id": "#!/bin/sh\necho 0\n",
                "flock": "#!/bin/sh\nexit 0\n",
                "install": '#!/bin/sh\nfor last; do :; done\nmkdir -p "$last"\n',
                "restic": '#!/bin/sh\necho "restic $1" >> "$RESTIC_OUT"\n',
                "dpkg": "#!/bin/sh\n",
                "systemctl": "#!/bin/sh\n",
            }
            for name, body in stubs.items():
                (bin_dir / name).write_text(body)
                (bin_dir / name).chmod(0o755)
            (lib / "lib-otlp.sh").write_text(FAKE_OTLP)
            config = root / "backup.env"
            config.write_text(
                f"RESTIC_REPOSITORY=s3:test\nRESTIC_PASSWORD=test\nSTAGE_DIR={root}/stage\n"
                f'NPM_DATA={root}/npm\nPG_CONTAINERS="{containers}"\n'
            )
            otlp, restic = root / "otlp", root / "restic"
            otlp.touch(), restic.touch()
            env = os.environ | {
                "PATH": f"{bin_dir}:{os.environ['PATH']}", "CONFIG_FILE": str(config), "LIB_DIR": str(lib),
                "LOCK_FILE": str(root / "lock"), "OTLP_OUT": str(otlp), "RESTIC_OUT": str(restic),
            }
            done = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=30)
            return done, otlp.read_text(), restic.read_text()

    def assert_no_heartbeat(self, containers, named):
        done, otlp, restic = self.run_backup(containers)
        self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotIn("gauge backup.last_success.timestamp", otlp)
        self.assertRegex(otlp, rf"log ERROR .*{named}")
        # The files are still backed up: a missing dump must not cost the rest.
        self.assertIn("restic backup", restic)

    def test_all_dumps_taken_sends_the_heartbeat(self):
        done, otlp, _ = self.run_backup("up")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("gauge backup.last_success.timestamp", otlp)

    def test_a_container_that_is_not_running_stops_the_heartbeat(self):
        self.assert_no_heartbeat("up renamed-db", "renamed-db")

    def test_an_empty_dump_list_stops_the_heartbeat(self):
        self.assert_no_heartbeat("", "PG_CONTAINERS is empty")

    def test_a_rehearsal_does_not_run_beside_another_job(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stubs = {"id": "#!/bin/sh\necho 0\n", "flock": "#!/bin/sh\nexit 1\n",
                     "docker": f'#!/bin/sh\necho "$@" >> {root}/docker-calls\n',
                     "restic": f'#!/bin/sh\necho "$@" >> {root}/restic-calls\n'}
            for name, body in stubs.items():
                (root / name).write_text(body)
                (root / name).chmod(0o755)
            (root / "backup.env").write_text("")
            env = os.environ | {"PATH": f"{root}:{os.environ['PATH']}", "CONFIG_FILE": str(root / "backup.env"),
                                "LOCK_FILE": str(root / "lock"), "WORK_DIR": str(root / "work")}
            script = SCRIPT.with_name("restore-rehearsal.sh")
            done = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True, timeout=30)
            self.assertNotEqual(done.returncode, 0)
            # The other run's scratch container and files are left alone.
            self.assertFalse((root / "docker-calls").exists(), done.stdout + done.stderr)
            self.assertFalse((root / "restic-calls").exists(), done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
