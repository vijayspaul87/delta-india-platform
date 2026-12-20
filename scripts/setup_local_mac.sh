#!/usr/bin/env bash
# Kept for old notes: the one setup script for a Mac or Linux machine is now scripts/bootstrap.sh
# (tools, .env with random local passwords, build and start everything). Same options.
exec bash "$(dirname "$0")/bootstrap.sh" "$@"
