# dashboards

Deploys the bedroom TV display stack:

## Note: This should be 'dash'

### TODO: Fix assumptions (do not deploy this)

- **Bedroom Display** — `display.dawnfire.casa`, the page the bedroom TV shows. Runs on any node; the TV's kiosk node only opens it in a browser.
- **Epimetheus Remote** — `remote.dawnfire.casa`, mobile-friendly control interface, runs anywhere. (The app keeps its name; the Epimetheus node is retired.)

**Apply order:** Layer 5, step 5 — last module applied.

---

## ⚠️ Before You Apply: Images Must Exist

Both services use custom images built and pushed to `registry.dawnfire.casa`. Terraform deploys infrastructure only — it cannot build images. Pods will enter `ImagePullBackOff` if the images aren't in the registry first.

**Check what's in the registry:**

```bash
curl -u dawnfire https://registry.dawnfire.casa/v2/_catalog   # asks for the registry password
# Expected: {"repositories":["bedroom-display","epimetheus-remote",...]}
```

**If images are missing, build and push first:**

```bash
cd ~/projects/bedroom-display && ./deploy.sh
cd ~/projects/epimetheus-remote && ./deploy.sh
```

**If you want to deploy infrastructure before images are ready**, disable the relevant services:

```bash
# Apply with bedroom display disabled until image is ready
export TF_VAR_display_enabled=false
terraform apply

# Later, once image is pushed:
export TF_VAR_display_enabled=true
terraform apply
```

---

## Apply

```bash
terraform init -backend-config=../backend.hcl   # first time in a fresh clone; copy ../backend.hcl.example
terraform plan
terraform apply
```

---

## Architecture

### Bedroom Display

The bedroom TV is connected by HDMI to whichever node is in the `[kiosk]` group in `ansible/inventory/hosts.ini` (it was Epimetheus, which is retired). That node runs Chromium in kiosk mode on tty1 and opens `display.dawnfire.casa`; see `ansible/roles/display_kiosk` and `display_kiosk_url` in its `host_vars`.

The display pod itself isn't pinned to the kiosk node. It serves a web page, so it can run on any node, and the TV keeps showing it if the kiosk node's k3s agent is down.

This is a nice-to-have. It doesn't need high availability.

### Epimetheus Remote

The control interface for switching display modes (morning / afternoon / evening / TV). Not pinned — runs on any node and stays accessible even when the kiosk node is down. Access from phone via `https://remote.dawnfire.casa` on local network or Tailscale.

---

## Updating Dashboard Images

When you push a new image version:

```bash
# On your dev machine:
./deploy.sh   # builds and pushes to registry.dawnfire.casa

# Rolling restart to pick up the new image (imagePullPolicy: Always):
kubectl rollout restart deployment/bedroom-display -n dashboards
kubectl rollout restart deployment/epimetheus-remote -n dashboards
```

The `imagePullPolicy: Always` on both containers ensures a rollout restart actually pulls the new image even when using the `latest` tag. Once the project matures, pin to semver tags and update `display_image_tag` / `remote_image_tag` variables instead.

---

## Variables

| Variable | Default | Description |
| ---------- | --------- | ------------- |
| `namespace` | `dashboards` | Deployment namespace |
| `registry` | `registry.dawnfire.casa` | Registry for custom images |
| `cert_issuer` | `letsencrypt-prod` | cert-manager ClusterIssuer |
| `display_enabled` | `true` | Deploy bedroom display (set false if image not ready) |
| `display_image` | `bedroom-display` | Image name in registry |
| `display_image_tag` | `latest` | Image tag |
| `display_hostname` | `display.dawnfire.casa` | Ingress hostname |
| `remote_enabled` | `true` | Deploy Epimetheus Remote, the remote-control app (set false if image not ready) |
| `remote_image` | `epimetheus-remote` | Image name in registry |
| `remote_image_tag` | `latest` | Image tag |
| `remote_hostname` | `remote.dawnfire.casa` | Ingress hostname |
| `kubeconfig_path` | `~/.kube/config` | Path to kubeconfig |
| `kubeconfig_context` | `""` | kubeconfig context (empty = current) |
