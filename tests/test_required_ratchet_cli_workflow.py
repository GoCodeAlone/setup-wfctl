"""Keep the temporary Ratchet CLI recovery workflow inert and equivalent."""
from pathlib import Path
import re
import unittest


WORKFLOW = (
    Path(__file__).resolve().parents[1]
    / ".github/workflows/required-ratchet-cli-ci.yml"
)
JOBS = {
    "build": ("Build", "ubuntu-latest"),
    "windows-build": ("Windows Build", "ubuntu-latest"),
    "windows-release-smoke": ("Windows Release Smoke", "windows-2025"),
    "release-check": ("Release Check", "ubuntu-latest"),
    "tui-smoke": ("TUI Smoke", "ubuntu-latest"),
    "windows-conpty-smoke": ("Windows ConPTY Smoke", "windows-2025"),
    "tap-preflight": ("Tap Preflight", "ubuntu-latest"),
    "test": ("Test", "ubuntu-latest"),
    "lint": ("Lint", "ubuntu-latest"),
    "vet": ("Vet", "ubuntu-latest"),
}


class TestRequiredRatchetCLIWorkflow(unittest.TestCase):
    def setUp(self):
        self.source = WORKFLOW.read_text(encoding="utf-8")
        header, jobs = self.source.split("\njobs:\n", 1)
        self.header = header
        parts = re.split(r"(?m)^  ([a-z][a-z-]*):\n", jobs)
        self.assertEqual(parts[0], "")
        self.jobs = dict(zip(parts[1::2], parts[2::2]))
        self.assertEqual(len(self.jobs), len(parts[1::2]))

    def test_inert_target_and_admission(self):
        self.assertIn(
            "\non:\n  pull_request:\n    branches: [master]\n"
            "    paths: ['internal/releaseguard/workflow_test.go']\n",
            self.header,
        )
        self.assertNotRegex(self.header, r"(?m)^  (push|workflow_dispatch|pull_request_target):")
        self.assertIn("\npermissions:\n  contents: read\n  packages: read\n", self.header)
        admission = self.jobs["admission"]
        for field in (
            'permissions: {}',
            'test "$GITHUB_REPOSITORY" = GoCodeAlone/ratchet-cli',
            'test "$GITHUB_EVENT_NAME" = pull_request',
            'test "$PR_BASE_REPO" = "$GITHUB_REPOSITORY"',
            'test "$GITHUB_BASE_REF" = master',
            'test "$PR_BASE_REF" = master',
            '[[ "$PR_NUMBER" =~ ^[1-9][0-9]*$ ]] || exit 1',
            'test "$GITHUB_REF" = "refs/pull/$PR_NUMBER/merge"',
            '[[ "$GITHUB_SHA" =~ ^[0-9a-f]{40}$ ]] || exit 1',
        ):
            self.assertIn(field, admission)
        self.assertNotIn("uses:", admission)

    def test_preserves_jobs_and_exact_checkout(self):
        self.assertEqual(set(self.jobs), {"admission", *JOBS})
        for job, (name, runner) in JOBS.items():
            with self.subTest(job=job):
                text = self.jobs[job]
                self.assertIn(f"    name: {name}\n", text)
                self.assertIn(f"    runs-on: {runner}\n", text)
                needs = "[admission, build]" if job == "test" else "[admission]"
                self.assertIn(f"    needs: {needs}\n", text)
                self.assertIn("repository: GoCodeAlone/ratchet-cli", text)
                self.assertIn("ref: ${{ github.sha }}", text)
                self.assertIn("persist-credentials: false", text)
                self.assertIn('test "$(git rev-parse HEAD)" = "$GITHUB_SHA"', text)
                self.assertEqual(text.count("actions/checkout@"), 1)
                self.assertIn('go-version: "1.27.5"', text)
                self.assertIn("cache: false", text)
        for action in re.findall(r"(?m)^\s*-?\s*uses:\s*(\S+)", self.source):
            self.assertRegex(action, r"^[^@\s]+@[0-9a-f]{40}$")

    def test_compatible_release_tool_versions(self):
        release = self.jobs["release-check"]
        self.assertEqual(release.count('version: "v2.20.7"'), 2)
        self.assertNotIn("~> v2", release)
        self.assertIn("version: v2.16.0", self.jobs["lint"])
        self.assertNotIn("v2.11.3", self.jobs["lint"])

    def test_coverage_preserved_without_external_execution(self):
        self.assertNotIn("codecov", self.source.lower())
        self.assertNotRegex(self.source, r"(?m)^\s*[^#\n]*:\s*write\s*$")
        test = self.jobs["test"]
        steps = (
            "go test -race -coverprofile=coverage.out -covermode=atomic -skip "
            "'^(TestACPClientExecBinarySmoke|TestACPClientLifecycleBinarySmoke)' ./...",
            "test -s coverage.out",
            'test "$(head -n 1 coverage.out)" = \'mode: atomic\'',
            'test "$(wc -l < coverage.out)" -gt 1',
            "go tool cover -func=coverage.out >/dev/null",
            "actions/upload-artifact@043fb46d1a93c77aae656e7c1c64a875d1fc6a0a",
            "name: ratchet-race-coverage",
            "path: coverage.out",
            "if-no-files-found: error",
        )
        indices = [test.index(step) for step in steps]
        self.assertEqual(indices, sorted(indices))


if __name__ == "__main__":
    unittest.main()
