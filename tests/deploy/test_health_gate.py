"""deploy.sh reports a deploy as done only when the app itself says that it is well. Runs the real script."""
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "deploy/doodlessd/deploy.sh"
OLD = "registry.example/fleet/documenso:v2.0.0-tdp.1@sha256:" + "a" * 64
NEW = "registry.example/fleet/documenso:v2.0.0-tdp.2@sha256:" + "b" * 64

# Stands in for docker. Which image "runs" follows the compose file of the stack, as it would after `up -d`.
FAKE_DOCKER = """#!/usr/bin/env bash
new=0; grep -q 'tdp.2@' "$STACK_DIR/docker-compose.image.yml" 2>/dev/null && new=1
case "$*" in
  *RestartCount*) ((new)) && [[ -n "${NEW_RESTARTS:-}" ]] && echo x >> "$STACK_DIR/restarts"; wc -l < "$STACK_DIR/restarts" 2>/dev/null || echo 0 ;;
  *State.Health.Status*) ((new)) && echo "${NEW_DOCKER_HEALTH:-healthy}" || echo healthy ;;
  *Config.Image*) ((new)) && echo "%(new)s" || echo "%(old)s" ;;
  *"image inspect"*) echo sha256:new ;;
  *.Image*) ((new)) && echo sha256:new || echo sha256:old ;;
  *printenv*) echo documenso ;;
  *pg_dumpall*) echo "-- dump" ;;
  *api/health*) ((new)) && echo "${NEW_APP_HEALTH-ok}" || echo "${OLD_APP_HEALTH-ok}"; echo "a warning of node" >&2 ;;
esac
""" % {"old": OLD, "new": NEW}


class HealthGate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.stack = Path(tmp.name) / "stack"
        incoming = self.stack / "incoming"
        incoming.mkdir(parents=True)
        fake_bin = self.stack / "bin"
        fake_bin.mkdir()
        (fake_bin / "docker").write_text(FAKE_DOCKER)
        (fake_bin / "docker").chmod(0o755)
        for folder, ref in ((self.stack, OLD), (incoming, NEW)):
            for name in ("docker-compose.yml", "docker-compose.azure-kv.yml"):
                (folder / name).write_text("services: {}\n")
            (folder / "docker-compose.image.yml").write_text(f"services:\n  documenso:\n    image: {ref}\n")
        self.path = f"{fake_bin}:{os.environ['PATH']}"

    def deploy(self, wait="4", **env):
        began = time.monotonic()
        result = subprocess.run(["bash", str(SCRIPT), "incoming"], cwd=self.stack, text=True, capture_output=True,
                                env={**os.environ, "STACK_DIR": str(self.stack), "PATH": self.path,
                                     "HEALTH_WAIT_SECONDS": wait, **env})
        self.seconds = time.monotonic() - began
        self.output = result.stdout + result.stderr
        return result.returncode

    def assert_rolled_back(self, code):
        self.assertNotEqual(code, 0, self.output)
        self.assertIn("rolled back", self.output)
        self.assertNotIn(f"documenso is healthy on {NEW}", self.output)
        self.assertIn(OLD, (self.stack / "docker-compose.image.yml").read_text())
        self.assertFalse((self.stack / ".deployed-image").exists())

    def test_a_healthy_app_is_a_done_deploy(self):
        self.assertEqual(self.deploy(), 0, self.output)
        self.assertEqual((self.stack / ".deployed-image").read_text().strip(), NEW)

    def test_docker_healthy_but_the_app_is_not(self):
        for answer in ("error", "warning", ""):
            with self.subTest(answer):
                self.assert_rolled_back(self.deploy(NEW_APP_HEALTH=answer))

    def test_a_certificate_problem_from_before_does_not_block_a_fix(self):
        self.assertEqual(self.deploy(NEW_APP_HEALTH="warning", OLD_APP_HEALTH="warning"), 0, self.output)
        self.assertIn("Check the signing certificate", self.output)

    def test_an_error_from_before_is_still_an_error(self):
        self.assert_rolled_back(self.deploy(NEW_APP_HEALTH="error", OLD_APP_HEALTH="error"))

    def test_an_app_that_keeps_restarting_is_given_up_early(self):
        self.assert_rolled_back(self.deploy(wait="60", NEW_DOCKER_HEALTH="starting", NEW_RESTARTS="1"))
        self.assertLess(self.seconds, 30)

    def test_never_healthy(self):
        self.assert_rolled_back(self.deploy(NEW_DOCKER_HEALTH="unhealthy"))


if __name__ == "__main__":
    unittest.main()
