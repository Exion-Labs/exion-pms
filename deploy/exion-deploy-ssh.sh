#!/usr/bin/env bash
# Forced-command SSH wrapper for Exion PMS deployments.
#
# Install on both staging and production as:
#   /usr/local/bin/exion-deploy-ssh (owner root:root, mode 0755)
#
# authorized_keys line for the deploy user:
#   command="/usr/local/bin/exion-deploy-ssh",no-port-forwarding,no-X11-forwarding,no-agent-forwarding,no-pty ssh-ed25519 AAAA...
#
# OpenSSH puts the remote command in $SSH_ORIGINAL_COMMAND and ignores normal
# CLI arguments. sudo clears $SSH_ORIGINAL_COMMAND under env_reset, so this
# non-sudo wrapper validates the input strictly and passes positional args.
set -euo pipefail

RAW="${SSH_ORIGINAL_COMMAND:-}"
if [[ ! "$RAW" =~ ^([0-9a-f]{40})\ (sha256:[0-9a-f]{64})$ ]]; then
  echo "error: invalid deploy command (expected: <40-hex-sha> <sha256:64-hex-digest>)" >&2
  exit 2
fi

SHA="${BASH_REMATCH[1]}"
DIGEST="${BASH_REMATCH[2]}"

exec sudo /usr/local/sbin/exion-deploy "$SHA" "$DIGEST"
