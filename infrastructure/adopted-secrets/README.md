# adopted-secrets

The Kubernetes Secrets that Terraform used to create from `terraform/secrets.env`, now as SealedSecrets that Flux applies. Their names don't change, so nothing that reads them has to change.

| Secret | Namespace | Key | Read by | Restart on change? |
|---|---|---|---|---|
| `cloudflare-api-token` | `cert-manager` | `api-token` | both ClusterIssuers (DNS-01) | No. cert-manager reads it for each challenge |
| `pihole-password` | `pihole` | `password` | Pi-hole env vars | Yes. Reloader annotation on the Deployment |
| `registry-htpasswd` | `dawnfire` | `htpasswd` | registry mount, read at startup | Yes. Reloader annotation replaces the old `checksum/htpasswd` |

Not here: `grafana_admin_password` and `discord_webhook_url` are Helm values, not Secrets, so they move when kube-prometheus-stack moves. Thanos was never set, and Nextcloud is being retired.

The consuming modules are still Terraform, so the files wait in this directory. When a module moves to Flux, move its file next to the app. Prune is off on this Kustomization so that move can't delete a live Secret (see `clusters/babbage/adopted-secrets.yaml`).

## Adopting them (one time)

Steps 1–4 change nothing that Terraform can notice. Step 5 is the one where order matters.

**1. Check that `secrets.env` matches what's live.** This prints hashes only. Every line should say `match`. If one says `DIFFERS`, sealing it would change a running value, so find out which one is right first.

```sh
terraform/seal-secrets.sh --check
```

**2. Let the controller take over the existing Secrets.** Without this, the controller refuses to touch a Secret it didn't create and reports "already exists and is not managed by SealedSecret".

```sh
kubectl annotate secret cloudflare-api-token -n cert-manager sealedsecrets.bitnami.com/managed=true
kubectl annotate secret pihole-password      -n pihole       sealedsecrets.bitnami.com/managed=true
kubectl annotate secret registry-htpasswd    -n dawnfire     sealedsecrets.bitnami.com/managed=true
```

**3. Seal, commit, push.**

```sh
terraform/seal-secrets.sh
git add infrastructure/adopted-secrets/*.sealed.yaml && git commit -m "Seal the Terraform secrets" && git push
```

**4. Check that Flux applied them and that the values didn't change.**

```sh
flux reconcile kustomization adopted-secrets --with-source
kubectl get sealedsecret -A                    # SYNCED True on all three
terraform/seal-secrets.sh --check              # still all "match"
kubectl get secret pihole-password -n pihole -o jsonpath='{.metadata.ownerReferences[0].kind}'   # SealedSecret
```

**5. Take the Secrets away from Terraform. Run `state rm` first.** *(Done Dec 15, 2026. The `.tf` edits below landed in the `claude/terraform-secrets-handoff` PR.)* If you edit the `.tf` files and run `plan` or `apply` before `state rm`, Terraform sees a resource in state that's gone from the config and **deletes the live Secret**.

```sh
(cd terraform/05-cert-manager && terraform state rm kubernetes_secret_v1.cloudflare_api_token)
(cd terraform/10-pihole       && terraform state rm kubernetes_secret_v1.pihole_password)
(cd terraform/11-registry     && terraform state rm kubernetes_secret_v1.registry_htpasswd)
```

Then, in each module:

- Delete the `kubernetes_secret_v1` block and its `variable`.
- Replace every `kubernetes_secret_v1.<x>.metadata[0].name` with the literal name, and drop it from `depends_on`.
- `10-pihole`: add `"secret.reloader.stakater.com/reload" = "pihole-password"` to the Deployment's own `metadata.annotations`, not the pod template's.
- `11-registry`: replace the `checksum/htpasswd` pod-template annotation with `"secret.reloader.stakater.com/reload" = "registry-htpasswd"` on the Deployment's own metadata.

`terraform plan` in each module should show no Secret being destroyed. The two annotation changes show up as in-place updates. Removing the checksum changes the pod template, so the registry rolls once on apply.

Removing them from state also gets the plaintext values out of the `terraform_state` database.

## Rotating one later

Put the new value in `secrets.env`. Terraform no longer reads these lines, but the script still uses them as its input. Then run `terraform/seal-secrets.sh`, commit and push. Flux applies the new SealedSecret, the controller updates the Secret, and Reloader restarts whatever reads it.
