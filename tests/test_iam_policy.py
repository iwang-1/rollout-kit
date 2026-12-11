"""Policy check on the worker IAM policy in modules/queue_worker/main.tf. Pure Python, no Terraform or AWS needed."""
import re
from pathlib import Path

import pytest

TF = (Path(__file__).parent.parent / "modules/queue_worker/main.tf").read_text()


def statements(tf, doc="worker"):
    """Return [(actions, resources)] for each statement of data.aws_iam_policy_document.<doc> (HCL, brace-matched)."""
    m = re.search(rf'data "aws_iam_policy_document" "{doc}" \{{', tf)
    i, depth = m.end(), 1
    while depth:
        depth += {"{": 1, "}": -1}.get(tf[i], 0)
        i += 1
    body = tf[m.end():i - 1]
    out = []
    for st in re.finditer(r"statement \{(.*?)\n  \}", body, re.S):
        get = lambda key: re.search(rf"{key}\s*=\s*\[(.*?)\]", st.group(1), re.S)
        out.append((re.findall(r'"([^"]+)"', get("actions").group(1)), re.findall(r'"([^"]+)"|(\S+?)[,\]]', get("resources").group(1))))
    return out


def violations(stmts):
    bad = []
    for actions, resources in stmts:
        bad += [f"wildcard action {a}" for a in actions if "*" in a]
        bad += [f"wildcard resource {r[0]}" for r in resources if r[0] == "*"]
    return bad


def test_worker_policy_has_no_wildcard_actions_or_resources():
    stmts = statements(TF)
    assert len(stmts) == 3                                  # sqs, dynamodb, s3
    assert violations(stmts) == []


def test_worker_policy_is_scoped_to_the_expected_services():
    services = {a.split(":")[0] for actions, _ in statements(TF) for a in actions}
    assert services == {"sqs", "dynamodb", "s3"}


@pytest.mark.parametrize("actions,resources", [(["s3:*"], [("a", "")]), (["*"], [("a", "")]), (["sqs:GetQueueAttributes"], [("*", "")])])
def test_checker_catches_wildcards(actions, resources):
    assert violations([(actions, resources)])
