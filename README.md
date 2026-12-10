# rollout-kit

[![CI](https://github.com/iwang-1/rollout-kit/actions/workflows/ci.yml/badge.svg)](https://github.com/iwang-1/rollout-kit/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

Infrastructure-as-code and release tooling, exercised locally (LocalStack for AWS, kind for Kubernetes).

## What's inside

- **`modules/queue_worker`** - reusable Terraform module: SQS work queue with dead-letter redrive, DynamoDB state table (PITR), versioned S3 bucket, and a least-privilege worker IAM role (no wildcard actions).
- **`live/`** - Terragrunt environments (`dev`, `staging`) sharing one `root.hcl` (generated provider + per-env local state); environments differ only by inputs (e.g. `maxReceiveCount` 3 vs 5). `scripts/tg.sh` runs Terragrunt in a container.
- **`rollout/canary.py`** - replica-ratio canary controller (Python, Kubernetes client). Steps 25/50/100%; scales stable down only after the canary is Ready; a health-gate callback is checked at each step; any failure deletes the canary and restores stable. Promotion rolls the stable Deployment to the new image, then retires the canary.
- **CI** - `terraform fmt` + `validate` workflow.

## Tests (`pytest`)
- `test_infra.py`: applies both environments to LocalStack, checks real resources with boto3 (redrive policy, table keys, no wildcard IAM actions) and that a second `plan` reports no changes.
- `test_rollout.py` on a kind cluster: good release promotes through 4→(1,3)/(2,2)/(4,0) canary/stable splits; an image that never becomes Ready rolls back with stable still serving; a failing health gate at 50% rolls back.

```sh
docker run -d -p 4566:4566 localstack/localstack:3.8
kind create cluster --name rk
python -m venv .venv && .venv/bin/pip install kubernetes pytest boto3 && .venv/bin/pytest
```

## Scope and limits
Local only: LocalStack (not real AWS), a single-node kind cluster, local Terraform state. "Traffic split" is by pod count behind one Service, not a mesh or weighted routing, and the health gate is a caller-supplied function (no metrics integration shipped). No Azure, no production deployment, no on-call history.
