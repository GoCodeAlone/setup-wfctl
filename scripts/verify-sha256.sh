# Source from action steps. Verify the selected release bytes without hashing a
# filename in the output (literal shell metacharacters remain ordinary data).
wfctl_release_sha256() {
  local expected_sha
  expected_sha="$(awk -v asset="$2" '$2 == asset {print $1}' "$1")" || return 1
  if [[ ! "$expected_sha" =~ ^[[:xdigit:]]{64}$ ]]; then
    printf '%s\n' '::error::checksums.txt must contain one SHA256 for the selected release asset' >&2
    return 1
  fi
  printf '%s\n' "$expected_sha" | tr '[:upper:]' '[:lower:]'
}

wfctl_verify_sha256() {
  local bin="$1" expected_sha="$2" diagnostic="$3" actual_sha
  if [[ ! "$expected_sha" =~ ^[0-9a-f]{64}$ ]] || [ ! -f "$bin" ] || [ ! -s "$bin" ] || [ -L "$bin" ]; then
    printf '%s\n' '::error::Verified wfctl requires a release SHA256 and nonempty regular file, not a symlink' >&2
    return 1
  fi
  if command -v sha256sum >/dev/null 2>&1; then
    actual_sha="$(sha256sum < "$bin" | awk '{print $1}')" || return 1
  else
    actual_sha="$(shasum -a 256 < "$bin" | awk '{print $1}')" || return 1
  fi
  if [ "$actual_sha" != "$expected_sha" ]; then
    printf '::error::%s: expected %s, got %s\n' "$diagnostic" "$expected_sha" "$actual_sha" >&2
    return 1
  fi
}

# An independently pinned digest must agree with the selected release/checksum
# receipt. No supplied pin retains the existing release-checksum contract.
wfctl_require_trusted_sha256() {
  local release_sha="$1" pin="$2"
  if [ -z "$pin" ]; then
    return 0
  fi
  if [[ ! "$pin" =~ ^[0-9a-f]{64}$ ]] || [ "$release_sha" != "$pin" ]; then
    printf '%s\n' '::error::Selected release checksum does not match trusted expected-sha256' >&2
    return 1
  fi
}
