"""Static and synthetic shell controls; actual composite/remote cache logs are hosted gates."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
import textwrap
import unittest

WORKFLOW = Path(__file__).parents[1] / ".github/workflows/ci.yml"
PINS = {
    ("Linux", "x86_64"): "dc7731cde3aeceea91fcf3fb825ee13a31e3a518ae5d3f00d8ab956ee67db1a1",
    ("Linux", "aarch64"): "41d55941788588c8abd379a6859d4340510f2e4c4caed618cd0cca908ec9985d",
    ("Linux", "arm64"): "41d55941788588c8abd379a6859d4340510f2e4c4caed618cd0cca908ec9985d",
    ("Darwin", "x86_64"): "efb7eb83f1305baca05e7eabf7d44628df248cfdefa82f93c52236c4fe4954d1",
    ("Darwin", "arm64"): "1a8e834da92f2031bda30f09d7f06e7409371ab3244aa9e68f977a74081a36f3",
    ("Darwin", "aarch64"): "1a8e834da92f2031bda30f09d7f06e7409371ab3244aa9e68f977a74081a36f3",
}


def job():
    return WORKFLOW.read_text().split("\n  hosted-uncached:\n", 1)[1]


def shell(name):
    block = job().split(f"      - name: {name}\n", 1)[1].split("      - ", 1)[0]
    return textwrap.dedent(block.split("        run: |\n", 1)[1])


class HostedSmokeContract(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="hosted-wfctl-smoke-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.out = self.root / "out"

    def run_shell(self, script, **env):
        self.out.unlink(missing_ok=True)
        base = {"PATH": "/usr/bin:/bin", "HOME": str(self.root), "RUNNER_TEMP": str(self.root),
                "GITHUB_OUTPUT": str(self.out), "LC_ALL": "C"}
        return subprocess.run(["/bin/bash", "--noprofile", "--norc", "-c", script],
                              env={**base, **env}, cwd=self.root, capture_output=True,
                              text=True, timeout=5)

    def test_exact_hosted_composite_is_distinct_and_uncached(self):
        source = job()
        self.assertIn("os: [ubuntu-latest, macos-latest]", source)
        self.assertIn("timeout-minutes: 8", source)
        self.assertIn("persist-credentials: false", source)
        self.assertEqual(re.findall(r"(?m)^        uses: (.+)$", source), ["./"])
        self.assertIn("version: v0.96.1", source)
        self.assertIn("use-cache: 'false'", source)
        self.assertIn("expected-sha256: ${{ steps.smoke-pin.outputs.digest }}", source)
        self.assertIn("install-dir: ${{ steps.smoke-pin.outputs.install_dir }}", source)
        self.assertNotIn("continue-on-error:", source)
        self.assertNotIn("secrets.", source)
        self.assertIn("\npermissions:\n  contents: read\n", WORKFLOW.read_text())

    def test_actual_selector_pins_each_platform_and_refuses_unknown(self):
        script = shell("Select independently pinned release and fresh install path")
        prefix = 'uname() { case "$1" in -s) printf "%s\\n" "$OS";; -m) printf "%s\\n" "$ARCH";; *) exit 99;; esac; }\n'
        for (os_name, arch), digest in PINS.items():
            with self.subTest(os=os_name, arch=arch):
                r = self.run_shell(prefix + script, OS=os_name, ARCH=arch)
                self.assertEqual(r.returncode, 0, r.stderr)
                outputs = dict(line.split("=", 1) for line in self.out.read_text().splitlines())
                self.assertEqual(outputs["digest"], digest)
                path = Path(outputs["install_dir"])
                self.assertEqual(path.parent, self.root)
                self.assertEqual(list(path.iterdir()), [])
                self.assertEqual(path.stat().st_mode & 0o777, 0o700)
                path.rmdir()
        for os_name, arch in (("Linux", "riscv64"), ("Windows", "x86_64")):
            r = self.run_shell(prefix + script, OS=os_name, ARCH=arch)
            self.assertNotEqual(r.returncode, 0)
            self.assertFalse(self.out.exists())

    def test_actual_independent_verification_rejects_wrong_digest_before_execution(self):
        script = shell("Independently verify installed executable and uncached cleanup")
        local = self.root / "install"
        local.mkdir()
        executable = local / "wfctl"
        marker = self.root / "executed"
        executable.write_text('#!/bin/sh\nprintf "run\\n" >> "$MARKER"\nprintf "v0.96.1\\n"\n')
        executable.chmod(0o700)
        digest = hashlib.sha256(executable.read_bytes()).hexdigest()
        env = {"PATH": str(local) + ":/usr/bin:/bin", "EXPECTED_SHA": "a" * 64,
               "INSTALL_DIR": str(local), "MARKER": str(marker)}
        r = self.run_shell(script, **env)
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(marker.exists())
        r = self.run_shell(script, **{**env, "EXPECTED_SHA": digest})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(marker.read_text(), "run\n")
        (self.root / "setup-wfctl-uncached.leftover").mkdir()
        r = self.run_shell(script, **{**env, "EXPECTED_SHA": digest})
        self.assertNotEqual(r.returncode, 0)
        self.assertTrue((self.root / "setup-wfctl-uncached.leftover").is_dir())
