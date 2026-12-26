"""Offline shell-step controls for restored-cache integrity.

The release source and binaries are synthetic fixtures, not production artifacts.
Only curl is replaced by a fail-closed local fixture boundary. GitHub expressions
are substituted with fixed fixture values; legacy /tmp/wfctl paths are redirected
to owned fixture paths. This is not hosted Actions/cache or release authenticity
validation. The earlier existing-PATH reuse/update branch is outside this suite.
"""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest

ACTION = Path(os.environ.get("SETUP_WFCTL_ACTION", Path(__file__).parents[1] / "action.yml"))
VERSION = "v9.8.7"


def action_steps():
    steps = []
    for block in re.split(r"(?m)^    - name: ", ACTION.read_text())[1:]:
        name, body = block.split("\n", 1)
        scalar = re.search(r"^      run: (.+)$", body, re.M)
        if not scalar:
            continue
        script = scalar.group(1) if scalar.group(1) != "|" else textwrap.dedent(body[scalar.end() + 1:])
        condition = re.search(r"^      if: (.+)$", body, re.M)
        env = {}
        header = body[:scalar.start()]
        if "      env:\n" in header:
            for key, value in re.findall(r"^        ([A-Z_]+): (.+)$", header, re.M):
                env[key] = value
        steps.append((name, condition.group(1) if condition else None, env, script))
    return steps


class CacheIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="cache-integrity-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.cache = self.root / "cache"
        self.installed = self.root / "installed explicit"
        self.authority = self.root / "independent-release-fixture"
        self.runner_temp = self.root / "runner-temp"
        self.legacy_temp = self.root / "legacy-tmp"
        for directory in (self.cache, self.installed, self.authority, self.runner_temp, self.legacy_temp):
            directory.mkdir()
        self.events = self.root / "events"
        self.os_name = "darwin"
        self.arch = "arm64"
        self.asset = "wfctl-darwin-arm64"
        self.payload = self.binary(VERSION, self.asset)
        self.set_release(self.payload)
        self.cached(self.payload)
        self.fetch = self.root / "fetch.py"
        self.fetch.write_text('''import os, pathlib, shutil, sys
args = sys.argv[1:]
urls = [x for x in args if x.startswith("https://")]
if len(urls) != 1 or "-o" not in args:
    sys.exit(90)
base = "https://github.com/GoCodeAlone/workflow/releases/download/" + os.environ["FIXTURE_VERSION"] + "/"
url = urls[0]
if url == base + "checksums.txt":
    filename, event = "checksums.txt", "checksums"
elif url == base + os.environ["FIXTURE_ASSET"]:
    filename, event = "binary", "download"
else:
    sys.exit(91)
with open(os.environ["EXEC_LOG"], "a") as f:
    f.write(event + "\\n")
source = pathlib.Path(os.environ["FIXTURE_AUTHORITY"]) / filename
if not source.is_file():
    sys.exit(22)
destination = pathlib.Path(args[args.index("-o") + 1]).resolve()
owned_root = pathlib.Path(os.environ["FIXTURE_ROOT"]).resolve()
if not destination.is_relative_to(owned_root):
    sys.exit(92)
if os.environ.get("FIXTURE_DEST_LOG"):
    with open(os.environ["FIXTURE_DEST_LOG"], "a") as log:
        log.write(str(destination) + "\\n")
shutil.copyfile(source, destination)
''')

    @staticmethod
    def binary(version, asset):
        return ("#!/bin/sh\n# synthetic " + asset + "\n"
                "printf '%s\\n' execute >> \"$EXEC_LOG\"\n"
                "[ \"$1\" = version ] || exit 99\n"
                "printf '%s\\n' '" + version + "'\n").encode()

    def cached(self, payload):
        path = self.cache / "wfctl"
        path.write_bytes(payload)
        path.chmod(0o755)

    def set_release(self, payload):
        (self.authority / "binary").write_bytes(payload)
        digest = hashlib.sha256(payload).hexdigest()
        (self.authority / "checksums.txt").write_text(f"{digest}  {self.asset}\n")

    def run_action(self, cache_hit=True, *, shadow=None, tamper=None, expected_sha=""):
        if not cache_hit:
            (self.cache / "wfctl").unlink(missing_ok=True)
        (self.root / "github-path").unlink(missing_ok=True)
        values = {
            "steps.version.outputs.version": VERSION,
            "steps.platform.outputs.os": self.os_name,
            "steps.platform.outputs.arch": self.arch,
            "steps.cache-path.outputs.dir": str(self.cache),
            "steps.cache-path.outputs.bin": str(self.cache / "wfctl"),
            "steps.install.outputs.install_dir": str(self.installed),
            "steps.install.outputs.use_sudo": "false",
            "steps.existing.outputs.use_existing": "false",
            "steps.download.outputs.sha256": "",
            "steps.verify-cache.outputs.sha256": "",
            "steps.installation.outputs.sha256": "",
            "steps.cache.outputs.cache-hit": str(cache_hit).lower(),
            "inputs.token": "synthetic-offline-token",
            "inputs.expected-sha256": expected_sha,
            "inputs.install-dir": str(self.installed),
            "inputs.update-timeout-seconds": "1",
            "inputs.skip-update": "true",
            "inputs.download-connect-timeout-seconds": "1",
            "inputs.download-timeout-seconds": "1",
        }

        def render(text):
            return re.sub(r"\$\{\{\s*(.*?)\s*\}\}", lambda match: values[match.group(1)], text)

        def enabled(condition):
            if condition is None:
                return True
            for term in condition.split(" && "):
                match = re.fullmatch(r"([\w.-]+) (==|!=) '([^']*)'", term)
                if match is None:
                    self.fail("Unsupported action condition in fixture runner: " + term)
                key, op, expected = match.groups()
                equal = values[key] == expected
                if equal != (op == "=="):
                    return False
            return True

        env = {
            "PATH": ((str(shadow) + ":") if shadow else "") + str(self.installed) + ":/usr/bin:/bin",
            "HOME": str(self.root),
            "TMPDIR": str(self.runner_temp),
            "RUNNER_TEMP": str(self.runner_temp),
            "GITHUB_OUTPUT": str(self.root / "github-output"),
            "GITHUB_PATH": str(self.root / "github-path"),
            "GITHUB_ACTION_PATH": str(ACTION.parent.resolve()),
            "EXEC_LOG": str(self.events),
            "FIXTURE_VERSION": VERSION,
            "FIXTURE_ASSET": self.asset,
            "FIXTURE_AUTHORITY": str(self.authority),
            "FIXTURE_ROOT": str(self.root),
            "TEST_PYTHON": sys.executable,
            "FIXTURE_FETCH": str(self.fetch),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        selected = False
        completed = []
        result = None
        for name, condition, step_env, script in action_steps():
            if name == ("Reuse or update existing wfctl" if shadow else "Download wfctl"):
                selected = True
            if not selected or not enabled(condition):
                continue
            Path(env["GITHUB_OUTPUT"]).unlink(missing_ok=True)
            rendered = render(script).replace("/tmp/wfctl", str(self.legacy_temp / "wfctl"))
            rendered = 'curl() { "$TEST_PYTHON" -I -B -S "$FIXTURE_FETCH" "$@"; }\nsudo() { echo sudo >> "$EXEC_LOG"; return 97; }\n' + rendered
            result = subprocess.run(
                ["/bin/bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", rendered],
                env={**env, **{k: render(v) for k, v in step_env.items()}},
                cwd=self.root, capture_output=True, text=True, timeout=5,
            )
            completed.append(name)
            if result.returncode:
                break
            step_id = {"Reuse or update existing wfctl": "existing", "Download wfctl": "download",
                       "Verify cached wfctl": "verify-cache", "Install wfctl": "installation"}.get(name)
            output = Path(env["GITHUB_OUTPUT"])
            if step_id and output.exists():
                outputs = dict(line.split("=", 1) for line in output.read_text().splitlines())
                for key, value in outputs.items():
                    values[f"steps.{step_id}.outputs.{key}"] = value
            if tamper == "cache" and name in ("Download wfctl", "Verify cached wfctl"):
                self.cached(self.payload + b"# changed after verification\n")
            if tamper == "install-authority" and name in ("Download wfctl", "Verify cached wfctl"):
                values["inputs.install-dir"] = ""
                values["steps.install.outputs.use_sudo"] = "true"
            if tamper == "cache-receipt" and name in ("Download wfctl", "Verify cached wfctl"):

                changed = self.payload + b"# forged cache and step receipt\n"
                self.cached(changed)
                values[f"steps.{step_id}.outputs.sha256"] = hashlib.sha256(changed).hexdigest()
            if tamper == "installed-receipt" and name == "Install wfctl":
                changed = self.payload + b"# forged installed bytes and step receipt\n"
                path = self.installed / "wfctl"
                path.write_bytes(changed)
                path.chmod(0o755)
                values[f"steps.{step_id}.outputs.sha256"] = hashlib.sha256(changed).hexdigest()
            if tamper == "installed" and name == "Install wfctl":
                path = self.installed / "wfctl"
                path.write_bytes(self.payload + b"# changed after installation\n")
                path.chmod(0o755)
            if name == "Add install directory to PATH":
                # Emulate the Actions runner prepending the step's GITHUB_PATH
                # entries before the final verification step.
                env["PATH"] = Path(env["GITHUB_PATH"]).read_text().strip() + ":" + env["PATH"]
        self.assertIsNotNone(result, "No selected shell steps executed")
        self.assertEqual(list(self.runner_temp.iterdir()), [], "Checksum scratch file leaked")
        self.assertEqual(list(self.cache.glob(".setup-wfctl-cache.*")), [], "Cache stage leaked")
        self.assertEqual(list(self.installed.glob(".setup-wfctl-install.*")), [], "Install stage leaked")
        events = self.events.read_text().splitlines() if self.events.exists() else []
        return result, events, completed

    def assert_rejected_before_execution(self, cache_hit=True, expected_events=None):
        result, events, _ = self.run_action(cache_hit)
        self.assertNotEqual(result.returncode, 0, "Bad artifact unexpectedly accepted")
        self.assertNotIn("execute", events, "Rejected artifact executed before validation")
        self.assertFalse((self.installed / "wfctl").exists(), "Rejected artifact installed")
        if expected_events is not None:
            self.assertEqual(events, expected_events)

    def test_cache_action_uses_immutable_commit(self):
        block = ACTION.read_text().split("    - name: Cache wfctl\n", 1)[1].split("    - name: ", 1)[0]
        self.assertRegex(block, r"(?m)^      uses: actions/cache@[0-9a-f]{40}(?:\s+#.*)?$")

    def test_trusted_pin_rejects_forged_matching_release_and_cache_before_execution(self):
        trusted = hashlib.sha256(self.payload).hexdigest()
        forged = self.binary(VERSION, self.asset) + b"# impostor advertises the correct version\n"
        self.set_release(forged)
        for cache_hit in (True, False):
            with self.subTest(cache_hit=cache_hit):
                self.events.unlink(missing_ok=True)
                (self.installed / "wfctl").unlink(missing_ok=True)
                self.cached(forged)
                result, events, completed = self.run_action(cache_hit, expected_sha=trusted)
                self.assertNotEqual(result.returncode, 0, f"forged matching release pair accepted; events={events}")
                self.assertIn("trusted expected-sha256", result.stderr)
                self.assertEqual(events, ["checksums"], "impostor reached download or execution")
                self.assertNotIn("Install wfctl", completed)
                self.assertFalse((self.installed / "wfctl").exists())

    def test_trusted_pin_valid_cold_and_cache_hit_preserve_actual_execution(self):
        trusted = hashlib.sha256(self.payload).hexdigest()
        for cache_hit in (True, False):
            with self.subTest(cache_hit=cache_hit):
                self.events.unlink(missing_ok=True)
                self.cached(self.payload)
                result, events, _ = self.run_action(cache_hit, expected_sha=trusted)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(events, ["checksums", "execute"] if cache_hit else ["checksums", "download", "execute"])
                self.assertEqual((self.installed / "wfctl").read_bytes(), self.payload)

    def test_trusted_pin_rejects_other_platform_even_with_self_consistent_release(self):
        wrong_platform = hashlib.sha256(self.binary(VERSION, "wfctl-linux-amd64")).hexdigest()
        result, events, _ = self.run_action(expected_sha=wrong_platform)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(events, ["checksums"])
        self.assertFalse((self.installed / "wfctl").exists())

    def test_trusted_pin_rechecks_checksum_receipt_before_install_and_execution(self):
        trusted = hashlib.sha256(self.payload).hexdigest()
        for tamper in ("cache-receipt", "installed-receipt"):
            with self.subTest(tamper=tamper):
                self.events.unlink(missing_ok=True)
                (self.installed / "wfctl").unlink(missing_ok=True)
                self.cached(self.payload)
                result, events, _ = self.run_action(expected_sha=trusted, tamper=tamper)
                self.assertNotEqual(result.returncode, 0, "forged verified receipt accepted")
                self.assertIn("trusted expected-sha256", result.stderr)
                self.assertNotIn("execute", events)

    def test_trusted_pin_rejects_changed_install_authority_before_sudo(self):
        trusted = hashlib.sha256(self.payload).hexdigest()
        result, events, _ = self.run_action(expected_sha=trusted, tamper="install-authority")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("expected-sha256", result.stderr)
        self.assertEqual(events, ["checksums"], "pin reached sudo or execution")
        self.assertFalse((self.installed / "wfctl").exists())

    def test_trusted_pin_cannot_reuse_existing_binary(self):
        trusted = hashlib.sha256(self.payload).hexdigest()
        shadow = self.root / "shadow pin"
        shadow.mkdir()
        binary = shadow / "wfctl"
        binary.write_bytes(self.payload + b"# unverified existing binary\n")
        binary.chmod(0o755)
        result, events, _ = self.run_action(shadow=shadow, expected_sha=trusted)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(events, ["checksums", "execute"])
        self.assertEqual((self.installed / "wfctl").read_bytes(), self.payload)

    def test_trusted_pin_requires_explicit_safe_inputs_before_network(self):
        script = next(step[3] for step in action_steps() if step[0] == "Determine version")
        trusted = hashlib.sha256(self.payload).hexdigest()
        for pin, version, directory in (
            ("invalid", VERSION, str(self.installed)),
            (trusted, "latest", str(self.installed)),
            (trusted, VERSION, ""),
            (trusted.upper(), VERSION, str(self.installed)),
        ):
            with self.subTest(pin=pin, version=version, directory=directory):
                self.events.unlink(missing_ok=True)
                output = self.root / "input-output"
                output.unlink(missing_ok=True)
                env = {"PATH": "/usr/bin:/bin", "GH_TOKEN": "", "PINNED_SHA": pin,
                       "REQUESTED_VERSION": version, "REQUESTED_INSTALL_DIR": directory,
                       "GITHUB_OUTPUT": str(output), "EXEC_LOG": str(self.events)}
                sentinel = 'curl() { echo network >> "$EXEC_LOG"; return 97; }\n'
                result = subprocess.run(["/bin/bash", "-c", sentinel + script], env=env,
                                        cwd=self.root, capture_output=True, text=True, timeout=5)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("expected-sha256", result.stderr)
                self.assertFalse(self.events.exists(), "invalid pin reached network")
                self.assertFalse(output.exists(), "invalid pin emitted a version")

    def test_trusted_pin_rejects_unsupported_detected_platform(self):
        script = next(step[3] for step in action_steps() if step[0] == "Determine OS and arch")
        output = self.root / "platform-output"
        env = {"PATH": "/usr/bin:/bin", "PINNED_SHA": hashlib.sha256(self.payload).hexdigest(),
               "GITHUB_OUTPUT": str(output)}
        prefix = 'uname() { if [ "$1" = -s ]; then echo Linux; else echo riscv64; fi; }\n'
        result = subprocess.run(["/bin/bash", "-c", prefix + script], env=env,
                                cwd=self.root, capture_output=True, text=True, timeout=5)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("expected-sha256", result.stderr)
        self.assertFalse(output.exists(), "unsupported platform was authorized")

    def test_valid_cache_verified_before_execution(self):
        source = ACTION.read_text()
        marker = "    - name: Verify cached wfctl\n"
        self.assertEqual(source.count(marker), 1)
        header = source.split(marker, 1)[1].split("      run:", 1)[0]
        self.assertEqual(re.findall(r"^      shell: (.+)$", header, re.M), ["bash"])
        self.assertEqual(re.findall(r"^      if: (.+)$", header, re.M), [
            "steps.existing.outputs.use_existing != 'true' && steps.cache.outputs.cache-hit == 'true'"
        ])
        self.assertNotIn("continue-on-error:", header, "Guard failure must stop installation")
        result, events, completed = self.run_action()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(events, ["checksums", "execute"])
        self.assertLess(completed.index("Verify cached wfctl"), completed.index("Install wfctl"))

    def test_valid_other_platform_uses_selected_asset(self):
        self.os_name, self.arch, self.asset = "linux", "amd64", "wfctl-linux-amd64"
        self.payload = self.binary(VERSION, self.asset)
        self.set_release(self.payload)
        self.cached(self.payload)
        result, events, _ = self.run_action()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(events, ["checksums", "execute"])

    def test_explicit_directory_uses_verified_release_not_matching_path(self):
        for cache_hit in (True, False):
            with self.subTest(cache_hit=cache_hit):
                self.events.unlink(missing_ok=True)
                (self.root / "github-output").unlink(missing_ok=True)
                (self.root / "github-path").unlink(missing_ok=True)
                shadow = self.root / "shared global"
                shadow.mkdir(exist_ok=True)
                old = self.binary(VERSION, self.asset) + b"# unrelated matching version\n"
                shared = shadow / "wfctl"
                shared.write_bytes(old)
                shared.chmod(0o755)
                result, events, completed = self.run_action(cache_hit, shadow=shadow)
                self.assertEqual(result.returncode, 0, result.stderr)
                expected = ["checksums", "execute"] if cache_hit else ["checksums", "download", "execute"]
                self.assertEqual(events, expected)
                self.assertIn("Install wfctl", completed)
                self.assertEqual((self.installed / "wfctl").read_bytes(), self.payload)
                self.assertEqual(shared.read_bytes(), old)

    def test_explicit_destination_symlink_refused_without_execution(self):
        target = self.root / "shared-binary"
        original = self.binary(VERSION, self.asset) + b"# shared custody\n"
        target.write_bytes(original)
        target.chmod(0o755)
        destination = self.installed / "wfctl"
        destination.symlink_to(target)
        result, events, _ = self.run_action()
        self.assertNotEqual(result.returncode, 0, "symlink install accepted")
        self.assertEqual(events, ["checksums"])
        self.assertTrue(destination.is_symlink())
        self.assertEqual(target.read_bytes(), original)

    def test_literal_install_directory_survives_all_actual_steps(self):
        self.installed = self.root / 'literal $(touch PWNED) "quoted"'
        self.installed.mkdir()
        result, events, _ = self.run_action()
        self.assertFalse((self.root / "PWNED").exists(), "resolved path interpreted as shell")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.installed / "wfctl").read_bytes(), self.payload)
        self.assertEqual(events, ["checksums", "execute"])

    def test_post_verification_cache_change_is_refused(self):
        for cache_hit in (True, False):
            with self.subTest(cache_hit=cache_hit):
                self.cached(self.payload)
                self.events.unlink(missing_ok=True)
                destination = self.installed / "wfctl"
                prior = self.payload + b"# previous owned installation\n"
                destination.write_bytes(prior)
                destination.chmod(0o755)
                result, events, _ = self.run_action(cache_hit, tamper="cache")
                self.assertNotEqual(result.returncode, 0, "altered verified cache accepted")
                self.assertNotIn("execute", events)
                self.assertEqual(destination.read_bytes(), prior, "prior install was overwritten")

    def test_post_install_byte_change_is_never_executed(self):
        for cache_hit in (True, False):
            with self.subTest(cache_hit=cache_hit):
                self.cached(self.payload)
                self.events.unlink(missing_ok=True)
                result, events, _ = self.run_action(cache_hit, tamper="installed")
                self.assertNotEqual(result.returncode, 0, "altered installed bytes accepted")
                self.assertNotIn("execute", events)

    def test_parallel_cold_downloads_use_distinct_owned_scratch(self):
        name, _, step_env, script = next(step for step in action_steps() if step[0] == "Download wfctl")
        def run(index):
            cache = self.root / f"cache-{index}"
            dest_log = self.root / f"dest-{index}"
            values = {"steps.version.outputs.version": VERSION, "steps.platform.outputs.os": self.os_name,
                      "steps.platform.outputs.arch": self.arch, "steps.cache-path.outputs.dir": str(cache),
                      "steps.cache-path.outputs.bin": str(cache / "wfctl"), "inputs.token": "synthetic-offline-token",
                      "inputs.download-connect-timeout-seconds": "1", "inputs.download-timeout-seconds": "1",
                      "inputs.expected-sha256": ""}
            def render(text):
                return re.sub(r"\$\{\{\s*(.*?)\s*\}\}", lambda match: values[match.group(1)], text)
            rendered = render(script).replace("/tmp/wfctl", str(self.legacy_temp / "wfctl"))
            rendered = 'curl() { "$TEST_PYTHON" -I -B -S "$FIXTURE_FETCH" "$@"; }\n' + rendered
            env = {"PATH": "/usr/bin:/bin", "HOME": str(self.root), "TMPDIR": str(self.runner_temp),
                   "RUNNER_TEMP": str(self.runner_temp), "GITHUB_ACTION_PATH": str(ACTION.parent.resolve()),
                   "GITHUB_OUTPUT": str(self.root / f"output-{index}"), "EXEC_LOG": str(self.root / f"events-{index}"),
                   "FIXTURE_VERSION": VERSION, "FIXTURE_ASSET": self.asset, "FIXTURE_AUTHORITY": str(self.authority),
                   "FIXTURE_ROOT": str(self.root), "FIXTURE_DEST_LOG": str(dest_log), "TEST_PYTHON": sys.executable,
                   "FIXTURE_FETCH": str(self.fetch), "PYTHONDONTWRITEBYTECODE": "1"}
            result = subprocess.run(["/bin/bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", rendered],
                                    env={**env, **{k: render(v) for k, v in step_env.items()}}, cwd=self.root,
                                    capture_output=True, text=True, timeout=5)
            return result, set(dest_log.read_text().splitlines()), cache / "wfctl"
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = list(pool.map(run, (1, 2)))
        self.assertTrue(first[1].isdisjoint(second[1]), "cold downloads reused scratch paths")
        for result, paths, binary in (first, second):
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(paths), 2)
            self.assertEqual(binary.read_bytes(), self.payload)
        self.assertEqual(list(self.runner_temp.iterdir()), [], "download scratch leaked")

    def test_tampered_cache_is_rejected(self):
        self.cached(self.payload + b"# tampered\n")
        self.assert_rejected_before_execution()

    def test_wrong_version_cache_is_rejected_before_execution(self):
        self.cached(self.binary("v9.8.6", self.asset))
        self.assert_rejected_before_execution()

    def test_wrong_platform_cache_is_rejected(self):
        self.cached(self.binary(VERSION, "wfctl-linux-amd64"))
        self.assert_rejected_before_execution()

    def test_self_consistent_forged_cache_manifest_is_ignored(self):
        forged = self.payload + b"# forged but internally consistent cache\n"
        self.cached(forged)
        (self.cache / "checksums.txt").write_text(hashlib.sha256(forged).hexdigest() + "  " + self.asset + "\n")
        self.assert_rejected_before_execution()

    def test_missing_cached_binary_is_rejected(self):
        (self.cache / "wfctl").unlink()
        self.assert_rejected_before_execution()

    def test_empty_cached_binary_is_rejected(self):
        self.cached(b"")
        self.assert_rejected_before_execution()

    def test_symlink_cached_binary_is_rejected(self):
        target = self.root / "linked-binary"
        target.write_bytes(self.payload)
        target.chmod(0o755)
        (self.cache / "wfctl").unlink()
        (self.cache / "wfctl").symlink_to(target)
        self.assert_rejected_before_execution()

    def test_unavailable_release_checksums_fail_closed(self):
        (self.authority / "checksums.txt").unlink()
        self.assert_rejected_before_execution()

    def test_missing_asset_checksum_fails_closed(self):
        (self.authority / "checksums.txt").write_text("")
        self.assert_rejected_before_execution()

    def test_other_platform_checksum_cannot_authorize_cache(self):
        (self.authority / "checksums.txt").write_text(hashlib.sha256(self.payload).hexdigest() + "  wfctl-linux-amd64\n")
        self.assert_rejected_before_execution()

    def test_wrong_release_checksum_cannot_authorize_cache(self):
        wrong = self.binary("v9.8.6", self.asset)
        (self.authority / "checksums.txt").write_text(hashlib.sha256(wrong).hexdigest() + "  " + self.asset + "\n")
        self.assert_rejected_before_execution()

    def test_malformed_checksum_fails_closed(self):
        (self.authority / "checksums.txt").write_text("not-a-sha256  " + self.asset + "\n")
        self.assert_rejected_before_execution()

    def test_duplicate_asset_checksum_fails_closed(self):
        path = self.authority / "checksums.txt"
        path.write_text(path.read_text() * 2)
        self.assert_rejected_before_execution()

    def test_valid_cache_miss_preserves_download_verification(self):
        result, events, _ = self.run_action(cache_hit=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(events, ["checksums", "download", "execute"])

    def test_tampered_cache_miss_is_rejected(self):
        (self.authority / "binary").write_bytes(self.payload + b"# bad download\n")
        self.assert_rejected_before_execution(cache_hit=False, expected_events=["checksums", "download"])

    def test_cache_miss_without_checksums_is_rejected(self):
        (self.authority / "checksums.txt").unlink()
        self.assert_rejected_before_execution(cache_hit=False, expected_events=["checksums"])

    def test_cache_miss_failed_binary_download_is_rejected(self):
        (self.authority / "binary").unlink()
        self.assert_rejected_before_execution(cache_hit=False, expected_events=["checksums", "download"])


if __name__ == "__main__":
    unittest.main()
