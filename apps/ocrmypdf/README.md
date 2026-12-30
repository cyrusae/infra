# OCRmyPDF

Send it a scanned PDF, get back the same PDF with text you can search, select and
copy. The reading happens on the cluster, so your Mac doesn't do the work, or even
need to be on.

[OCRmyPDF](https://github.com/ocrmypdf/OCRmyPDF) runs from its own image.
`serve.py` and `index.html` are ours: a small web server and page in front of it,
because the image only has a command line and a demo page.

In this file "I" is Claude, who wrote it, and "you" is Cyrus.

## Using it

At home or on Tailscale.

**From a phone, or any browser:** open https://ocr.dawnfire.casa, pick a PDF, press
Send. Once it's sent you can close the page and come back to the same address. The
result is kept for a day, or until the pod restarts.

**From a terminal:** put this in your shell's config.

```sh
# ocr scan.pdf              -> scan-ocr.pdf
# ocr carta.pdf lang=spa
ocr() {
  local out="${1%.pdf}-ocr.pdf"
  if curl --fail-with-body --silent --show-error -T "$1" -o "$out.part" \
      "https://ocr.dawnfire.casa/ocr${2:+?$2}"; then
    mv "$out.part" "$out" && echo "$out"
  else
    [ -f "$out.part" ] && cat "$out.part" && rm "$out.part"
    return 1
  fi
}
```

It waits until the PDF is done. Ctrl-C stops the work on the cluster too.

## Options

Join them with `&`, as in `ocr old.pdf 'lang=spa&mode=redo'`.

| Option | Values |
|---|---|
| `lang` | `eng+spa` unless you say otherwise. Also `deu`, `fra`, `por` and `chi_sim`. If you know it's all Spanish, say `spa` |
| `mode` | `skip` (the default) leaves pages that already have text alone. `redo` replaces an old, bad OCR layer. `force` reads every page afresh as a picture, which makes a normal PDF's crisp text into a picture too |
| `straighten=1` | turns sideways pages and straightens crooked ones. Not with `redo` |

## What to expect

- **Speed:** a dense two-column page at 300 dpi took 20 to 25 seconds at the half core
  it's allowed, on the machine I tested on. A 30-page paper is 10 to 13 minutes.
  Babbage may be faster or slower.
- **One at a time.** Others wait in line, up to 20.
- **Limits:** 200 MB a file, 8 GB of scratch space (roughly 400 color pages at 300
  dpi) and 6 hours. Past those you get a message, not a crash.
- **Accents:** in my Spanish test it read "lingüística" as "lingúística". Everything
  else in that sample was right.
- **It refuses** PDFs that need a password, and digitally signed ones, because
  changing them breaks the signature.
- **Slow connections:** Traefik drops any upload that takes over a minute. That only
  matters for a big scan sent from your phone away from home. If it bites, raise
  `respondingTimeouts.readTimeout` for `websecure` in `terraform/06-traefik`.

## Why half a core

Babbage crashed on December 27 while zotero-mcp's index was running at 2 cores. OCR
is that kind of work: steady, and hours of it for a book. Half a core is what
zotero-mcp has now. It's my guess at "gentle enough", not a measured limit.

## Which machine it runs on

It needs CPU, no volume, and scratch space on whatever machine it's on: usually very
little, about 20 MB a page while it reads a color scan. So it prefers a machine that
is neither storage (Babbage, Turing) nor the kiosk (Gaius), going by the
`dawnfire.casa/storage` and `dawnfire.casa/kiosk` labels in Ansible's `host_vars`. If
there isn't one, it takes what there is, which today is Babbage.

Pods don't move by themselves, so once Aida or Kabandha joins:

```sh
kubectl -n ocrmypdf rollout restart deploy/ocrmypdf
```

Then raise `limits.cpu` in `deployment.yaml` to `1000m`, which makes it about twice as
fast. More than that does nothing, because it reads one page at a time.

## Who can use it

Anyone on your network or tailnet: there's no login, like GROBID. Nothing lists what's
been sent, and a result can only be fetched with the long random id in its address.
Its log has no file names.

OCRmyPDF's authors say not to offer it to the public, because a hostile PDF might get
at whatever it runs on. So the pod can't reach the internet, your network or the rest
of the cluster, and has nothing of yours but the PDFs you sent. Keep it off the
Cloudflare tunnel.

## Other ways I looked at

| | From the phone | From a terminal | Why not |
|---|---|---|---|
| **This** | yes | yes | |
| OCRmyPDF's own demo page | yes | no | "intended for demonstration or development", its docs say |
| Stirling-PDF | yes | yes | dozens of other PDF tools, and at least 4 GB of memory |
| A folder that gets watched | with a file-sharing app | yes | there's no shared folder on the cluster yet; possible once Turing has the big drives |
| `kubectl run` with the plain image | no | yes | nothing to install, but it needs kubectl set up wherever you are |

Nothing already running does this. GROBID pulls the structure out of papers that
already have text. xteiro's OCR goes through Mistral and ends up in an ebook, not in
your PDF.

## Updating

Renovate proposes new versions.
