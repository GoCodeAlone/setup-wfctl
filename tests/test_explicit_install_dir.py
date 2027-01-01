"""Exercise the actual action shell steps with owned binaries and directories."""

import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_version_streams import ACTION, TARGET, script_named


class ExplicitDirectoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="explicit wfctl ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.local = self.root / "runner local"
        self.shared = self.root / "shared bin"
        self.scratch = self.root / "scratch"
        for directory in (self.local, self.shared, self.scratch):
            directory.mkdir()
        self.events = self.root / "events"
        self.output = self.root / "output"

    def binary(self, directory, version):
        path = directory / "wfctl"
        path.write_text("#!/bin/sh\n"
                        "printf '%s %s\\n' \"$0\" \"$1\" >> \"$EVENTS\"\n"
                        "[ \"$1\" = version ] || exit 99\n"
                        "printf '%s\\n' '" + version + "' >&2\n")
        path.chmod(0o755)
        return path

    def step(self, name, *, path, explicit=True, skip_update=True, use_existing=False):
        self.events.unlink(missing_ok=True)
        self.output.unlink(missing_ok=True)
        env = {
            "PATH": os.pathsep.join([str(p) for p in path] + ["/usr/bin", "/bin"]),
            "HOME": str(self.root), "RUNNER_TEMP": str(self.scratch),
            "GITHUB_ACTION_PATH": str(ACTION.parent), "GITHUB_OUTPUT": str(self.output),
            "TARGET_VERSION": TARGET, "UPDATE_TIMEOUT_SECONDS": "1",
            "SKIP_UPDATE": str(skip_update).lower(),
            "REQUESTED_INSTALL_DIR": str(self.local) if explicit else "",
            "RESOLVED_INSTALL_DIR": str(self.local), "INSTALL_DIR": str(self.local),
            "USE_EXISTING": str(use_existing).lower(),
            "EVENTS": str(self.events), "LC_ALL": "C",
        }
        binary = self.local / "wfctl"
        env["RELEASE_SHA"] = hashlib.sha256(binary.read_bytes()).hexdigest() if binary.exists() else ""
        result = subprocess.run(
            ["/bin/bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c",
             script_named(name)], env=env, cwd=self.root, capture_output=True, timeout=5)
        self.assertEqual(list(self.scratch.iterdir()), [], "version scratch leaked")
        return result

    def test_verified_version_output_contract(self):
        action = ACTION.read_text()
        self.assertIn("\noutputs:\n  version:\n", action)
        self.assertIn("    value: ${{ steps.verified.outputs.version }}\n", action)
        self.assertIn("    - name: Verify installation\n      id: verified\n", action)

    def test_explicit_directory_always_selects_verified_install(self):
        # Global or local artifacts claim the exact requested version, but
        # explicit custody must not execute or trust either by version alone.
        self.binary(self.shared, TARGET)
        for local_version in (None, TARGET, "v0.86.0"):
            with self.subTest(local_version=local_version):
                if local_version is None:
                    (self.local / "wfctl").unlink(missing_ok=True)
                else:
                    self.binary(self.local, local_version)
                for path in ([self.shared, self.local], [self.local, self.shared]):
                    for skip in (True, False):
                        with self.subTest(path=path, skip=skip):
                            result = self.step("Reuse or update existing wfctl",
                                               path=path, skip_update=skip)
                            self.assertEqual(result.returncode, 0, result.stderr)
                            self.assertEqual(self.output.read_text(), "use_existing=false\n")
                            self.assertFalse(self.events.exists(), "existing binary executed")

    def test_default_matching_global_reuse_preserved(self):
        self.binary(self.shared, TARGET)
        result = self.step("Reuse or update existing wfctl", path=[self.shared], explicit=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.output.read_text(), "use_existing=true\n")
        self.assertIn(str(self.shared / "wfctl"), self.events.read_text())

    def test_explicit_final_refuses_shadow_and_reused_claim(self):
        self.binary(self.local, TARGET)
        self.binary(self.shared, TARGET)
        for path, reused in (([self.shared, self.local], False),
                              ([self.local, self.shared], True)):
            with self.subTest(path=path, reused=reused):
                result = self.step("Verify installation", path=path, use_existing=reused)
                self.assertNotEqual(result.returncode, 0, "unverified explicit PATH accepted")
                self.assertFalse(self.events.exists(), "binary executed before authority check")
                self.assertFalse(self.output.exists(), "unverified version published")

    def test_explicit_final_only_verified_local_binary_runs(self):
        local = self.binary(self.local, TARGET)
        self.binary(self.shared, TARGET)
        result = self.step("Verify installation", path=[self.local, self.shared])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.events.read_text(), f"{local} version\n")
        self.assertEqual(self.output.read_text(), f"version={TARGET}\n")
        local.unlink()
        result = self.step("Verify installation", path=[self.local, self.shared])
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.events.exists())

    def test_explicit_final_refuses_symlink_to_shared_binary(self):
        shared = self.binary(self.shared, TARGET)
        (self.local / "wfctl").symlink_to(shared)
        result = self.step("Verify installation", path=[self.local, self.shared])
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.events.exists())

    def test_explicit_final_wrong_version_refused(self):
        self.binary(self.local, "v0.86.0")
        self.binary(self.shared, TARGET)
        result = self.step("Verify installation", path=[self.local, self.shared])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(str(self.local / "wfctl"), self.events.read_text())
        self.assertFalse(self.output.exists(), "mismatched version published")


if __name__ == "__main__":
    unittest.main()
