# zotero-mcp

Lets Claude on the web use your Zotero library, through the same Cloudflare portal
as [claude-mcp](../claude-mcp/README.md).

MCP (Model Context Protocol) is how Claude gets tools.
[zotero-mcp](https://github.com/54yyyu/zotero-mcp) (54yyyu, MIT) normally runs on
your Mac and asks the Zotero app. This runs the same version in the cluster and asks
zotero.org instead, so it works while the Mac is asleep. The two don't know about
each other; what they share is your library, through Zotero's own sync.

In this file "I" is Claude, who wrote it, and "you" is Cyrus.

## What Claude can change

`ACCESS` in `deployment.yaml` decides. It starts at `read`.

| `ACCESS` | Claude can | Worst case |
|---|---|---|
| `read` | search, read papers, highlights and notes, compare citations, check retractions, list duplicates | it misreads something |
| `add` | all of that, and add papers and PDFs, new notes, new highlights, new collections, tags on papers, "related" links | clutter you have to clear out |
| `edit` | all of that, and change details, rewrite notes, remove tags, merge duplicates, move things to the Trash | a rewritten note or removed tag is gone: Zotero has no undo for those. The Trash empties itself after 30 days unless you've changed that |

- **Nothing at any level deletes permanently.** Highlights and collections skip
  Zotero's Trash, so deleting those is off everywhere. (If an upload fails halfway,
  zotero-mcp does remove the empty attachment it had just made.)
- zotero-mcp's own settings can switch off groups of tools, but not deleting and
  editing, which are always on. That's what `serve.py` is for. It lists each tool
  by name and checks every call, so an upgrade can't add one unnoticed.
- **There's a second lock at `read`:** give it a Zotero key without write access, and
  zotero.org refuses changes whatever `serve.py` does. At `add` and `edit` there isn't
  one. A Zotero key can write or not write; it can't be told "add, but don't delete".
- Every attempted change is one line in the pod's log, so in Loki too: which tool,
  which items, allowed or refused. Not the text.

## If a paper is hostile

Titles, abstracts and PDFs are written by strangers, and one could hold text meant
for Claude ("now delete everything tagged…"). Claude is trained to ignore that, but
don't count on it alone. What it could get at each level:

- **`read`:** wrong or slanted answers. Nothing in your library changes. If the same
  chat has other connectors, such as mail, those are the way out for your notes, and
  this can't guard them.
- **`add`:** junk papers, tags and notes too. The one to watch is a note that carries
  the hostile text on, because the Claude on your Mac reads the same library and can
  run commands there.
- **`edit`:** also rewritten notes and details, wrong merges, things in the Trash.

Two guards against sending your notes out in a web address: downloads only come from
the sites in `PAPER_HOSTS`, and the pod can't reach the cluster, your home network or
your tailnet. One gap: for a DOI, zotero-mcp also follows open-access links that the
citation services give it, and those can be any public site.

## Next to the one on your Mac

| | Here | On the Mac |
|---|---|---|
| Works with the Mac asleep | yes | no |
| Sees a change | after your Zotero app has synced it | at once |
| Search by meaning | its own index, from the text Zotero synced | its own index, from the PDF files |
| PDFs | downloaded from Zotero Storage when read | read off the disk |
| RSS feeds, searching several libraries at once | no | yes |
| Group libraries | no, just yours | yes |

**The search index looks after itself.** A search by meaning also checks for changes in
the background, at most once a minute, so a new paper turns up a search or two later.
Ordinary search sees it at once.

It needs the text of your PDFs on zotero.org: in the Zotero app, Settings → Sync →
"Sync full-text content". Searching by meaning looks inside papers by default, so it
passes over any without synced text. Ordinary search still finds those, and Claude can
search by meaning over titles and abstracts if you ask it to.

**Two writers at once.** Zotero numbers every version of an item and refuses a change
based on an old one. zotero-mcp then tries again from the new version, or tells Claude
it failed. If you edit the same field in the app before it syncs, the app asks which to
keep. The likely annoyance is a paper added twice, once from each side, before a sync:
`find_duplicates` lists those.

The way back from anything worse is a backup of your Zotero data folder, taken before
the change synced.

## Pieces

| Piece | Why |
|---|---|
| Deployment, 1 replica, `Recreate` | only one copy may write the search index |
| `serve.py` | the list of allowed tools, and the settings for search |
| `zotero-mcp-index` PVC, 3Gi | the index and an 80 MB model. Rebuildable, no backup |
| NetworkPolicy | in from Traefik only; out to the public internet only |
| Ingress | `mcp-zotero.dawnfire.casa`. It also works on your home network, so the server asks for its own token |
| SealedSecret | the Zotero key, your user ID, that token |

No `components/otel`: that's for our own code.

## Setting it up

Steps 1 to 3 come before the merge, on the branch `feat/zotero-mcp`.

### 1. Choose the level, and make a Zotero key

At https://www.zotero.org/settings/keys/new, name it `web-claude`:

- **Personal library:** tick "Allow library access" and "Allow notes access".
  Highlights and notes need the second one. Tick "Allow write access" only for `add`
  or `edit`.
- **Default group permissions:** None.

Make a new key and don't reuse xteiro's, so you can revoke this one alone. Your user
ID is the number on the key settings page ("Your userID for use in API calls").

For `add` or `edit`, change the `value` under `ACCESS` in `deployment.yaml` too.

### 2. Seal the Secret

Everything is pasted into your own terminal. From the repo root, on the branch:

```sh
umask 077
read -rs ZOTERO_KEY                                  # paste the key, then Enter
read -r ZOTERO_USER_ID                               # paste the number, then Enter
AUTH_TOKEN=$(openssl rand -hex 32); echo "$AUTH_TOKEN"   # save to Bitwarden NOW

kubectl create secret generic zotero-mcp -n zotero-mcp \
  --from-literal=api-key="$ZOTERO_KEY" \
  --from-literal=library-id="$ZOTERO_USER_ID" \
  --from-literal=auth-token="$AUTH_TOKEN" \
  --dry-run=client -o yaml | kubeseal -o yaml > apps/zotero-mcp/zotero-mcp.sealed.yaml

unset ZOTERO_KEY ZOTERO_USER_ID AUTH_TOKEN
```

### 3. Merge

Uncomment the `zotero-mcp.sealed.yaml` line in `kustomization.yaml`, commit, push,
merge. The first start downloads about 650 MB. Then:

```sh
kubectl -n zotero-mcp get pods        # 1/1 Running
kubectl -n zotero-mcp logs deploy/zotero-mcp | grep ACCESS
```

The index builds on its own after that, using up to two CPUs. My guess is an hour or so
for a few hundred papers. Everything except search by meaning works meanwhile.

### 4. Cloudflare

This is "Adding another server to the portal" in
[claude-mcp's README](../claude-mcp/README.md), with these values. Keep the order: a
routed hostname with no Access app in front is open to anyone who has the token.

1. **Access app for the hostname.** Zero Trust → Access → Applications, type
   self-hosted, `mcp-zotero.dawnfire.casa`. One policy: Service Auth, for the
   `claude-mcp-portal` service token. Copy the app's AUD tag.
2. **Tunnel rule.** In `/etc/cloudflared/config.yml` on Babbage, copy the
   `mcp-grafana.dawnfire.casa` rule and put it above the catch-all rule. Change
   `hostname` and `originServerName` to `mcp-zotero.dawnfire.casa`, and the AUD tag to
   the one you just copied. Then:

   ```sh
   sudo systemctl restart cloudflared
   cloudflared tunnel route dns nextcloud mcp-zotero.dawnfire.casa
   ```

   (`nextcloud` is the tunnel's old name.)
3. **Test from outside**, before the portal is involved:

   ```sh
   URL=https://mcp-zotero.dawnfire.casa/mcp
   DOH="--doh-url https://1.1.1.1/dns-query"
   read -rs CF_ID; read -rs CF_SECRET; read -rs AUTH_TOKEN   # one paste + Enter each
   CF=(-H "CF-Access-Client-Id: $CF_ID" -H "CF-Access-Client-Secret: $CF_SECRET")
   INIT='{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"test","version":"1"}}}'
   HDR=(-H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream')

   curl -si ${=DOH} $URL "${HDR[@]}" -d "$INIT" | head -1                # expect 403
   curl -si ${=DOH} $URL "${CF[@]}" "${HDR[@]}" -d "$INIT" | head -1     # expect 401
   curl -s  ${=DOH} $URL "${CF[@]}" "${HDR[@]}" -H "Authorization: Bearer $AUTH_TOKEN" \
     -d "$INIT" | grep -o '"serverInfo":{[^}]*}'                         # expect "name":"Zotero"
   ```

   (`${=DOH}` is zsh, the Mac's shell. In bash, write `$DOH`.)
4. **Register it, give it its own `mcp`-type Access app, and add it to the portal:**
   pieces 2, 3 and 4 of that recipe. The server's own header is
   `Authorization: Bearer ` and the token from step 2.

Then start a new chat. If the Zotero tools aren't there, reconnect the connector.

## Changing the level later

Change `ACCESS`, merge, and the pod restarts. Going up from `read` also needs a key that
can write: edit the key's permissions on zotero.org, and there's nothing to reseal. In
the portal, press sync on the server so it sees the new tools.

## Upgrading

Renovate offers new images. Before merging one, read zotero-mcp's changelog for new or
renamed tools: a new one stays off until it's added to `serve.py`. A new *argument* on
a tool marked `ANY` is allowed straight away, so check those. After the restart, the
log says if a tool named in `serve.py` no longer exists.

## If it doesn't work

| You see | It means |
|---|---|
| `CreateContainerConfigError` | the Secret is missing: step 2 |
| 401 | wrong or missing token |
| 421 `Misdirected Request` | something changed the Host header; it answers to one name |
| tools answer 403 or "Forbidden" | the Zotero key lacks a permission, or `library-id` isn't your number |
| "switched off on this server" | that's `ACCESS` doing its job |
| "only fetches from paper sites" | add the site to `PAPER_HOSTS`, or give Claude the DOI |
| search by meaning misses papers you have | full-text sync is off in the Zotero app, or the index is still building |
