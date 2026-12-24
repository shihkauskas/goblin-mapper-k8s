# 🧌 Goblin Mapper K8S

[![codecov](https://codecov.io/gh/shihkauskas/goblin-mapper-k8s/branch/main/graph/badge.svg)](https://codecov.io/gh/shihkauskas/goblin-mapper-k8s)
![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-ready-2496ED?logo=docker&logoColor=white)

Lightweight, zero-footprint Kubernetes topology mapper. Visualizes your cluster's logical structure as an interactive graph — no sidecars, no DaemonSets, no CNI changes.

![](img/resourses.png)

### ✨ Features

- **Interactive topology graph** — Ingress → Service → Workload, with pan/zoom/drag
- **Namespace dependency tree** — drill into any namespace to see full hierarchy
- **Resource browser** — navigate by type (Pods, Services, Deployments, PVCs, etc.) across the whole cluster
- **YAML inspector** — click any resource to see its description + full manifest with syntax highlighting
- **Zero footprint** — runs as a single container, reads kubeconfig, never writes to the cluster
- **Works with any CNI** — Flannel, Calico, Cilium, whatever. We map declarative relationships, not packet flows
- **Fully offline** — no CDN, no external calls, air-gap friendly

![](img/map.png)
![](img/description.png)

### 🚀 Quick Start

```bash
git clone https://github.com/shihkauskas/goblin-mapper-k8s.git
cd goblin-mapper-k8s

docker build -f Docker/Dockerfile -t goblin-mapper-k8s .

docker run --rm --name goblin-mapper-k8s \
  --network=host \
  -v ~/.kube:/root/.kube:ro \
  -e KUBECONFIG=/root/.kube/shturval-dev \
  goblin-mapper-k8s:v1
```

  
### 🛡️ RBAC
Read-only. Minimum permissions:
```yaml
- apiGroups: [""]
  resources: ["namespaces","pods","services","configmaps","secrets","persistentvolumeclaims"]
  verbs: ["get","list"]
- apiGroups: ["apps"]
  resources: ["deployments","statefulsets","daemonsets"]
  verbs: ["get","list"]
- apiGroups: ["networking.k8s.io"]
  resources: ["ingresses"]
  verbs: ["get","list"]
```
