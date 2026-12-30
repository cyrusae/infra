# cert-manager

Deploys cert-manager via Helm and configures Let's Encrypt DNS-01 issuers using Cloudflare.

**Apply order:** Layer 3, step 4. After `../03-metallb/`.  
**Depends on:** MetalLB (Traefik needs an IP before it can serve ACME HTTP-01 — but we use DNS-01 so this is a soft dependency). Apply before `../06-traefik/`.

---

## Secret Handling

The Cloudflare API token lives in Secret `cert-manager/cloudflare-api-token` (key `api-token`). That Secret is a SealedSecret applied by Flux from `infrastructure/adopted-secrets/`. This module only refers to it by name, so the token is not in Terraform state and no `TF_VAR_` is needed. On a rebuild, no certificate can issue until Flux has applied that Secret. To rotate it, see `infrastructure/adopted-secrets/README.md`.

The token requires these Cloudflare permissions for `dawnfire.casa`:

- `Zone:Read`
- `DNS:Edit`

Create a scoped token at: [https://dash.cloudflare.com/profile/api-tokens](https://dash.cloudflare.com/profile/api-tokens)

---

## Apply

```bash
terraform init -backend-config=../backend.hcl   # first time in a fresh clone; copy ../backend.hcl.example
```

**First install only:** this module creates custom resources whose definitions come from its own chart, so install the chart first:

```bash
terraform apply -target=helm_release.cert_manager
```

Then, and every time after:

```bash
terraform plan
terraform apply
```

Verify ClusterIssuers are ready:

```bash
kubectl get clusterissuer
# Both should show READY=True within ~30 seconds
```

---

## Issuer Strategy

Two ClusterIssuers are created:

**`letsencrypt-staging`** — Use this first. Staging certs aren't browser-trusted but prove DNS-01 is working without consuming production rate limits. Point new Ingress resources at staging, verify the cert issues, then switch to prod.

**`letsencrypt-prod`** — Use once staging works. Subject to Let's Encrypt rate limits (50 certs/registered domain/week — well within homelab needs).

To use on an Ingress resource:

```yaml
annotations:
  cert-manager.io/cluster-issuer: "letsencrypt-prod"  # or letsencrypt-staging
```

---

## Troubleshooting

If a cert isn't issuing, check in order:

```bash
# Check Certificate resource
kubectl get certificate -n <namespace>
kubectl describe certificate <name> -n <namespace>

# Check CertificateRequest
kubectl get certificaterequest -n <namespace>

# Check Order and Challenge (DNS-01 challenge objects)
kubectl get order -n <namespace>
kubectl get challenge -n <namespace>
kubectl describe challenge <name> -n <namespace>
```

Common DNS-01 failures:

- Cloudflare token permissions too narrow (needs Zone:Read + DNS:Edit)
- Propagation delay — cert-manager waits for DNS to propagate before validating; can take 1–2 min

---

## Variables

| Variable | Default | Description |
| ---------- | --------- | ------------- |
| `chart_version` | `v1.22.0` | cert-manager Helm chart version. Upgrade one minor at a time; see `terraform/UPGRADES.md` |
| `namespace` | `cert-manager` | Deployment namespace |
| `acme_email` | `cyrus@dawnfire.casa` | Let's Encrypt account email |
| `kubeconfig_path` | `~/.kube/config` | Path to kubeconfig |
| `kubeconfig_context` | `""` | kubeconfig context (empty = current) |
