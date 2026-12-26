#!/usr/bin/env bash
# Only the GitHub runner-provided temporary directory and the fresh child
# created by this invocation. This is not isolation from a hostile same user.
wfctl_exact_uncached_directory() {
  local path="$1" physical
  case "$path" in /*) ;; *) return 1 ;; esac
  case "$path" in /|*$'\r'*|*$'\n'*) return 1 ;; esac
  [ -d "$path" ] && [ ! -L "$path" ] || return 1
  physical="$(cd -P -- "$path" && printf '%s.' "$PWD")" || return 1
  [ "${physical%.}" = "$path" ]
}

wfctl_uncached_identity() {
  local path="$1" identity
  wfctl_exact_uncached_directory "$path" || return 1
  case "$(uname -s)" in
    Linux) identity="$(stat -c '%d:%i' -- "$path")" || return 1 ;;
    Darwin) identity="$(stat -f '%d:%i' "$path")" || return 1 ;;
    *) return 1 ;;
  esac
  [[ "$identity" =~ ^[0-9]+:[0-9]+$ ]] || return 1
  printf '%s\n' "$identity"
}
