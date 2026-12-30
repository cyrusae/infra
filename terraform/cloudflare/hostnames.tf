# Every hostname on the tunnel. One entry makes its Access application, its
# tunnel rule and its DNS record, in that order.
#
#   policy  who Cloudflare lets through. There is no value for "anyone".
#             claude_portal  the Claude MCP portal, by service token; no browser
#             owner          you, by a one-time PIN
#   tunnel  where the DNS record points.
#             old  the hand-made tunnel (/etc/cloudflared/config.yml on Babbage)
#             new  the tunnel made here (apps/cloudflared)
#
# Moving a hostname is changing old to new; changing it back undoes the move.
# Don't delete an entry to undo a move: that deletes its Access application.

locals {
  zone = "dawnfire.casa"

  hostnames = {
    mcp-zotero  = { policy = "claude_portal", tunnel = "old" }
    belt        = { policy = "owner", tunnel = "old" }
    mcp-grafana = { policy = "claude_portal", tunnel = "old" }
    mcp-k8s     = { policy = "claude_portal", tunnel = "old" }

    # When infra PR #62 is merged and its hostname is set up:
    # mcp-tesserae = { policy = "claude_portal", tunnel = "old" }
  }
}
