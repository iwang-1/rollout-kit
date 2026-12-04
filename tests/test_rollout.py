import time, uuid, pytest
from kubernetes import client, config

from rollout.canary import rollout

NS = "default"


@pytest.fixture(scope="module")
def apps():
    config.load_kube_config(context="kind-rk")
    return client.AppsV1Api()


def make_stable(apps, name, replicas=4):
    d = client.V1Deployment(
        metadata=client.V1ObjectMeta(name=name), spec=client.V1DeploymentSpec(
            replicas=replicas, selector=client.V1LabelSelector(match_labels={"app": name}),
            template=client.V1PodTemplateSpec(metadata=client.V1ObjectMeta(labels={"app": name}),
                spec=client.V1PodSpec(containers=[client.V1Container(name="web", image="nginx:1.27-alpine",
                    image_pull_policy="IfNotPresent",
                    readiness_probe=client.V1Probe(http_get=client.V1HTTPGetAction(path="/", port=80), period_seconds=1))]))))
    apps.create_namespaced_deployment(NS, d)
    for _ in range(90):
        if (apps.read_namespaced_deployment(name, NS).status.ready_replicas or 0) == replicas:
            return
        time.sleep(1)
    raise RuntimeError("stable never ready")


def cleanup(apps, name):
    for n in (name, name + "-canary"):
        try: apps.delete_namespaced_deployment(n, NS)
        except client.ApiException: pass


def test_good_release_promotes_in_steps(apps):
    name = "web-" + uuid.uuid4().hex[:6]
    try:
        make_stable(apps, name)
        seen = []
        out = rollout(apps, NS, name, "nginx:1.27.2-alpine", gate=lambda: seen.append(
            (apps.read_namespaced_deployment(name + "-canary", NS).spec.replicas,
             apps.read_namespaced_deployment(name, NS).spec.replicas)) or True, step_timeout=90)
        assert out["status"] == "promoted"
        assert seen == [(1, 3), (2, 2), (4, 0)]            # 25% / 50% / 100% of 4 replicas
        d = apps.read_namespaced_deployment(name, NS)
        assert d.spec.template.spec.containers[0].image == "nginx:1.27.2-alpine" and d.spec.replicas == 4
        with pytest.raises(client.ApiException):            # canary retired
            apps.read_namespaced_deployment(name + "-canary", NS)
    finally:
        cleanup(apps, name)


def test_unready_canary_rolls_back_and_keeps_stable_serving(apps):
    name = "web-" + uuid.uuid4().hex[:6]
    try:
        make_stable(apps, name)
        out = rollout(apps, NS, name, "nginx:does-not-exist-9.9", step_timeout=12)
        assert out["status"] == "rolled_back" and "not ready at 25%" in out["reason"]
        d = apps.read_namespaced_deployment(name, NS)
        assert d.spec.replicas == 4 and d.spec.template.spec.containers[0].image == "nginx:1.27-alpine"
        assert d.status.ready_replicas == 4
    finally:
        cleanup(apps, name)


def test_failing_health_gate_rolls_back_midway(apps):
    name = "web-" + uuid.uuid4().hex[:6]
    try:
        make_stable(apps, name)
        calls = []
        def gate():
            calls.append(1)
            return len(calls) < 2                           # passes at 25%, fails at 50%
        out = rollout(apps, NS, name, "nginx:1.27.2-alpine", gate=gate, step_timeout=90)
        assert out == {"status": "rolled_back", "reason": "health gate failed at 50%", "reached": 50}
        assert apps.read_namespaced_deployment(name, NS).spec.replicas == 4
    finally:
        cleanup(apps, name)
