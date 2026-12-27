# Calibre-Web Automated

A catalog of your regular ebooks for the X4 to download from, at
`books.dawnfire.casa`. **It's switched off** (`replicas: 0`) until you have
enough ebooks to want it. It's someone else's software:
[crocodilestick/Calibre-Web-Automated](https://github.com/crocodilestick/Calibre-Web-Automated)
(CWA), GPL-3.0.

In this file "I" is Claude, who wrote it, and "you" is Cyrus.

I worked this out from CWA 4.0.8's code and CrossNext 2.1.0's. I haven't run it.

## What it does, and what xteiro keeps doing

| | CWA | xteiro |
|---|---|---|
| Zotero papers | | yes |
| Regular ebooks to download | yes | |
| Your place in a book, any book | | yes |
| Highlights | | yes; only papers' go on to Zotero |

The X4 can browse up to eight OPDS servers (OPDS is the catalog feed it reads),
but it has only one CrossPoint Sync account and one BookOrbit account. xteiro
keeps both, so nothing about xteiro changes. CWA can sync reading positions too;
it's off by default, so leave it off.

You don't need Calibre on your laptop. CWA has Calibre's converter inside and
makes its own library.

## Pieces

| Piece | Why |
|---|---|
| Deployment, `Recreate`, 0 replicas for now | Calibre's library is a SQLite database, so there can never be two copies |
| `calibre-web-data` PVC (`longhorn-bulk`, 10Gi) | three folders on one volume: settings, the library, and the drop box for new books |
| Service and Ingress (Traefik, Let's Encrypt) | HTTPS address for you and the X4 |
| No Secret | logins are set in the browser and stored, hashed, on the volume |

## Turning it on

1. In `deployment.yaml`, change `replicas: 0` to `1` and merge. The first image
   download is about 600 MB. `kubectl -n calibre-web get pods -w` should end in
   `1/1 Running`.
2. **Straight away**, open https://books.dawnfire.casa and log in as `admin`.
   The starting password is the default printed in CWA's README, so anyone on
   your network could use it. Click your username and set a new one.
3. As admin, add a second user for the X4 that is only allowed to **download**.
   The reader stores its password on the SD card, so don't give it the admin one.
4. On the X4: **Settings → Connectivity → OPDS Servers**, add
   `https://books.dawnfire.casa/opds` with that user. Leave CrossPoint Sync and
   BookOrbit pointing at xteiro.

## Adding books

Use **Upload** on the web page; it works from the phone too. A minute or so later
the book is in the catalog.

- **EPUB** goes in as it is, apart from small fixes CWA makes to files that would
  trip up a Kindle.
- **AO3's HTML download** gets converted to EPUB. So do MOBI, AZW3, DOCX and most
  other formats.
- **Kindle purchases** won't work: they're locked to Amazon's own apps and readers.

### Books that are only on the X4

1. On the X4, open **File Transfer** and join your Wi-Fi.
2. Open the address it shows in a browser on Ariel and click each book to
   download it.
3. Upload them here.

Leave the X4's own copy where it is. CWA may alter a file on the way in, and the
X4 and xteiro recognize a book by its exact contents, so a fresh download would
start again without your place or highlights.

## Telemetry

Upstream software, so tier B in the telemetry plan: its logs go to Loki like
every pod's, and the default alerts tell Discord if it crash-loops.

## Updating

Renovate proposes new versions, also while this is switched off.

## Backups (to do)

The volume has no off-disk copy yet, the same gap as xteiro. To copy it out by
hand:

```sh
kubectl -n calibre-web exec deploy/calibre-web -- tar cf - /config /calibre-library > calibre-web-$(date +%F).tar
```

## Forgot the password

`-s` sets a new one and exits. It needs at least 8 characters with a capital, a
lowercase letter, a number and a symbol.

```sh
read -rs PW && printf '%s' "$PW" | kubectl -n calibre-web exec -i deploy/calibre-web -- \
  sh -c 'cd /app/calibre-web-automated && CALIBRE_DBPATH=/config /command/s6-setuidgid abc python3 cps.py -s "admin:$(cat)"'; unset PW
```
