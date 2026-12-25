# setup-wfctl

A composite GitHub Action that installs [wfctl](https://github.com/GoCodeAlone/workflow), the CLI for the GoCodeAlone workflow engine.

## Usage

```yaml
steps:
  - uses: actions/checkout@v4
  - uses: GoCodeAlone/setup-wfctl@v1
  - run: wfctl infra plan -c infra.yaml
```

### With a specific version

```yaml
steps:
  - uses: actions/checkout@v4
  - uses: GoCodeAlone/setup-wfctl@v1
    with:
      version: 'v0.3.51'
  - run: wfctl validate -c app.yaml
```

### Full CI example

```yaml
name: Validate workflow config

on: [push, pull_request]

jobs:
  validate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: GoCodeAlone/setup-wfctl@v1
        with:
          version: 'latest'
          token: ${{ secrets.GITHUB_TOKEN }}
      - run: wfctl validate -c config/app.yaml
      - run: wfctl diff -c config/app.yaml --base main
```

## Inputs

| Input         | Description                                                                                                    | Required | Default                |
|---------------|----------------------------------------------------------------------------------------------------------------|----------|------------------------|
| `version`     | wfctl version to install (e.g. `v0.3.51`, `latest`)                                                           | No       | `latest`               |
| `token`       | GitHub token for downloading releases                                                                          | No       | `${{ github.token }}`  |
| `install-dir` | Directory to install a checksum-verified `wfctl` into. When set, existing binaries are not reused or self-updated, `sudo` is **not** used and the directory is added to `PATH`. Defaults to `/usr/local/bin` (existing behaviour). | No       | `` (uses `/usr/local/bin`) |
| `update-timeout-seconds` | Maximum time to allow an existing `wfctl` binary to self-update before falling back to release download. | No | `300` |
| `skip-update` | Set to `true` to skip `wfctl update` attempts when an existing binary does not match the requested version. | No | `false` |
| `download-timeout-seconds` | Maximum time for each release download request. | No | `60` |
| `download-connect-timeout-seconds` | Maximum time to establish each release download connection. | No | `30` |

## Self-hosted runners (no sudo)

On self-hosted runners where `sudo` is unavailable or intentionally blocked, set `install-dir` to a user-writable path:

```yaml
steps:
  - uses: actions/checkout@v4
  - uses: GoCodeAlone/setup-wfctl@v1
    with:
      install-dir: ${HOME}/.local/bin
  - run: wfctl version
```

The action will download `wfctl` directly into the specified directory, `chmod +x` it without `sudo`, and append the directory to `GITHUB_PATH` so subsequent steps can find the binary.

## Caching

Downloaded binaries are cached using `actions/cache@v5` keyed on version, OS, and architecture, under `RUNNER_TOOL_CACHE` (or `RUNNER_TEMP` if unset). Subsequent runs with the same version can skip the binary download but re-fetch the selected release checksum. Each cold download uses its own temporary directory; complete verified bytes are staged atomically into the cache.

## Existing wfctl binaries

When no explicit `install-dir` is set and a runner already has `wfctl` on
`PATH`, the action first checks its version.
If it already matches the requested version, the action reuses it and skips cache
restore and download. If it does not match, the action attempts a bounded
`wfctl update`; when the updated binary still does not match the requested
version, the action falls back to the verified release download path.

Set `skip-update: true` for pinned workflows that must not mutate the runner's
existing `wfctl` binary. In that mode, a mismatched existing binary is ignored
and the action uses the checksum-verified release download/cache path instead.

When `install-dir` is explicit, the action does not run or reuse any existing
`wfctl` by version alone, even if it already matches. It always selects the
checksum-verified release/cache, installs it into the resolved directory
without sudo, and adds that directory to `GITHUB_PATH`. It does not self-update
an existing binary in this mode (regardless of `skip-update`) and refuses a
symlink destination or an unexpected `PATH` binary at final verification. Choose a writable job-owned directory, not a shared mutable binary location. Relative paths and literal shell metacharacters are supported as data; colon, carriage return and newline are refused because they cannot be represented as a single PATH entry.

## Verification

When `version: latest` is used, the action resolves and prints the concrete
Workflow release tag before downloading. Release tags must be safe single URL
and cache directory components (letters/digits, dot, underscore, plus or hyphen,
starting with a letter or digit). Every download also fetches the
release `checksums.txt` file and verifies the selected `wfctl-${os}-${arch}`
asset before installing it. Download requests use bounded curl connection and
total request timeouts. The selected release checksum is carried through the
installation copy and checked again against the final installed bytes before
running `wfctl version`. A missing or conflicting verification receipt fails
closed. These checks protect against stale or accidentally overwritten cache and
installation files; they do not isolate a job from a hostile process with the
same local filesystem access.

After a new installation, the action adds its directory to `GITHUB_PATH`,
including the default `/usr/local/bin`, so a pre-existing binary earlier on
`PATH` cannot shadow it in later steps. Verification invokes the installed
binary by its absolute path and requires the resolved version to match.
Custom install directories are normalized to absolute paths so later steps can
change working directories. Reused binaries receive the same version check.

Run the offline shell regression tests with `python3 -m unittest discover -s tests`.

## License

MIT
