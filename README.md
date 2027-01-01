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
| `expected-sha256` | Independently trusted lowercase 64-hex SHA256 for the selected platform binary. Requires explicit `version` and `install-dir`; every checksum receipt must match it. | No | `` (legacy release checksum verification) |
| `use-cache` | Exact `true` or `false`; `false` requires independent pinned bytes and disables shared Actions caching. | No | `true` |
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

Downloaded binaries are cached using the immutable `actions/cache` v5.1.0 commit keyed on version, OS, and architecture, under `RUNNER_TOOL_CACHE` (or `RUNNER_TEMP` if unset). Subsequent runs with the same version can skip the binary download but re-fetch the selected release checksum. Each cold download uses its own temporary directory; complete verified bytes are staged atomically into the cache.

### Disable shared cache for trusted qualification and release

Set `use-cache: false` with an explicit `version`, a job-owned `install-dir`,
and the independently reviewed platform `expected-sha256`. The action skips
`actions/cache` entirely (both restore and post-job save), never reads the
existing runner tool cache, and downloads into a newly created directory under
`RUNNER_TEMP`. Only the verified bytes are installed and executed. Successful
installation removes its exact fresh staging file and directory without pruning
any existing caches. If a failure occurs, invocation-owned scratch may remain
in runner temporary storage for normal runner cleanup; it is never submitted to
Actions cache by this action. Uncached mode requires the runner-provided
`RUNNER_TEMP` to be an existing physical absolute directory (no symlink,
relative path, or path alias). It verifies the root and fresh child directory
identities before cleanup. This assumes a trusted hosted runner or equivalently
controlled runner; it does not defend against an actively hostile same-user
process changing filesystem state concurrently. The default `true` retains prior behavior;
anything other than the exact strings `true` and `false` fails closed.

This is an action-level opt-out, not a change to cache authorization for other
steps in the calling workflow.

The ordinary public CI workflow also runs the exact checked-out composite on
Ubuntu and macOS hosted runners with this mode, an immutable release and an
independently pinned platform digest. The final independent checksum, version,
PATH and staging-cleanup check must pass; review the hosted job log for the
fresh download and absence of a cache restore or post-job save. Legacy default
cache behavior remains covered by the separate offline tests.

### Independently pinned release bytes (optional)

For release qualification or other workflows that require a digest from an
independent reviewed source, set `expected-sha256` to the exact selected
`wfctl-${os}-${arch}` release binary digest. For example, on an **Ubuntu x64**
runner using the Workflow v0.95.1 release:

```yaml
steps:
  - uses: GoCodeAlone/setup-wfctl@<reviewed-release-commit-sha>
    with:
      version: 'v0.95.1'
      install-dir: ${{ runner.temp }}/wfctl-bin
      expected-sha256: '0cfe81a03163171e69791b9d52ef2836e274d9e0e713f9c476bd295b02834b1c'
      skip-update: true
  - run: wfctl version
```

Use a different independently reviewed digest for each selected Linux/macOS
amd64/arm64 platform. The example SHA is only for Linux amd64 v0.95.1, not a
universal cross-platform checksum. Replace the action commit placeholder with
the reviewed release commit that includes this input. The pin must be 64 lowercase hexadecimal characters (no
`sha256:` prefix), with an explicit release version (not `latest`) and a
job-owned `install-dir`. Invalid input or a missing/mismatched selected release
checksum fails closed before any existing, downloaded, or cached executable
is invoked. Both cache hits and cold downloads re-fetch the selected release
checksum, require it to match the independent digest, verify the bytes before
installation, and bind subsequent verification receipts to the same digest.
This mode never runs/reuses or self-updates a pre-existing PATH binary or uses
sudo. It does not protect against a hostile same-filesystem process changing
bytes after verification. Omitting the input retains the legacy selected
release checksum behavior without independent digest pinning.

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

## Outputs

| Output | Description |
| --- | --- |
| `version` | Concrete version confirmed by final installation verification. With explicit `install-dir`, this identifies the checksum-verified installed release, including when `version: latest` was requested. |

Use the action step ID to consume the verified version without another release lookup:

```yaml
- uses: GoCodeAlone/setup-wfctl@v1
  id: wfctl
  with:
    version: latest
    install-dir: ${{ runner.temp }}/wfctl-bin
- name: Print verified Workflow version
  env:
    WORKFLOW_VERSION: ${{ steps.wfctl.outputs.version }}
  run: printf '%s\n' "$WORKFLOW_VERSION"
```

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
