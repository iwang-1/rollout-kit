"""Applies the Terragrunt stack to LocalStack (scripts/tg.sh run-all apply) and checks real resources via boto3."""
import json, subprocess, boto3, pytest

EP = dict(endpoint_url="http://localhost:4566", region_name="us-east-1", aws_access_key_id="test", aws_secret_access_key="test")


@pytest.fixture(scope="module", autouse=True)
def applied():
    r = subprocess.run(["scripts/tg.sh", "run-all", "apply"], capture_output=True, text=True)
    assert r.returncode == 0, (r.stdout + r.stderr)[-2500:]


@pytest.mark.parametrize("env,max_rx", [("dev", 3), ("staging", 5)])
def test_environment_resources(env, max_rx):
    sqs, ddb, iam = (boto3.client(s, **EP) for s in ("sqs", "dynamodb", "iam"))
    url = sqs.get_queue_url(QueueName=f"orders-{env}-work")["QueueUrl"]
    attrs = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["RedrivePolicy"])["Attributes"]
    rp = json.loads(attrs["RedrivePolicy"])
    assert rp["maxReceiveCount"] == max_rx and rp["deadLetterTargetArn"].endswith(f"orders-{env}-dlq")
    assert ddb.describe_table(TableName=f"orders-{env}-state")["Table"]["KeySchema"] == [
        {"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}]
    pol = iam.get_role_policy(RoleName=f"orders-{env}-worker", PolicyName=iam.list_role_policies(RoleName=f"orders-{env}-worker")["PolicyNames"][0])
    actions = {a for st in pol["PolicyDocument"]["Statement"] for a in (st["Action"] if isinstance(st["Action"], list) else [st["Action"]])}
    assert "sqs:DeleteMessage" in actions and not any(a.endswith(":*") for a in actions)   # no wildcard grants


def test_second_apply_is_a_noop():
    r = subprocess.run(["scripts/tg.sh", "run-all", "plan", "-detailed-exitcode"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-600:]            # exit 2 would mean drift/changes
