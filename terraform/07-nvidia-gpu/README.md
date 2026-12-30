# nvidia-gpu

Deploys NVIDIA GPU time-slicing support into the K3s cluster.

> **Checked Dec 28, 2026: applied, but no GPU is available to pods.** The device plugin only runs on nodes that carry a GPU label (see "Node label" below), and Babbage has none, so it has 0 pods. A pod that asks for `nvidia.com/gpu` would stay Pending.

## What This Does

- **Time-slicing ConfigMap** — tells the device plugin to expose N virtual GPUs per physical GPU
- **NVIDIA device plugin** (Helm) — advertises `nvidia.com/gpu` resources to the scheduler; a DaemonSet that runs only on nodes labelled as having an NVIDIA GPU
- **RuntimeClass `nvidia`** — workloads request this to get proper GPU container runtime injection

## Prerequisites

**Host-side (Ansible Layer 1):**

- `nvidia-container-toolkit` on all nodes (`roles/common`)
- A working NVIDIA driver on desktops (`roles/desktop`). Check with `nvidia-smi`.

k3s runs its own containerd and doesn't read `/etc/containerd/config.toml`. It looks for the NVIDIA runtime each time it starts and writes its own config, so **restart k3s after installing the toolkit**. Verify on Babbage:

```bash
sudo grep nvidia /var/lib/rancher/k3s/agent/etc/containerd/config.toml
```

If that prints nothing, k3s hasn't found the runtime and pods with `runtimeClassName: nvidia` won't start.

The device plugin asks for that runtime too (`runtimeClassName` in `main.tf`). Without it, it runs but finds no GPU to offer.

### Node label

The chart schedules the device plugin only on nodes with one of these labels: `nvidia.com/gpu.present=true`, or one of two that NVIDIA's feature-discovery tools add (`feature.node.kubernetes.io/pci-10de.present=true`, `feature.node.kubernetes.io/cpu-model.vendor_id=NVIDIA`). Nothing in this repo sets any of them. To turn the GPU on, once the driver works:

```bash
kubectl label node babbage nvidia.com/gpu.present=true
```

To keep it across a rebuild, put the label in `k3s_node_labels` in `ansible/inventory/host_vars/babbage.yml` instead.

**Cluster (apply before this module):**

- K3s running (Layer 2)
- Longhorn (Layer 3, first in sequence -- nvidia-gpu can be applied alongside other Layer 3 modules)

## Apply

```bash
cd terraform/07-nvidia-gpu
terraform init -backend-config=../backend.hcl   # first time in a fresh clone; copy ../backend.hcl.example
terraform apply  # uses default 8 slices

# Or explicitly set slice count:
TF_VAR_gpu_time_slices=4 terraform apply
```

## Verify

With the node labelled, check Babbage is advertising GPU resources:

```bash
kubectl describe node babbage | grep -A5 "nvidia.com/gpu"
# Capacity:    nvidia.com/gpu: 8    (or whatever var.gpu_time_slices is)
# Allocatable: nvidia.com/gpu: 8
```

Check the device plugin pod is running:

```bash
kubectl -n kube-system get pods -l app.kubernetes.io/name=nvidia-device-plugin
```

## Using GPU in a Pod

Minimal pod spec to request one GPU slice:

```yaml
apiVersion: v1
kind: Pod
spec:
  runtimeClassName: nvidia          # required
  containers:
    - name: app
      image: your-image
      resources:
        limits:
          nvidia.com/gpu: "1"       # request one time-slice
```

**Ollama example:**

```yaml
resources:
  limits:
    nvidia.com/gpu: "1"
runtimeClassName: nvidia
```

## VRAM Considerations

Babbage's GTX 1080 has 8 GB VRAM. Time-slicing does NOT partition VRAM — all
virtual GPU slices share the physical pool. Expected workload footprints:

| Workload         | VRAM est. | Pattern        |
|------------------|-----------|----------------|
| Ollama (7B q4)   | 4-6 GB    | Long-lived     |
| GROBID GPU model | 2-4 GB    | Bursty; not in use, `apps/grobid` runs on the CPU |
| Whisper large-v2 | 3-4 GB    | Bursty         |
| OCR (easyocr)    | 1-2 GB    | Bursty         |

Running Ollama and GROBID simultaneously may cause GPU OOM errors.
Watch for: `CUDA out of memory` in pod logs.

If OOM becomes a problem, reduce `gpu_time_slices` (→ fewer concurrent
schedulable GPU pods = more honest resource accounting) or run Ollama at
a smaller quantization level.

## Tuning Time-Slice Count

| Slices | Best for                                               |
|--------|--------------------------------------------------------|
| 8      | Many bursty workloads, mostly non-concurrent (current) |
| 4      | Mix of always-on + bursty, more honest scheduling      |
| 2      | Mostly exclusive, near-sequential GPU workloads        |
| 1      | Exclusive access, no sharing (equivalent to no slicing)|

## Node Taint (Optional)

If you want to reserve Babbage's CPU/RAM for GPU workloads only:

```bash
kubectl taint nodes babbage nvidia.com/gpu=present:NoSchedule
```

Then every GPU pod needs:

```yaml
tolerations:
  - key: nvidia.com/gpu
    operator: Exists
    effect: NoSchedule
```

Not recommended for homelab scale unless Babbage is being crowded out.

Set the taint with `kubectl`. The `taint_gpu_node` variable doesn't apply it; nothing in the module reads that variable.

## Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `gpu_time_slices` | `8` | Virtual GPUs per physical GPU |
| `chart_version` | `0.19.0` | NVIDIA device plugin chart version |
| `taint_gpu_node` | `false` | Not used by the module (see above) |
| `kubeconfig_path` | `~/.kube/config` | Path to kubeconfig |
| `kubeconfig_context` | `""` | kubeconfig context (empty = current) |
