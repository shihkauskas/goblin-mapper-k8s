# app.py
import os
import logging

from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from kubernetes import client, config
from kubernetes.config.config_exception import ConfigException
import yaml as pyyaml

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="Goblin Mapper K8S")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.mount("/static", StaticFiles(directory="static"), name="static")


def load_k8s_config():
    """Загружает конфиг K8s один раз при старте приложения."""
    # 1. in-cluster (если работаем в поде)
    try:
        config.load_incluster_config()
        logger.info("Using in-cluster configuration")
        return
    except ConfigException:
        pass

    # 2. KUBECONFIG (поддерживаем список путей через os.pathsep, как kubectl)
    kubeconfig_env = os.environ.get("KUBECONFIG")
    if kubeconfig_env:
        paths = [p for p in kubeconfig_env.split(os.pathsep) if os.path.exists(p)]
        if not paths:
            raise FileNotFoundError(
                f"KUBECONFIG={kubeconfig_env!r} — файл(ы) не найдены внутри контейнера"
            )
        logger.info(f"Loading kubeconfig from KUBECONFIG: {paths}")
        config.load_kube_config(config_file=paths[0])
        return

    # 3. дефолтный путь ~/.kube/config
    default_path = os.path.expanduser("~/.kube/config")
    if not os.path.exists(default_path):
        raise FileNotFoundError(
            f"Kubeconfig не найден ни в KUBECONFIG, ни в {default_path}"
        )
    logger.info(f"Loading kubeconfig from default location: {default_path}")
    config.load_kube_config(config_file=default_path)


@app.on_event("startup")
def _startup():
    load_k8s_config()


@app.get("/", response_class=HTMLResponse)
def read_root():
    with open("index.html", "r", encoding="utf-8") as f:
        return f.read()


@app.get("/api/namespaces")
def get_namespaces():
    try:
        core = client.CoreV1Api()
        ns_list = core.list_namespace().items
        pods = core.list_pod_for_all_namespaces().items
        pod_count = {}
        for p in pods:
            pod_count[p.metadata.namespace] = pod_count.get(p.metadata.namespace, 0) + 1
        result = []
        for ns in ns_list:
            result.append({
                "name": ns.metadata.name,
                "phase": ns.status.phase if ns.status else "Unknown",
                "pods": pod_count.get(ns.metadata.name, 0),
            })
        logger.info(f"✅ Namespaces: {len(result)}")
        return {"namespaces": result}
    except Exception as e:
        logger.error(f"❌ K8s error: {e}")
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.get("/api/resources")
def get_resources(kind: str = Query(..., description="Resource kind")):
    """Список ресурсов заданного типа по всему кластеру. Грузится только по клику."""
    try:
        core = client.CoreV1Api()
        apps_v1 = client.AppsV1Api()
        net_v1 = client.NetworkingV1Api()

        kind_map = {
            "Namespace":     ("namespace", None, lambda: core.list_namespace().items),
            "Pod":           ("pod", core, lambda: core.list_pod_for_all_namespaces().items),
            "Service":       ("service", core, lambda: core.list_service_for_all_namespaces().items),
            "Ingress":       ("ingress", net_v1, lambda: net_v1.list_ingress_for_all_namespaces().items),
            "Deployment":    ("deployment", apps_v1, lambda: apps_v1.list_deployment_for_all_namespaces().items),
            "StatefulSet":   ("stateful_set", apps_v1, lambda: apps_v1.list_stateful_set_for_all_namespaces().items),
            "DaemonSet":     ("daemon_set", apps_v1, lambda: apps_v1.list_daemon_set_for_all_namespaces().items),
            "ConfigMap":     ("config_map", core, lambda: core.list_config_map_for_all_namespaces().items),
            "Secret":        ("secret", core, lambda: core.list_secret_for_all_namespaces().items),
            "PVC":           ("persistent_volume_claim", core, lambda: core.list_persistent_volume_claim_for_all_namespaces().items),
        }

        if kind not in kind_map:
            return JSONResponse(status_code=400, content={"error": f"Unknown kind: {kind}"})

        _, _, fetcher = kind_map[kind]
        items = fetcher()

        result = []
        for item in items:
            entry = {"name": item.metadata.name}
            # Namespace сам по себе не имеет namespace
            if hasattr(item.metadata, 'namespace') and item.metadata.namespace:
                entry["namespace"] = item.metadata.namespace
            else:
                entry["namespace"] = "-"
            # Доп. инфа для карточки
            if hasattr(item, 'status') and item.status:
                if getattr(item.status, 'phase', None):
                    entry["phase"] = item.status.phase
                if getattr(item.status, 'ready_replicas', None) is not None:
                    entry["ready"] = item.status.ready_replicas
                elif getattr(item.status, 'number_ready', None) is not None:
                    # DaemonSet
                    entry["ready"] = item.status.number_ready
                if getattr(item.status, 'replicas', None) is not None:
                    entry["replicas"] = item.status.replicas
                elif getattr(item.status, 'desired_number_scheduled', None) is not None:
                    # DaemonSet
                    entry["replicas"] = item.status.desired_number_scheduled
            if hasattr(item, 'spec') and item.spec:
                if getattr(item.spec, 'type', None):
                    entry["type"] = item.spec.type
            result.append(entry)

        logger.info(f"✅ Resources {kind}: {len(result)}")
        return {"kind": kind, "resources": result}
    except Exception as e:
        logger.error(f"❌ Resources error: {e}")
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.get("/api/tree")
def get_namespace_tree(ns: str = Query(...)):
    try:
        core = client.CoreV1Api()
        apps_v1 = client.AppsV1Api()
        net_v1 = client.NetworkingV1Api()
        ingresses = net_v1.list_namespaced_ingress(ns).items
        services = core.list_namespaced_service(ns).items
        deployments = apps_v1.list_namespaced_deployment(ns).items
        statefulsets = apps_v1.list_namespaced_stateful_set(ns).items
        daemonsets = apps_v1.list_namespaced_daemon_set(ns).items
        pods = core.list_namespaced_pod(ns).items

        workload_pods = {}
        workload_resources = {}
        for pod in pods:
            if pod.metadata.owner_references:
                for ref in pod.metadata.owner_references:
                    key = f"{ref.kind}/{ref.name}"
                    workload_pods.setdefault(key, []).append(pod.metadata.name)
                    wr = workload_resources.setdefault(key, {"configmaps": set(), "secrets": set(), "pvcs": set()})
                    if pod.spec.volumes:
                        for vol in pod.spec.volumes:
                            if vol.config_map: wr["configmaps"].add(vol.config_map.name)
                            if vol.secret: wr["secrets"].add(vol.secret.secret_name)
                            if vol.persistent_volume_claim: wr["pvcs"].add(vol.persistent_volume_claim.claim_name)

        tree = {"ingresses": [], "services": [], "workloads": []}
        for ing in ingresses:
            ing_data = {"name": ing.metadata.name, "hosts": []}
            if ing.spec.rules:
                for rule in ing.spec.rules:
                    host = rule.host or "*"
                    paths = []
                    if rule.http and rule.http.paths:
                        for path in rule.http.paths:
                            paths.append({"path": path.path, "service": path.backend.service.name})
                    ing_data["hosts"].append({"host": host, "paths": paths})
            tree["ingresses"].append(ing_data)

        for svc in services:
            svc_data = {"name": svc.metadata.name, "type": svc.spec.type,
                        "selector": svc.spec.selector or {}, "ports": []}
            if svc.spec.ports:
                for port in svc.spec.ports:
                    svc_data["ports"].append({"port": port.port, "target_port": port.target_port, "protocol": port.protocol})
            tree["services"].append(svc_data)

        all_workloads = []
        for d in deployments: all_workloads.append({"kind": "Deployment", "obj": d})
        for s in statefulsets: all_workloads.append({"kind": "StatefulSet", "obj": s})
        for ds in daemonsets: all_workloads.append({"kind": "DaemonSet", "obj": ds})

        for w in all_workloads:
            kind, obj = w["kind"], w["obj"]
            key = f"{kind}/{obj.metadata.name}"
            wr = workload_resources.get(key, {})

            # replicas и ready_replicas по-разному называются у разных kind
            replicas = None
            ready_replicas = None
            if obj.spec and hasattr(obj.spec, "replicas"):
                replicas = obj.spec.replicas
            if obj.status:
                if kind == "DaemonSet":
                    # у DaemonSet нет replicas/ready_replicas
                    replicas = getattr(obj.status, "desired_number_scheduled", None)
                    ready_replicas = getattr(obj.status, "number_ready", None)
                else:
                    ready_replicas = getattr(obj.status, "ready_replicas", None)

            tree["workloads"].append({
                "kind": kind,
                "name": obj.metadata.name,
                "replicas": replicas,
                "ready_replicas": ready_replicas,
                "pods": workload_pods.get(key, []),
                "configmaps": list(wr.get("configmaps", set())),
                "secrets": list(wr.get("secrets", set())),
                "pvcs": list(wr.get("pvcs", set())),
            })
        return {"namespace": ns, "tree": tree}
    except Exception as e:
        logger.error(f"❌ K8s error: {e}")
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.get("/api/namespace-graph")
def get_namespace_graph(ns: str = Query(...)):
    try:
        core = client.CoreV1Api()
        apps_v1 = client.AppsV1Api()
        net_v1 = client.NetworkingV1Api()

        ingresses = net_v1.list_namespaced_ingress(ns).items
        services = core.list_namespaced_service(ns).items
        deployments = apps_v1.list_namespaced_deployment(ns).items
        statefulsets = apps_v1.list_namespaced_stateful_set(ns).items
        daemonsets = apps_v1.list_namespaced_daemon_set(ns).items
        pods = core.list_namespaced_pod(ns).items
        configmaps = core.list_namespaced_config_map(ns).items
        secrets = core.list_namespaced_secret(ns).items
        pvcs = core.list_namespaced_persistent_volume_claim(ns).items

        service_names = {s.metadata.name for s in services}

        nodes, edges = [], []

        for i, ing in enumerate(ingresses):
            nodes.append({
                "id": f"ing_{ing.metadata.name}",
                "label": ing.metadata.name,
                "type": "ingress",
                "x": 100,
                "y": 80 + i * 130,
            })

        for i, svc in enumerate(services):
            nodes.append({
                "id": f"svc_{svc.metadata.name}",
                "label": svc.metadata.name,
                "type": "service",
                "x": 420,
                "y": 80 + i * 130,
            })

        all_workloads = []
        for d in deployments:
            all_workloads.append({"kind": "Deployment", "obj": d})
        for s in statefulsets:
            all_workloads.append({"kind": "StatefulSet", "obj": s})
        for ds in daemonsets:
            all_workloads.append({"kind": "DaemonSet", "obj": ds})

        for i, w in enumerate(all_workloads):
            kind, obj = w["kind"], w["obj"]
            nodes.append({
                "id": f"workload_{kind}_{obj.metadata.name}",
                "label": obj.metadata.name,
                "type": "workload",
                "kind": kind,
                "x": 740,
                "y": 80 + i * 130,
            })

        # Ingress -> Service
        for ing in ingresses:
            if not ing.spec or not ing.spec.rules:
                continue
            for rule in ing.spec.rules:
                if not rule.http or not rule.http.paths:
                    continue
                for path in rule.http.paths:
                    backend_svc = None
                    if getattr(path.backend, "service", None):
                        backend_svc = path.backend.service.name

                    # Если backend не Service или сервиса нет в неймспейсе — не рисуем ребро
                    if not backend_svc or backend_svc not in service_names:
                        continue

                    # "/" как label только засоряет граф
                    label = path.path if path.path and path.path != "/" else ""

                    edges.append({
                        "source": f"ing_{ing.metadata.name}",
                        "target": f"svc_{backend_svc}",
                        "label": label,
                    })

        # Service -> Workload по selector
        for svc in services:
            selector = svc.spec.selector or {}
            if not selector:
                continue
            for w in all_workloads:
                obj = w["obj"]
                if not obj.spec or not obj.spec.template or not obj.spec.template.metadata:
                    continue
                d_labels = obj.spec.template.metadata.labels or {}
                if all(d_labels.get(k) == v for k, v in selector.items()):
                    edges.append({
                        "source": f"svc_{svc.metadata.name}",
                        "target": f"workload_{w['kind']}_{obj.metadata.name}",
                        "label": "routes",
                    })

        stats = {
            "pods": len(pods),
            "services": len(services),
            "ingresses": len(ingresses),
            "deployments": len(deployments),
            "statefulsets": len(statefulsets),
            "daemonsets": len(daemonsets),
            "configmaps": len(configmaps),
            "secrets": len(secrets),
            "pvcs": len(pvcs),
        }
        return {"namespace": ns, "nodes": nodes, "edges": edges, "stats": stats}
    except Exception as e:
        logger.error(f"❌ K8s error: {e}")
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.get("/api/resource-details")
def get_resource_details(ns: str, kind: str, name: str):
    try:
        api_client = client.ApiClient()
        obj = None
        if kind == "Deployment": obj = client.AppsV1Api().read_namespaced_deployment(name, ns)
        elif kind == "StatefulSet": obj = client.AppsV1Api().read_namespaced_stateful_set(name, ns)
        elif kind == "DaemonSet": obj = client.AppsV1Api().read_namespaced_daemon_set(name, ns)
        elif kind == "Service": obj = client.CoreV1Api().read_namespaced_service(name, ns)
        elif kind == "Ingress": obj = client.NetworkingV1Api().read_namespaced_ingress(name, ns)
        elif kind == "Pod": obj = client.CoreV1Api().read_namespaced_pod(name, ns)
        elif kind == "ConfigMap": obj = client.CoreV1Api().read_namespaced_config_map(name, ns)
        elif kind == "Secret": obj = client.CoreV1Api().read_namespaced_secret(name, ns)
        elif kind == "PVC": obj = client.CoreV1Api().read_namespaced_persistent_volume_claim(name, ns)
        elif kind == "Namespace": obj = client.CoreV1Api().read_namespace(name)
        else: return JSONResponse(status_code=400, content={"error": f"Unknown kind: {kind}"})

        yaml_str = pyyaml.dump(api_client.sanitize_for_serialization(obj), default_flow_style=False, sort_keys=False)
        desc = {"kind": kind, "name": name, "namespace": ns}
        if obj.status:
            if getattr(obj.status, 'ready_replicas', None) is not None: desc['ready_replicas'] = obj.status.ready_replicas
            if getattr(obj.status, 'replicas', None) is not None: desc['replicas'] = obj.status.replicas
            if getattr(obj.status, 'phase', None): desc['phase'] = obj.status.phase
        if obj.spec:
            if getattr(obj.spec, 'type', None): desc['service_type'] = obj.spec.type
            if getattr(obj.spec, 'cluster_ip', None): desc['cluster_ip'] = obj.spec.cluster_ip
            if getattr(obj.spec, 'ports', None):
                desc['ports'] = ", ".join([f"{p.port}/{p.protocol}" for p in obj.spec.ports])
        return {"description": desc, "yaml": yaml_str}
    except Exception as e:
        logger.error(f"❌ Resource details error: {e}")
        return JSONResponse(status_code=500, content={"error": str(e)})