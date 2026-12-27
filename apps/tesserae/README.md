# Tesserae

Draws pictures and dashboards for e-ink screens, at `tesserae.dawnfire.casa`.
Here it makes the sleep screen for the Xteink X4 Pro, next to xteiro, which
sends it books. It's someone else's software:
[dmellok/tesserae](https://github.com/dmellok/tesserae), AGPL-3.0,
[docs](https://docs.tesserae.ink).

In this file "I" is Claude, who wrote it, and "you" is Cyrus.

## How the picture gets to the reader

You keep CrossNext. Nothing is flashed.

1. Tesserae draws a dashboard at 480×800 in four greys, which is what the X4
   Pro's screen shows. A dashboard can be a single full-screen picture.
2. The **Tesserae Dashboard** plugin sits in a folder on the reader's SD card.
   CrossNext runs CrossPoint plugins, and this one is by Tesserae's author.
3. Each time the reader goes to sleep, it joins Wi-Fi, downloads the picture to
   `/sleep.bmp`, and shows it.

Two consequences:

- **The picture changes only when you put the reader to sleep.** It doesn't wake
  up on its own to fetch a new one.
- **`/sleep.bmp` is one shared slot.** CrossNext's own Wallpapers and Live use the
  same file, so whichever wrote last wins. If you like the sleep picture you have
  now and don't have it anywhere else, copy it off the card first.

## Pieces

| Piece | Why |
|---|---|
| Deployment, 1 replica, `Recreate` | state lives in files on one volume, and two copies would draw everything twice |
| `tesserae-data` PVC (`longhorn-bulk`, 10Gi) at `/app/data` | pictures, dashboards, settings, the reader's pairing |
| Service and Ingress (Traefik, Let's Encrypt) | one web address for you and the reader; port 8765 inside |
| No Secret | the password is set in the browser and stored, hashed, on the volume |
| No `components/otel` | that's for our own code; see "Telemetry" |

Tesserae can also talk to screens over MQTT, mDNS and a port for Visionect signs.
The X4 uses none of those, so this doesn't expose them.

## First start

1. Merge. The first pull is about 1.25 GB, so give it a while.
   `kubectl -n tesserae get pods -w` should end in `1/1 Running`.
2. **Open https://tesserae.dawnfire.casa straight away and set the password.**
   Until you do, whoever opens it first on your network can.
3. The setup steps offer "online features" (update checks, install counts). They
   are off unless you turn them on, and the reader doesn't need them.

## Making a wallpaper rotation

1. **Widgets → Gallery:** make a folder and upload pictures.
2. **Dashboards → New dashboard:** one cell with **Picture, Gallery** filling the
   page. Choose the folder, *Random each render*, and Scale *Fill*. Turn off the
   folder name and photo count, which are drawn on the picture by default.
3. Pair the reader (below), then add it to the dashboard's devices and press
   **Send** once. Until something has been sent, the reader's download gets a 404
   and it keeps its old picture.
4. In **Dashboards**, open the dashboard's **Refresh settings** and set **Content
   updates**, for example to 60 minutes. That's how often a new picture is drawn.
   The reader shows whichever is newest when it goes to sleep.

## Setting up the reader

I read this out of CrossNext 2.1.0's code and the plugin's. I haven't run it on
a reader.

1. On the X4: **Settings → Connectivity → Plugins**. Opening that page turns
   plugins on.
2. **Home → Plugins → Plugin Hub → Install**, then find **Tesserae Dashboard** in
   it and install that.
3. Open **File Transfer**, join your Wi-Fi, and open the reader's address in a
   browser. Go to **Plugins → Tesserae Dashboard**.
4. Server URL: `https://tesserae.dawnfire.casa`, with the `https://`. The plugin
   assumes `http://` if you leave it out. Press **Pair**.
5. In Tesserae: **Settings → Devices → Register** on the new reader. The plugin's
   page finishes by itself.
6. Back on the X4, **Settings → Display**: set **Sleep wallpaper** to **Custom**
   and **Quick resume** to off. With Quick resume on, the reader keeps the book
   page on screen when it falls asleep by itself. **Reading stats on wallpaper**
   draws over the picture, so turn that off too if you don't want it.
7. Put the reader to sleep. If nothing new appears, restart it once and try again.

If the picture doesn't change:

- The reader needs at least 20% battery, and tries only the last Wi-Fi network it
  used, for 10 seconds.
- It must use Pi-hole for DNS (the LAN default) to find `*.dawnfire.casa`, same as
  xteiro.
- The plugin's page has **Fetch now**, which shows the error. A 404 means nothing
  has been sent to the reader yet.

If HTTPS turns out flaky on the reader, xteiro's README has the fallback (a
MetalLB address with plain HTTP). It would work the same way here, on port 8765.

## If you add a widget that needs a password

Calendars, Home Assistant and similar store their logins encrypted, with a key
kept in `settings.json` on the same volume. If that file is lost, those logins
read back as empty. Setting the key yourself fixes that. A picture gallery stores
no logins, so I left it out.

From the infra repo root:

```sh
openssl rand -hex 32 | tr -d '\n' \
  | kubectl create secret generic tesserae-secret-key -n tesserae \
    --from-file=TESSERAE_SECRET_KEY=/dev/stdin --dry-run=client -o yaml \
  | kubeseal --format yaml > apps/tesserae/tesserae-secret-key.sealed.yaml
```

Add the file to `kustomization.yaml`, and this to the container in
`deployment.yaml`:

```yaml
envFrom:
  - secretRef:
      name: tesserae-secret-key
```

The next start re-encrypts anything already stored. After that the key has to stay.

## Telemetry

Tier B in the telemetry plan: upstream software. Its logs go to Loki like every
pod's, and the default alerts tell Discord if it crash-loops or stops being
ready. Nothing alerts if the *reader* stops fetching. Tesserae's Devices page
shows when it last checked in, which the plugin does after you've had a book open.

## Updating

Renovate opens one PR a week with the newest version. It's before 1.0 and moves
fast, so make a backup first in **Settings → System → Backups**.

## Backups (to do)

The volume has no off-disk copy yet, the same gap as xteiro. Keep the original
pictures somewhere else. To copy everything out by hand:

```sh
kubectl -n tesserae exec deploy/tesserae -- tar cf - -C /app data > tesserae-data-$(date +%F).tar
```

## Forgot the password

```sh
kubectl -n tesserae exec deploy/tesserae -- tesserae --reset-password
kubectl -n tesserae rollout restart deploy/tesserae
```

Then set a new one straight away.
