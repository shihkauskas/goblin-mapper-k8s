# 🧌 Goblin Mapper K8S

Lightweight, zero-footprint Kubernetes topology mapper. Visualizes your cluster's logical structure as an interactive cyberpunk graph — no sidecars, no DaemonSets, no CNI changes.


## ✨ Features

- **Interactive topology graph** — Ingress → Service → Workload, with pan/zoom/drag
- **Namespace dependency tree** — drill into any namespace to see full hierarchy
- **Resource browser** — navigate by type (Pods, Services, Deployments, PVCs, etc.) across the whole cluster
- **YAML inspector** — click any resource to see its description + full manifest with syntax highlighting
- **Zero footprint** — runs as a single container, reads kubeconfig, never writes to the cluster
- **Works with any CNI** — Flannel, Calico, Cilium, whatever. We map declarative relationships, not packet flows
- **Fully offline** — no CDN, no external calls, air-gap friendly

## 🚀 Quick Start

```bash
git clone https://github.com/shihkauskas/goblin-mapper-k8s.git
cd goblin-mapper-k8s

# Get the font (JetBrains Mono Nerd)
mkdir -p fonts
curl -L -o fonts/JetBrainsMonoNerdFont-Regular.ttf \
  https://github.com/ryanoasis/nerd-fonts/raw/master/patched-fonts/JetBrainsMono/Ligatures/Regular/JetBrainsMonoNerdFont-Regular.ttf

docker build -t goblin-mapper-k8s .
docker run -d --name goblin-mapper-k8s \
  -p 8080:8080 \
  -v ~/.kube/config:/root/.kube/config:ro \
  goblin-mapper-k8s
  
🛡️ RBAC
Read-only. Minimum permissions:
- apiGroups: [""]
  resources: ["namespaces","pods","services","configmaps","secrets","persistentvolumeclaims"]
  verbs: ["get","list"]
- apiGroups: ["apps"]
  resources: ["deployments","statefulsets","daemonsets"]
  verbs: ["get","list"]
- apiGroups: ["networking.k8s.io"]
  resources: ["ingresses"]
  verbs: ["get","list"]

