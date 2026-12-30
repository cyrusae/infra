# Alert when a node has been logged out of Tailscale.
#
# Each node restarts Tailscale by itself when it's stuck offline
# (ansible/roles/tailscale/files/tailscale-watchdog). A restart can't fix a
# login that ended, so for that the same check writes a small file, which
# node-exporter publishes through the folder set in node-updates.tf.
#
# A node that hasn't had the Ansible run yet has no number, and no alert.
locals {
  node_tailscale_values = yamlencode({
    additionalPrometheusRulesMap = {
      homelab-tailscale-rules = {
        groups = [
          {
            name = "homelab.tailscale"
            rules = [
              {
                alert = "TailscaleNeedsLogin"
                # The join adds nodename, since instance is only an IP address.
                expr   = "(node_tailscale_needs_login == 1) * on (instance) group_left (nodename) node_uname_info"
                for    = "10m"
                labels = { severity = "warning" }
                annotations = {
                  summary     = "{{ $labels.nodename }} is logged out of Tailscale"
                  description = "Its key expired, or it was removed or logged out. On the node itself or over the LAN, run `sudo tailscale up`. It prints either a login link or a longer command that keeps the node's settings; run that one and open its link. Don't use `tailscale login`, which drops the exit node and subnet routes. To stop the key expiring again: Tailscale admin console, Machines, {{ $labels.nodename }}, Disable key expiry."
                }
              }
            ]
          }
        ]
      }
    }
  })
}
