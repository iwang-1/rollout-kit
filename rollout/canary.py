"""Replica-ratio canary controller. Stable and canary Deployments share a Service selector, so traffic splits by pod count."""
import math, time
from kubernetes import client

APP = "app"


def _wait(cond, timeout, poll=1.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(poll)
    return False


def _ready(apps, ns, name, want):
    d = apps.read_namespaced_deployment(name, ns)
    return (d.status.ready_replicas or 0) >= want and (d.status.updated_replicas or 0) >= want if want else True


def _canary_spec(stable, canary_name, image):
    c = client.V1Deployment(api_version="apps/v1", kind="Deployment",
                            metadata=client.V1ObjectMeta(name=canary_name, labels={APP: stable.spec.selector.match_labels[APP], "track": "canary"}),
                            spec=stable.spec)
    c.spec.replicas = 0
    c.spec.selector = client.V1LabelSelector(match_labels={APP: stable.spec.selector.match_labels[APP], "track": "canary"})
    c.spec.template.metadata.labels = {APP: stable.spec.selector.match_labels[APP], "track": "canary"}
    c.spec.template.spec.containers[0].image = image
    c.spec.template.spec.containers[0].image_pull_policy = "IfNotPresent"
    return c


def rollout(apps, ns, name, image, steps=(25, 50, 100), gate=lambda: True, step_timeout=60, total=None):
    """Returns {"status": "promoted"|"rolled_back", "reason": str, "reached": pct}. Stable is always restored on failure."""
    stable = apps.read_namespaced_deployment(name, ns)
    total = total or stable.spec.replicas
    canary_name, old_image = name + "-canary", stable.spec.template.spec.containers[0].image
    try:                                            # a canary left by a crashed run would make create fail with 409
        apps.delete_namespaced_deployment(canary_name, ns)
    except client.ApiException as e:
        if e.status != 404:
            raise
    apps.create_namespaced_deployment(ns, _canary_spec(stable, canary_name, image))
    reached = 0

    def rollback(reason):
        apps.delete_namespaced_deployment(canary_name, ns)
        apps.patch_namespaced_deployment_scale(name, ns, {"spec": {"replicas": total}})
        return {"status": "rolled_back", "reason": reason, "reached": reached}

    try:
        for pct in steps:
            c = math.ceil(total * pct / 100)
            s = max(total - c, 0) if pct < 100 else 0
            apps.patch_namespaced_deployment_scale(canary_name, ns, {"spec": {"replicas": c}})
            if not _wait(lambda: _ready(apps, ns, canary_name, c), step_timeout):   # scale stable down only after canary is ready
                return rollback(f"canary not ready at {pct}%")
            apps.patch_namespaced_deployment_scale(name, ns, {"spec": {"replicas": s}})
            reached = pct
            if not gate():
                return rollback(f"health gate failed at {pct}%")
        # promote: roll the stable deployment to the new image, then retire the canary
        apps.patch_namespaced_deployment(name, ns, {"spec": {"replicas": total, "template": {"spec": {"containers": [
            {"name": stable.spec.template.spec.containers[0].name, "image": image}]}}}})
        if not _wait(lambda: _ready(apps, ns, name, total), step_timeout * 2):
            apps.patch_namespaced_deployment(name, ns, {"spec": {"template": {"spec": {"containers": [
                {"name": stable.spec.template.spec.containers[0].name, "image": old_image}]}}}})
            return rollback("stable did not become ready after promote")
        apps.delete_namespaced_deployment(canary_name, ns)
        return {"status": "promoted", "reason": "all steps passed", "reached": 100}
    except Exception:
        rollback("controller error")
        raise
