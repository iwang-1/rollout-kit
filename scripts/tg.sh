#!/usr/bin/env bash
# Run terragrunt in a container against LocalStack: scripts/tg.sh run-all apply
set -euo pipefail
cd "$(dirname "$0")/.."
docker run --rm -v "$PWD":/repo -w /repo/live --add-host host.docker.internal:host-gateway \
  -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0="*" -e TERRAGRUNT_NON_INTERACTIVE=true -e TF_IN_AUTOMATION=1 alpine/terragrunt:1.9.8 terragrunt "$@"
