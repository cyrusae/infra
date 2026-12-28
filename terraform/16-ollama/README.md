# ollama

> **Not running (checked Dec 28, 2026).** The namespace, Service and Ingress exist, but there's no Ollama pod, and its volume was never created. Before applying: the GPU has to be available to pods (`../07-nvidia-gpu/README.md`, "Node label"), or the pod stays Pending.

Deploys Ollama local LLM inference server on Babbage (GTX 1080), pinned to the GPU node.

**Apply order:** Layer 5, step 4.5. After `../07-nvidia-gpu/` (Layer 3).  
**Storage:** `local-path` (on Babbage's data disk, once `infrastructure/local-path` is live) for model weights — models are re-pullable.

---

## Architecture

```
ollama (Deployment)
  └── ollama/ollama (tag pinned in variables.tf)
  └── RuntimeClass: nvidia  (from 07-nvidia-gpu)
  └── nodeAffinity: kubernetes.io/hostname = babbage
  └── GPU resource request: nvidia.com/gpu = 1
  └── PVC: ollama-models (local-path, 50Gi)

Service: ollama (ClusterIP, port 11434)
  └── http://ollama.ollama.svc.cluster.local:11434

Ingress: ollama.dawnfire.casa (optional, var.expose_ingress, off by default)
```

---

## First Deploy

```bash
terraform init -backend-config=../backend.hcl   # first time in a fresh clone; copy ../backend.hcl.example
terraform plan
terraform apply

# After apply, pull an embedding model:
kubectl exec -n ollama deploy/ollama -- ollama pull nomic-embed-text

# Verify:
kubectl exec -n ollama deploy/ollama -- ollama list
```

---

## Embedding model

This module was set up to serve Letta, an agent server that isn't in this repo. Its archival memory needs an embedding model:

```bash
kubectl exec -n ollama deploy/ollama -- ollama pull nomic-embed-text
```

`nomic-embed-text` is the recommended choice:
- **274MB** — tiny, fits entirely in VRAM alongside a chat model
- **768 dimensions** — enough for good semantic recall
- **OpenAI-compatible** via Ollama's `/api/embeddings` endpoint
- No API cost, no data leaving the cluster

If you need higher-quality embeddings at larger size: `mxbai-embed-large` (670MB, 1024 dims).

---

## Chat models for the GTX 1080 (8GB VRAM)

Models that fit in VRAM (fast inference):

| Model | VRAM | Notes |
|---|---|---|
| `phi3:mini` | ~2.2GB | Tiny and fast, good at tool use |
| `mistral:7b-instruct` | ~4.1GB | Good general-purpose |
| `llama3.1:8b` | ~4.7GB | Strong reasoning |
| `deepseek-r1:7b` | ~4.7GB | Good for code/analysis |
| `nomic-embed-text` | ~0.3GB | Embedding only |

Models that exceed VRAM (CPU offload, slow):

| Model | Size | Notes |
|---|---|---|
| `llama3.1:70b-q2_K` | ~25GB | Possible but ~10x slower |

**Practical recommendation:** Run `nomic-embed-text` (always) + one 7B chat model. The 1080 can handle one chat model + the embedding model in VRAM simultaneously.

---

## Pulling models

```bash
# Pull a model:
kubectl exec -n ollama deploy/ollama -- ollama pull <model>

# List pulled models:
kubectl exec -n ollama deploy/ollama -- ollama list

# Remove a model:
kubectl exec -n ollama deploy/ollama -- ollama rm <model>

# Check GPU utilization during inference:
nvidia-smi dmon   # on Babbage
```

---

## Security note on the Ingress

Ollama has **no built-in authentication**. The Ingress exposes the full API including model pull/delete operations. `expose_ingress = true` is convenient but means anyone who can reach `ollama.dawnfire.casa` can pull models and saturate Babbage's disk.

That's why it's off by default. If you turn it on, put a login in front, such as a Traefik BasicAuth middleware (you'd create one named `ollama-auth` in the `ollama` namespace first):

```hcl
# In main.tf annotations:
"traefik.ingress.kubernetes.io/router.middlewares" = "ollama-ollama-auth@kubernetescrd"   # <namespace>-<name>
```

---

## Connecting from development machines

Via kubectl port-forward (no Ingress needed):
```bash
kubectl port-forward -n ollama svc/ollama 11434:11434
# Then: curl http://localhost:11434/api/tags
```

Via Ingress (if `expose_ingress = true`):
```bash
curl https://ollama.dawnfire.casa/api/tags
```

Via Tailscale (any node in the tailnet can reach the ClusterIP after port-forwarding, or expose on a node port):
```bash
# On Babbage directly (Ollama ClusterIP is accessible from the node):
curl http://10.43.x.x:11434/api/tags  # use actual ClusterIP
```

---

## Variables

| Variable | Default | Description |
|---|---|---|
| `namespace` | `ollama` | Kubernetes namespace |
| `hostname` | `ollama.dawnfire.casa` | Ingress hostname (only used if `expose_ingress = true`) |
| `expose_ingress` | `false` | Create Traefik Ingress |
| `cert_issuer` | `letsencrypt-prod` | TLS issuer |
| `gpu_node_hostname` | `babbage` | Node to pin Ollama to |
| `model_storage_class` | `local-path` | PVC storage class |
| `model_storage_size` | `50Gi` | PVC size for model weights |
| `ollama_image` | `ollama/ollama:0.40.21` | Ollama image and tag |
| `kubeconfig_path` | `~/.kube/config` | Path to kubeconfig |
| `kubeconfig_context` | `""` | kubeconfig context (empty = current) |
