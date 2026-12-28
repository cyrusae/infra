# grobid

> **Replaced by [`apps/grobid`](../../apps/grobid). Don't apply or destroy this module.** Flux runs GROBID now, in the same `grobid` namespace this module manages. Applying it would fight Flux over that namespace, its volume and its Ingress; destroying it could delete them.

GROBID turns PDFs of papers into structured XML (TEI).

## What changed when it moved

| | This module (old) | `apps/grobid` (running) |
| --- | --- | --- |
| Image | `grobid/grobid:0.8.2-full`, deep-learning models | `grobid/grobid:0.8.2-crf`, the lightweight one |
| Runs on | The GPU, on a node labelled `gpu=true` | The CPU |
| Kind | StatefulSet (`grobid-0`) | Deployment (`grobid`) |
| Volume | 15Gi | 5Gi |
| Address | `https://grobid.dawnfire.casa`, and its own LAN address | `https://grobid.dawnfire.casa` only |

Both the API and the web page are at that address:

```bash
curl https://grobid.dawnfire.casa/api/isalive
curl -F "input=@paper.pdf" https://grobid.dawnfire.casa/api/processFulltextDocument > paper.tei.xml
```

## If you want the GPU version back

It's staged in Flux, not here: the comments in `apps/grobid/gpu-patch.yaml` and `apps/grobid/kustomization.yaml` list what has to be true first. GPU support in the cluster is `../07-nvidia-gpu/`.

This module's `grobid.yaml` settings (in `main.tf`) are the main reason to keep the folder until then. They were written for the `-full` image and don't work with the `-crf` one. The old GPU tuning notes are in this file's git history.

GROBID's own docs: <https://grobid.readthedocs.io/>
