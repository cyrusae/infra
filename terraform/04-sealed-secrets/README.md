# sealed-secrets

**Don't apply or destroy this module.** Flux has owned the controller since Dec 15, 2026, through `infrastructure/sealed-secrets/` and `clusters/babbage/sealed-secrets.yaml`, and `helm_release.sealed_secrets` was removed from this module's state. Applying it would try to install a release that already exists, with settings that lack Flux's `keyrenewperiod: "0"`.

What's still useful here is the key backup and restore below. It applies to the controller whoever installs it.

## What the controller does

It watches for `SealedSecret` custom resources and decrypts them into plain Kubernetes Secrets in the cluster. Encrypted SealedSecret YAMLs are safe to commit to git.

## Critical: back up the sealing keys

The controller generated a private key on first install. Until Dec 15, 2026 it
also added a new one every 30 days (old keys are kept, so older SealedSecrets keep
working). Flux's HelmRelease now sets `keyrenewperiod: "0"`, so no more are
added, but there may be several from before. Each key is a Secret in
`kube-system` named `sealed-secrets-key<suffix>`, labelled
`sealedsecrets.bitnami.com/sealed-secrets-key`. Back up **all** of them, and take
a new backup whenever the set of keys changes.

The full procedure, with the reasoning behind each step, is the Notion runbook
"SealedSecrets: setup, key backup and restore" (Homelab > Runbooks). The short
version is below.

### Back up: one trimmed secure note per key

A full `kubectl get secret -o yaml` export is too long for a Bitwarden secure
note, and attachments need Bitwarden Premium. Bitwarden's 10,000-character note
limit counts the text after encryption, so the usable plaintext is about 7,500
characters. A key only needs its certificate (`tls.crt`), its private key
(`tls.key`) and the sealing-key label, so this writes one small Secret file per
key, with the two PEM blocks decoded (base64 would make them a third longer).

The same commands work on Linux (Babbage, Astraeus) and on macOS (Ariel). On
Linux the files go in `/dev/shm`, which is memory, not disk. macOS has no
`/dev/shm`, so there they go in a private temporary folder on disk (encrypted
at rest if FileVault is on). Either way, delete the folder when you're done
(last step below).

```bash
umask 077
DIR=$(mktemp -d /dev/shm/sealed-secrets.XXXXXX 2>/dev/null || mktemp -d)
echo "$DIR"

for s in $(kubectl get secret -n kube-system -l sealedsecrets.bitnami.com/sealed-secrets-key -o name); do
  n=${s#secret/}
  label=$(kubectl get -n kube-system "$s" -o jsonpath='{.metadata.labels.sealedsecrets\.bitnami\.com/sealed-secrets-key}')
  {
    printf 'apiVersion: v1\nkind: Secret\ntype: kubernetes.io/tls\nmetadata:\n  name: %s\n  namespace: kube-system\n  labels:\n    sealedsecrets.bitnami.com/sealed-secrets-key: %s\nstringData:\n' "$n" "$label"
    printf '  tls.crt: |\n'; kubectl get -n kube-system "$s" -o jsonpath='{.data.tls\.crt}' | base64 --decode | sed 's/^/    /'
    printf '  tls.key: |\n'; kubectl get -n kube-system "$s" -o jsonpath='{.data.tls\.key}' | base64 --decode | sed 's/^/    /'
  } > "$DIR/$n.yaml"
  wc -c "$DIR/$n.yaml"
done

# Same number twice means every key got a file
kubectl get secret -n kube-system -l sealedsecrets.bitnami.com/sealed-secrets-key --no-headers | wc -l
ls "$DIR"/sealed-secrets-key*.yaml | wc -l
```

- **Check the length.** Each file should be under 7,000 characters (a 4096-bit
  key comes to about 5,600). If one is over, use the runbook's fallback for that
  key: encrypt it with `age -p` and keep only the passphrase in Bitwarden.
- **One whole file per secure note**, named after the key (for example
  "homelab: sealed-secrets-keyabc12"), with the date in the title or a custom
  field. Don't split a key across fields or notes.
- **Copy with the clipboard tool**, not by selecting text in the terminal:
  `pbcopy < "$DIR/<name>.yaml"` on macOS, `wl-copy < "$DIR/<name>.yaml"` on
  Wayland, `xclip -sel clip < "$DIR/<name>.yaml"` on X11.

### Test the backup

Seal a throwaway value with the live cluster, then unseal it offline using only
the private keys pulled back out of the trimmed files. It should print
`v: dGVzdA==` ("test" in base64). Needs `kubeseal` (`brew install kubeseal` on
macOS, `paru -S kubeseal` on Arch).

```bash
printf test | kubectl create secret generic backup-check -n default \
  --from-file=v=/dev/stdin --dry-run=client -o yaml \
  | kubeseal --format yaml > "$DIR/backup-check.yaml"

mkdir -p "$DIR/pem"
for f in "$DIR"/sealed-secrets-key*.yaml; do
  sed -n '/^  tls.key: |$/,$p' "$f" | tail -n +2 | sed 's/^    //' > "$DIR/pem/$(basename "$f" .yaml).key"
done
kubeseal --recovery-unseal --format yaml \
  --recovery-private-key "$(printf '%s\n' "$DIR"/pem/*.key | paste -sd, -)" \
  < "$DIR/backup-check.yaml" | grep ' v:'
```

`--format yaml` matters: without it kubeseal prints JSON (`"v": "dGVzdA=="`), and
the `grep` finds nothing even when the key works. The list of key files is built
with `printf` rather than `ls`, so a shell alias for `ls` (colors, icons) can't
garble the paths.

For a stricter test, paste the notes back out of Bitwarden into new files
(`bw get notes "<note name>" > "$DIR/<key name>.yaml"`) and run the same loop on
those.

Then clean up:

```bash
rm -r "$DIR"
```

## Restoring the keys onto a rebuilt cluster

The controller reads its keys when it starts, and makes a new one if it finds
none, after which existing SealedSecrets can't be opened. So the keys go in
before Flux installs the controller (before `flux bootstrap`, or before
unsuspending `clusters/babbage/sealed-secrets.yaml`):

```bash
umask 077
DIR=$(mktemp -d /dev/shm/sealed-secrets.XXXXXX 2>/dev/null || mktemp -d)
bw get notes "<note name>" > "$DIR/<key name>.yaml"   # once per note
for f in "$DIR"/sealed-secrets-key*.yaml; do kubectl apply -f "$f"; done
# If the controller was already running:
kubectl -n kube-system rollout restart deploy/sealed-secrets-controller
rm -r "$DIR"
```

The trimmed files carry no old-cluster metadata, so they apply as they are.
Then check `kubectl get sealedsecrets -A`: every one should show Synced True.

## Creating SealedSecrets

Install kubeseal:

```bash
paru -S kubeseal       # Astraeus (Arch)
brew install kubeseal  # Ariel (macOS)

# Fetch the public key (one-time, or after key rotation)
kubeseal --fetch-cert \
  --controller-name=sealed-secrets-controller \
  --controller-namespace=kube-system \
  > pub-cert.pem
```

Seal a secret:

```bash
# Create the plain Secret manifest (never commit this)
kubectl create secret generic my-secret \
  --namespace=my-namespace \
  --from-literal=password=supersecret \
  --dry-run=client -o yaml > plain-secret.yaml

# Seal it (safe to commit)
kubeseal --format=yaml --cert=pub-cert.pem < plain-secret.yaml > my-secret.sealed.yaml
rm plain-secret.yaml
```

Then put `my-secret.sealed.yaml` in the app's folder under `apps/`, list it in that folder's `kustomization.yaml`, and merge. Flux applies it. A SealedSecret only decrypts in the namespace and under the name it was sealed for.

## Inputs

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `chart_version` | string | `"2.22.0"` | Helm chart version. The live one is set in `infrastructure/sealed-secrets/helmrelease.yaml` |

## Outputs

| Name | Description |
|------|-------------|
| `controller_name` | Controller deployment name in kube-system |
| `chart_version` | Deployed chart version |
