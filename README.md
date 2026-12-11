# rollout-kit

[![CI](https://github.com/iwang-1/rollout-kit/actions/workflows/ci.yml/badge.svg)](https://github.com/iwang-1/rollout-kit/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

A reusable Terraform module for a queue-worker stack, Terragrunt dev/staging environments, and a Python replica-ratio canary controller for Kubernetes. It runs against LocalStack and kind. It has never been deployed to real AWS.

## What's inside

- **Terraform module (`modules/queue_worker`)** - SQS work queue with a dead-letter queue and redrive policy, DynamoDB state table with point-in-time recovery, versioned S3 bucket, and a worker IAM role. The role's policy has three statements (SQS, DynamoDB, S3), each scoped to one resource ARN, with no wildcard actions.
- **Terragrunt environments (`live/`)** - `dev` and `staging` share one `root.hcl` (generated provider, per-env local state) and differ only by inputs, for example `maxReceiveCount` 3 vs 5. `scripts/tg.sh` runs Terragrunt in a container pointed at LocalStack.
- **Canary controller (`rollout/canary.py`)** - stable and canary Deployments share one Service selector, so traffic splits by pod count. Steps are 25/50/100%. Stable is scaled down only after the canary is Ready. A health-gate callback runs at each step; any failure deletes the canary and restores stable. A canary left behind by a crashed run is deleted before a new rollout starts.
- **Tests** - canary unit tests against a fake Kubernetes client, an IAM policy check, and integration tests on kind and LocalStack (below).

## Run the tests

No Docker needed for the unit tests:

```sh
pip install kubernetes pytest
pytest -s tests/test_canary.py tests/test_iam_policy.py    # 14 tests; -s prints the rollout timelines
```

- `tests/test_canary.py` (9 tests): step order and replica splits (4 replicas gives canary/stable 1/3, 2/2, 4/0), stable shrinks only after the canary is Ready (the fake asserts this on every scale-down), a gate failure at each of 25/50/100% rolls back and restores stable at 4 replicas on the old image, a canary that never becomes Ready rolls back without touching stable, a stable Deployment that fails after promotion goes back to the old image, a controller error rolls back and re-raises, and re-runs after a rollback, after a stale canary and after a promotion behave the same.
- `tests/test_iam_policy.py` (5 tests): parses the worker policy in `main.tf`, asserts no wildcard action or resource, asserts only `sqs`, `dynamodb` and `s3` are granted, and checks that the checker flags wildcards.

Timeline of a successful rollout, as printed by the tests (4 replicas):

```
create web-canary image=web:2 replicas=0
scale web-canary -> 1     scale web -> 3
scale web-canary -> 2     scale web -> 2
scale web-canary -> 4     scale web -> 0
patch web replicas=4 image=web:2
delete web-canary
```

Timeline when the health gate fails at 50%:

```
create web-canary image=web:2 replicas=0
scale web-canary -> 1     scale web -> 3
scale web-canary -> 2     scale web -> 2
delete web-canary
scale web -> 4
```

Integration tests (need Docker, LocalStack and a kind cluster named `rk`):

```sh
docker run -d -p 4566:4566 localstack/localstack:3.8
kind create cluster --name rk
pip install boto3 && pytest tests/test_rollout.py tests/test_infra.py
```

`test_rollout.py` promotes a good nginx image through the splits above, rolls back an image that never becomes Ready, and rolls back on a failing gate at 50%. `test_infra.py` applies both environments to LocalStack, reads the resources back with boto3 (redrive policy, table keys, no wildcard IAM actions) and checks a second `plan` is empty.

## CI

GitHub Actions runs three jobs on each push: `unit` (the 14 tests above), `terraform` (`terraform fmt -check`, `terraform validate` on the module, and `terragrunt run-all validate` on both environments; no backend and no AWS credentials) and `integration` (the kind and LocalStack tests, 6 tests).

## Scope and limits
Local only: LocalStack (not real AWS), a single-node kind cluster, local Terraform state, and no real AWS credentials used anywhere. The module was never applied to a real account, so IAM, SQS and S3 behavior on AWS itself is untested. The canary unit tests use a fake client with a simple Ready model, not real pods. "Traffic split" is by pod count behind one Service, not a mesh or weighted routing, and the health gate is a caller-supplied function with no metrics integration. No production deployment, no on-call history.
