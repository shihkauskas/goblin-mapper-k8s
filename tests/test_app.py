from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

import app as app_module
from app import app


@pytest.fixture
def client():
    # Без `with TestClient(app)` startup-событие не вызывается,
    # значит kubeconfig не грузится и тесты не зависят от кластера.
    return TestClient(app)


@pytest.fixture(autouse=True)
def _no_real_k8s_config(monkeypatch):
    from kubernetes.config.config_exception import ConfigException

    def _raise(*a, **k):
        raise ConfigException("no in-cluster config in tests")

    monkeypatch.setattr(app_module.config, "load_incluster_config", _raise)
    monkeypatch.setattr(app_module.config, "load_kube_config", lambda *a, **k: None)


def ns(name, phase="Active"):
    return SimpleNamespace(
        metadata=SimpleNamespace(name=name, namespace=None),
        status=SimpleNamespace(phase=phase),
    )


def pod(name, namespace, owner=None, volumes=None):
    return SimpleNamespace(
        metadata=SimpleNamespace(
            name=name,
            namespace=namespace,
            owner_references=owner or [],
        ),
        spec=SimpleNamespace(volumes=volumes or []),
    )


def make_daemonset(name, desired=3, ready=3):
    return SimpleNamespace(
        metadata=SimpleNamespace(name=name),
        spec=SimpleNamespace(),  # у DaemonSet нет spec.replicas
        status=SimpleNamespace(
            desired_number_scheduled=desired,
            number_ready=ready,
        ),
    )


def make_deployment(name, replicas=2, ready=2):
    return SimpleNamespace(
        metadata=SimpleNamespace(name=name),
        spec=SimpleNamespace(
            replicas=replicas,
            template=SimpleNamespace(metadata=SimpleNamespace(labels={"app": name})),
        ),
        status=SimpleNamespace(replicas=replicas, ready_replicas=ready),
    )


def test_root_returns_html(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "<html" in r.text.lower()


def test_namespaces(client):
    core = MagicMock()
    core.list_namespace.return_value.items = [ns("default"), ns("kube-system")]
    core.list_pod_for_all_namespaces.return_value.items = [
        pod("p1", "default"),
        pod("p2", "default"),
        pod("p3", "kube-system"),
    ]
    with patch.object(app_module.client, "CoreV1Api", return_value=core):
        r = client.get("/api/namespaces")
    assert r.status_code == 200
    names = {n["name"]: n for n in r.json()["namespaces"]}
    assert names["default"]["pods"] == 2
    assert names["kube-system"]["pods"] == 1


def test_resources_pod(client):
    core = MagicMock()
    core.list_pod_for_all_namespaces.return_value.items = [
        SimpleNamespace(
            metadata=SimpleNamespace(name="p1", namespace="default"),
            status=SimpleNamespace(phase="Running"),
            spec=SimpleNamespace(),
        )
    ]
    with patch.object(app_module.client, "CoreV1Api", return_value=core), \
         patch.object(app_module.client, "AppsV1Api", return_value=MagicMock()), \
         patch.object(app_module.client, "NetworkingV1Api", return_value=MagicMock()):
        r = client.get("/api/resources", params={"kind": "Pod"})
    assert r.status_code == 200
    assert r.json()["resources"] == [
        {"name": "p1", "namespace": "default", "phase": "Running"}
    ]


def test_resources_unknown_kind(client):
    with patch.object(app_module.client, "CoreV1Api", return_value=MagicMock()), \
         patch.object(app_module.client, "AppsV1Api", return_value=MagicMock()), \
         patch.object(app_module.client, "NetworkingV1Api", return_value=MagicMock()):
        r = client.get("/api/resources", params={"kind": "Bogus"})
    assert r.status_code == 400
    assert "Unknown kind" in r.json()["error"]


def test_tree_daemonset_and_deployment(client):
    core = MagicMock()
    apps = MagicMock()
    net = MagicMock()

    core.list_namespaced_pod.return_value.items = []
    core.list_namespaced_service.return_value.items = []
    net.list_namespaced_ingress.return_value.items = []
    apps.list_namespaced_deployment.return_value.items = [make_deployment("argocd-server", 2, 2)]
    apps.list_namespaced_stateful_set.return_value.items = []
    apps.list_namespaced_daemon_set.return_value.items = [make_daemonset("vmagent", 3, 3)]

    with patch.object(app_module.client, "CoreV1Api", return_value=core), \
         patch.object(app_module.client, "AppsV1Api", return_value=apps), \
         patch.object(app_module.client, "NetworkingV1Api", return_value=net):
        r = client.get("/api/tree", params={"ns": "victoria"})

    assert r.status_code == 200
    workloads = {w["name"]: w for w in r.json()["tree"]["workloads"]}

    ds = workloads["vmagent"]
    assert ds["kind"] == "DaemonSet"
    assert ds["replicas"] == 3
    assert ds["ready_replicas"] == 3

    dep = workloads["argocd-server"]
    assert dep["kind"] == "Deployment"
    assert dep["replicas"] == 2
    assert dep["ready_replicas"] == 2


def test_graph_skips_missing_service_and_slash_label(client):
    core = MagicMock()
    apps = MagicMock()
    net = MagicMock()

    ing_with_slash = SimpleNamespace(
        metadata=SimpleNamespace(name="argocd-server"),
        spec=SimpleNamespace(rules=[SimpleNamespace(
            host="argocd.example.com",
            http=SimpleNamespace(paths=[SimpleNamespace(
                path="/",
                backend=SimpleNamespace(service=SimpleNamespace(name="argocd-server")),
            )]),
        )]),
    )
    ing_missing = SimpleNamespace(
        metadata=SimpleNamespace(name="broken"),
        spec=SimpleNamespace(rules=[SimpleNamespace(
            host="x.example.com",
            http=SimpleNamespace(paths=[SimpleNamespace(
                path="/api",
                backend=SimpleNamespace(service=SimpleNamespace(name="nope")),
            )]),
        )]),
    )

    net.list_namespaced_ingress.return_value.items = [ing_with_slash, ing_missing]
    core.list_namespaced_service.return_value.items = [
        SimpleNamespace(
            metadata=SimpleNamespace(name="argocd-server"),
            spec=SimpleNamespace(type="ClusterIP", selector={"app": "argocd-server"}, ports=[]),
        )
    ]
    apps.list_namespaced_deployment.return_value.items = []
    apps.list_namespaced_stateful_set.return_value.items = []
    apps.list_namespaced_daemon_set.return_value.items = []
    core.list_namespaced_pod.return_value.items = []
    core.list_namespaced_config_map.return_value.items = []
    core.list_namespaced_secret.return_value.items = []
    core.list_namespaced_persistent_volume_claim.return_value.items = []

    with patch.object(app_module.client, "CoreV1Api", return_value=core), \
         patch.object(app_module.client, "AppsV1Api", return_value=apps), \
         patch.object(app_module.client, "NetworkingV1Api", return_value=net):
        r = client.get("/api/namespace-graph", params={"ns": "argocd"})

    assert r.status_code == 200
    edges = r.json()["edges"]

    # ребра к несуществующему сервису быть не должно
    assert all(e["target"] != "svc_nope" for e in edges)

    # ребро к существующему сервису есть, но label не "/"
    to_svc = [e for e in edges if e["target"] == "svc_argocd-server"]
    assert len(to_svc) == 1
    assert to_svc[0]["label"] == ""


def test_resource_details_service(client):
    core = MagicMock()
    core.read_namespaced_service.return_value = SimpleNamespace(
        metadata=SimpleNamespace(name="svc1", namespace="default"),
        spec=SimpleNamespace(
            type="ClusterIP",
            cluster_ip="10.0.0.1",
            ports=[SimpleNamespace(port=80, protocol="TCP")],
        ),
        status=None,
    )
    api_client = MagicMock()
    api_client.sanitize_for_serialization.return_value = {
        "kind": "Service",
        "metadata": {"name": "svc1"},
    }

    with patch.object(app_module.client, "ApiClient", return_value=api_client), \
         patch.object(app_module.client, "CoreV1Api", return_value=core):
        r = client.get(
            "/api/resource-details",
            params={"ns": "default", "kind": "Service", "name": "svc1"},
        )

    assert r.status_code == 200
    data = r.json()
    assert data["description"]["cluster_ip"] == "10.0.0.1"
    assert "yaml" in data


def test_load_k8s_config_uses_incluster(monkeypatch):
    calls = {}
    monkeypatch.setattr(
        app_module.config,
        "load_incluster_config",
        lambda: calls.setdefault("incluster", True),
    )
    app_module.load_k8s_config()
    assert calls.get("incluster") is True


def test_load_k8s_config_calls_load_kube_config(monkeypatch, tmp_path):
    from kubernetes.config.config_exception import ConfigException

    cfg = tmp_path / "config"
    cfg.write_text("apiVersion: v1\n")
    monkeypatch.setenv("KUBECONFIG", str(cfg))

    def _raise(*a, **k):
        raise ConfigException("no in-cluster config")

    loaded = {}

    def fake_load_kube_config(*args, **kwargs):
        loaded["called"] = True
        loaded["config_file"] = kwargs.get("config_file")

    monkeypatch.setattr(app_module.config, "load_incluster_config", _raise)
    monkeypatch.setattr(app_module.config, "load_kube_config", fake_load_kube_config)

    app_module.load_k8s_config()
    assert loaded.get("called") is True