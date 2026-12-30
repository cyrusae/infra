# cloudflare

The Cloudflare side of the tunnel that lets a few hostnames be reached from outside: the tunnel, its hostname rules, and each hostname's Access application and DNS record. The program that connects to it, `cloudflared`, runs in the cluster (`apps/cloudflared`).

In this file "I" is Claude, who wrote it, and "you" is Cyrus.

**Status (Dec 27, 2026): written, not applied.** Until the move below is done, the live tunnel is the one set up by hand on Babbage: named `nextcloud` for historical reasons, run by systemd, rules in `/etc/cloudflared/config.yml`. It carries `mcp-k8s`, `mcp-grafana` and `mcp-zotero`, and belt's page once its Cloudflare side is set up. To add a hostname before then, follow "Cloudflare side" in [apps/claude-mcp](../../apps/claude-mcp/README.md).

## Words

- **Tunnel**: a connection that `cloudflared` opens outward to Cloudflare, so nothing at home listens to the internet. Cloudflare sends requests for chosen hostnames back down it.
- **Access**: Cloudflare's login in front of a hostname. An **Access application** is the lock on one hostname, and its **policy** says who gets through.
- **AUD tag**: an application's ID, inside the signed token Access puts on each request. `cloudflared` checks it, and so does belt.
- **Locally / remotely managed**: whether a tunnel's rules live in a file beside `cloudflared` or at Cloudflare. Terraform can only write the second kind, which is why there's a new tunnel here and not an import of the old one.

## How a request gets in

```
phone or Claude → Cloudflare: Access asks who you are
                → tunnel → cloudflared pod: is Access's token there, for this hostname?
                → Traefik → the app, with whatever check of its own it has
```

**A hostname can't go public without its lock.** `hostnames.tf` is the only list. Each entry must name a policy, and there's no policy that lets in everyone. The DNS record is made last, after the Access application and the rule, so a name never works before its lock does.

Everything goes to Traefik and not straight to each app. Traefik holds k8s-mcp's password check, limits belt to `/panel`, and is the only thing the apps' NetworkPolicies let in.

## What's here and what stays by hand

| Here | By hand, and why |
|---|---|
| the tunnel and its rules | the MCP portal (`mcp.dawnfire.casa`), its servers and their `mcp`-type Access applications. Registering a server needs its password, which would end up in Terraform's state |
| hostname Access applications | the `claude-mcp-portal` service token, for the same reason |
| the two policies, `claude-mcp token` and `email PIN` | the one-time PIN login method |
| those hostnames' DNS records | `dawnfire.casa`'s other DNS records. They can come here later |

**The state** (the `cloudflare` schema of `terraform_state` on Babbage) holds IDs and your email address. It holds no token or password: that's why nothing here reads the tunnel's token.

**The `email PIN` policy is shared** with the portal. Adding someone to `owner_emails` also lets them use your Claude connector's portal. For Martin and the job pipeline, make a new policy in `main.tf` and add its name to `policy_ids`.

## What you supply

**An API token**, in the environment as `CLOUDFLARE_API_TOKEN`. Not cert-manager's token, which has only DNS. In the dashboard, My Profile → API Tokens → Create Custom Token, with an expiry, limited to your account and to `dawnfire.casa`:

| Type | Permission | For |
|---|---|---|
| Account | Cloudflare Tunnel: Edit | the tunnel, its rules, fetching its token |
| Account | Access: Apps and Policies: Edit | applications and policies |
| Account | Access: Service Tokens: Read | `find-ids.sh` only |
| Zone | DNS: Edit | the CNAMEs |
| Zone | Zone: Read | `find-ids.sh` only |

**IDs and your email**, in `terraform.tfvars`. `find-ids.sh` fills it in. Git ignores the file, because this repo is public.

| Value | What it is |
|---|---|
| `account_id`, `zone_id` | your account, and `dawnfire.casa` |
| `owner_emails` | who can sign in where the policy is `owner` |
| `portal_service_token_id` | the `claude-mcp-portal` token's UUID, not its Client ID |
| `old_tunnel_id` | the `nextcloud` tunnel's UUID |
| `existing_policies`, `existing_access_apps`, `existing_dns_records` | what was made by hand, so Terraform adopts it and doesn't make a second one |

**The new tunnel's token**, sealed for the cluster in step 4.

## The move

The old tunnel keeps running until step 6. Its rules still work, so undoing a move is one word. Only `mcp-*` and belt from outside are ever at risk: everything else goes straight to Traefik from home and Tailscale.

### 1. Compare this with the real config

I've never seen `/etc/cloudflared/config.yml`, only notes about it. On Babbage:

```sh
sudo cat /etc/cloudflared/config.yml
```

- **A hostname that isn't in `hostnames.tf`:** add it with `tunnel = "old"`, or decide it's finished with. An old Nextcloud rule can go.
- **`service`:** I expect Traefik, `https://192.168.4.240`. The new rules use Traefik's in-cluster name, which is the same pod. If a rule goes anywhere else, stop and tell me.
- **Any setting besides `originServerName` and `access`:** it's there for a reason I don't know. Add it to `origin_request` in `main.tf`.
- **`warp-routing`, or a rule for something that isn't a website:** not covered here.

### 2. Find the IDs

From the repo root (zsh):

```sh
read -rs "CLOUDFLARE_API_TOKEN?API token: "; export CLOUDFLARE_API_TOKEN
terraform/cloudflare/find-ids.sh > terraform/cloudflare/terraform.tfvars
```

It only reads. Lines starting `CHECK:` are things to look at: a hostname with nothing made for it yet, a name it couldn't find, or something on the old tunnel that isn't in `hostnames.tf`.

If belt's Access application was never made by hand, comment belt out of `hostnames.tf` for now and add it in step 5 with `tunnel = "new"`.

### 3. Adopt what exists, and make the tunnel

```sh
cd terraform/cloudflare
terraform init -backend-config=../backend.hcl
terraform plan
```

Read the plan before applying. It should say:

- **To import:** two policies, and an application and a DNS record per hostname.
- **To add:** 2, the tunnel and its rules. (More if a `CHECK:` line said Terraform will make something.)
- **To destroy:** 0. If it's anything else, stop.
- **To change:** small things only, and no DNS record's `content`. I expect:
  - `email PIN` coming off the `mcp-k8s` and `mcp-grafana` applications. That was already on your list: the service token should be the only way in.
  - `session_duration` on a policy going to `null`, which means "whatever the application says", or on an application going to `24h`.

Then `terraform apply`. Every hostname still uses the old tunnel. Commit the new `.terraform.lock.hcl`: I couldn't make it, because my session can't reach Terraform's registry.

### 4. Start the new cloudflared

Fetch the tunnel's token and seal it, without it being printed. Still in `terraform/cloudflare`, with `account_id` pasted in:

```sh
curl -s "https://api.cloudflare.com/client/v4/accounts/<account_id>/cfd_tunnel/$(terraform output -raw tunnel_id)/token" -H "Authorization: Bearer $CLOUDFLARE_API_TOKEN" | jq -rj .result | kubectl create secret generic cloudflared-token -n cloudflared --from-file=token=/dev/stdin --dry-run=client -o yaml | kubeseal --format yaml > ../../apps/cloudflared/cloudflared-token.sealed.yaml
```

Then uncomment the sealed file in `apps/cloudflared/kustomization.yaml`, set `suspend: false` in `clusters/babbage/cloudflared.yaml`, commit and merge. Wait for:

```sh
flux get kustomization cloudflared            # Ready: the tunnel is connected
kubectl -n cloudflared logs deploy/cloudflared | grep -i "updated to new configuration"
```

The second line should list every hostname. Nothing uses this tunnel yet.

### 5. Move one hostname at a time

Order: `mcp-zotero` first (I need it least when something's broken), then `mcp-tesserae` if it exists, belt, `mcp-grafana`, and `mcp-k8s` last.

For each one, change `tunnel = "old"` to `"new"` in `hostnames.tf`, then `terraform plan`. It should change exactly one DNS record's `content`. Apply, wait a minute, test, commit.

| Hostname | Test |
|---|---|
| `mcp-*` | ask Claude to use that server in a new chat. If it fails, the three `curl`s in [apps/zotero-mcp](../../apps/zotero-mcp/README.md), step 4.3, show which check said no |
| `belt` | phone on cellular, Tailscale off: `https://belt.dawnfire.casa/panel` gives Cloudflare's sign-in, then the page. On home Wi-Fi it still opens with no sign-in |

To see that requests really take the new path, `cloudflared_tunnel_total_requests` in Grafana goes up.

**To undo,** change the word back to `"old"` and apply. Don't delete the entry: that deletes its Access application.

Leave `mcp-k8s` on the old tunnel for a day or two after the others, so I can still see the cluster if the new one misbehaves.

### 6. Retire the old tunnel

Once everything has been on the new one for a few days:

1. On Babbage: `sudo systemctl disable --now cloudflared`. Test every hostname again. To undo, `enable --now`.
2. In a PR (I can write it): remove `tunnel` from `hostnames.tf`, `old_tunnel_id` from `variables.tf`, and `imports.tf` with its three variables; and point the tunnel steps in the `claude-mcp`, `zotero-mcp` and `belt` READMEs here.
3. `cloudflared tunnel delete nextcloud`, on Babbage. Then delete `/etc/cloudflared/` and the package.
4. The two other idle tunnels in the account: `find-ids.sh` names any record that points at one. Delete those records first, then the tunnels.
5. Update the Notion page "Cloudflare DNS and Tunnel".

## After the move: adding a hostname

1. The app works at home first: an Ingress on Traefik with a valid certificate. The tunnel refuses a bad one.
2. Add a line to `hostnames.tf`, plan, apply. That's the application, the rule and the DNS record.
3. If the app checks Access's token itself, as belt does, it needs its tag: `terraform output aud_tags`.
4. If it's for Claude, register it with the portal: pieces 2 to 4 of "Adding another server to the portal" in [apps/claude-mcp](../../apps/claude-mcp/README.md).

## What's been tested

Against a stand-in for Cloudflare's API that I wrote, using provider 5.30.0 built from source: adopting existing objects, moving a hostname and moving it back, adding and removing one, and that a wrong policy name fails the plan. The Access application was always made before the DNS record, and deleted after it. A second plan showed no changes, and the state held no token.

Not tested: the real account, and `cloudflared` in the cluster. Where Cloudflare's answers differ from my stand-in's, the first plan is where you'd see it.

## If the tunnel is down

The `CloudflareTunnelDown` alert fires after 10 minutes. What stops: the MCP servers, and belt's page from outside. What doesn't: everything at home and over Tailscale, SSH, and belt itself.

`cloudflared` runs in the cluster, so a cluster network fault can cut belt's page off while belt keeps running. Then: `python -m belt.stop` over Tailscale (see [apps/belt](../../apps/belt/README.md), "Stopping it from a terminal"), or turn off the provider keys.

## Before exposing Traefik any other way

belt trusts requests that carry no Cloudflare headers, because today they can only come from home or Tailscale. This tunnel keeps that true. A port forward, Tailscale Funnel or another proxy to Traefik wouldn't: read [apps/belt](../../apps/belt/README.md), "The break-glass page", first.
