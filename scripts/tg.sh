#!/usr/bin/env bash
# Run terragrunt in a container against LocalStack: scripts/tg.sh run-all apply
set -euo pipefail
cd "$(dirname "$0")/.."
docker run --rm -v "$PWD":/repo -w /repo/live --add-host host.docker.internal:host-gateway \
  -e TERRAGRUNT_NON_INTERACTIVE=true -e TF_IN_AUTOMATION=1 alpine/terragrunt:1.9.8 terragrunt "$@"
