"""Unit tests for rollout/canary.py against an in-memory fake of the Kubernetes AppsV1 API. No cluster needed.

Run with `pytest -s tests/test_canary.py` to see the event timelines."""
import copy

import pytest
from kubernetes import client

from rollout import canary
from rollout.canary import rollout

NS, OLD, NEW, BAD = "default", "web:1", "web:2", "web:broken"


class FakeApps:
    """Deployments live in a dict. A deployment is Ready when its image is not in `bad`; `delay` reads of
    status are reported not-ready first, to exercise the wait loop. `log` is the ordered event timeline."""

    def __init__(self, replicas=4, bad=(BAD,), delay=0):
        self.bad, self.delay, self.log, self.reads = set(bad), delay, [], {}
        self.d = {"web": client.V1Deployment(
            metadata=client.V1ObjectMeta(name="web"),
            spec=client.V1DeploymentSpec(
                replicas=replicas, selector=client.V1LabelSelector(match_labels={"app": "web"}),
                template=client.V1PodTemplateSpec(metadata=client.V1ObjectMeta(labels={"app": "web"}),
                    spec=client.V1PodSpec(containers=[client.V1Container(name="web", image=OLD)]))))}

    def _ready(self, d):
        return d.spec.replicas if d.spec.template.spec.containers[0].image not in self.bad else 0

    def read_namespaced_deployment(self, name, ns):
        if name not in self.d:
            raise client.ApiException(status=404)
        d = copy.deepcopy(self.d[name])
        n = self.reads[name] = self.reads.get(name, 0) + 1
        r = 0 if n <= self.delay and d.spec.replicas else self._ready(d)
        d.status = client.V1DeploymentStatus(ready_replicas=r, updated_replicas=r)
        return d

    def create_namespaced_deployment(self, ns, body):
        name = body.metadata.name
        if name in self.d:
            raise client.ApiException(status=409)
        self.d[name] = copy.deepcopy(body)
        self.log.append(f"create {name} image={body.spec.template.spec.containers[0].image} replicas={body.spec.replicas}")

    def delete_namespaced_deployment(self, name, ns):
        if name not in self.d:
            raise client.ApiException(status=404)
        del self.d[name]
        self.log.append(f"delete {name}")

    def patch_namespaced_deployment_scale(self, name, ns, body):
        n = body["spec"]["replicas"]
        if name == "web" and "web-canary" in self.d:      # record whether the canary was Ready when stable shrank
            c = self.d["web-canary"]
            assert self._ready(c) >= c.spec.replicas, "stable scaled before canary was Ready"
        self.d[name].spec.replicas = n
        self.log.append(f"scale {name} -> {n}")

    def patch_namespaced_deployment(self, name, ns, body):
        sp = body["spec"]
        if "replicas" in sp:
            self.d[name].spec.replicas = sp["replicas"]
        if "template" in sp:
            self.d[name].spec.template.spec.containers[0].image = sp["template"]["spec"]["containers"][0]["image"]
        self.log.append(f"patch {name} " + " ".join(f"{k}={v}" for k, v in (("replicas", sp.get("replicas")),
            ("image", sp.get("template", {}).get("spec", {}).get("containers", [{}])[0].get("image"))) if v))

    def stable(self):
        s = self.d["web"]
        return s.spec.replicas, s.spec.template.spec.containers[0].image


def show(title, f):
    print(f"\n--- {title} ---")
    for i, e in enumerate(f.log, 1):
        print(f"{i:2}. {e}")


def test_successful_rollout_step_order_and_timeline():
    f, gates = FakeApps(), []
    out = rollout(f, NS, "web", NEW, gate=lambda: gates.append((f.d["web-canary"].spec.replicas, f.d["web"].spec.replicas)) or True)
    show("successful rollout, 4 replicas", f)
    assert out == {"status": "promoted", "reason": "all steps passed", "reached": 100}
    assert gates == [(1, 3), (2, 2), (4, 0)]                       # 25 / 50 / 100 %
    assert f.log == ["create web-canary image=web:2 replicas=0",
                     "scale web-canary -> 1", "scale web -> 3",
                     "scale web-canary -> 2", "scale web -> 2",
                     "scale web-canary -> 4", "scale web -> 0",
                     "patch web replicas=4 image=web:2", "delete web-canary"]
    assert f.stable() == (4, NEW) and "web-canary" not in f.d


def test_stable_only_shrinks_after_canary_ready(monkeypatch):
    t = [0.0]
    monkeypatch.setattr(canary.time, "time", lambda: t[0])
    monkeypatch.setattr(canary.time, "sleep", lambda s: t.__setitem__(0, t[0] + s))
    f = FakeApps(delay=3)                                           # canary reports not-ready for its first 3 reads
    assert rollout(f, NS, "web", NEW)["status"] == "promoted"       # FakeApps asserts on every stable scale-down
    assert f.reads["web-canary"] >= 4 and t[0] >= 3                 # the controller waited


@pytest.mark.parametrize("fail_at,reached", [(25, 25), (50, 50), (100, 100)])
def test_gate_failure_at_each_step_rolls_back_and_restores_stable(fail_at, reached):
    f = FakeApps()
    fail_replicas = {25: 1, 50: 2, 100: 4}[fail_at]
    out = rollout(f, NS, "web", NEW, gate=lambda: f.d["web-canary"].spec.replicas != fail_replicas)
    show(f"gate fails at {fail_at}%", f)
    assert out == {"status": "rolled_back", "reason": f"health gate failed at {fail_at}%", "reached": reached}
    assert f.stable() == (4, OLD) and "web-canary" not in f.d
    assert f.log[-2:] == ["delete web-canary", "scale web -> 4"]


def test_canary_never_ready_rolls_back_without_touching_stable():
    f = FakeApps()
    out = rollout(f, NS, "web", BAD, step_timeout=0)
    show("canary image never Ready", f)
    assert out == {"status": "rolled_back", "reason": "canary not ready at 25%", "reached": 0}
    assert f.stable() == (4, OLD) and "web-canary" not in f.d
    assert "scale web -> 3" not in f.log


def test_stable_not_ready_after_promote_restores_old_image():
    f = FakeApps(bad=())
    orig = f.patch_namespaced_deployment
    def patch(name, ns, body):                                      # make the promoted image unhealthy on stable only
        orig(name, ns, body)
        if name == "web" and "template" in body["spec"] and body["spec"]["template"]["spec"]["containers"][0]["image"] == NEW:
            f.bad.add(NEW)
    f.patch_namespaced_deployment = patch
    out = rollout(f, NS, "web", NEW, step_timeout=0)
    assert out["status"] == "rolled_back" and f.stable() == (4, OLD) and "web-canary" not in f.d


def test_controller_error_rolls_back_and_reraises():
    f = FakeApps()
    def gate():
        raise RuntimeError("metrics down")
    with pytest.raises(RuntimeError):
        rollout(f, NS, "web", NEW, gate=gate)
    assert f.stable() == (4, OLD) and "web-canary" not in f.d


def test_rerun_is_idempotent():
    f = FakeApps()
    assert rollout(f, NS, "web", NEW, gate=lambda: False)["status"] == "rolled_back"
    state = f.stable()
    assert rollout(f, NS, "web", NEW, gate=lambda: False)["status"] == "rolled_back"   # re-run after rollback
    assert f.stable() == state == (4, OLD)
    f.create_namespaced_deployment(NS, canary._canary_spec(copy.deepcopy(f.d["web"]), "web-canary", NEW))   # stale canary from a crashed run
    assert rollout(f, NS, "web", NEW)["status"] == "promoted"
    assert rollout(f, NS, "web", NEW)["status"] == "promoted"                           # re-run after promote
    assert f.stable() == (4, NEW) and "web-canary" not in f.d
