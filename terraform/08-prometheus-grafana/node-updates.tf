# Alert when a node has waited days for a reboot.
#
# Ubuntu's fixes install themselves (ansible/roles/common/tasks/auto_updates.yml),
# but a new kernel or libc does nothing until the node restarts. That role also
# leaves a small file on each node saying whether, and since when, it's waiting.
# node-exporter publishes the file and this rule reads it.
#
# A separate file from alerts.tf and values.tf because it needs a piece of both.
# Helm merges the maps in the three values blocks (main.tf), so nothing here
# replaces what those two set.
locals {
  node_updates_values = yamlencode({
    prometheus-node-exporter = {
      # A list, so Helm replaces the chart's default rather than adding to it.
      # The first two lines are that default (chart 82.0.2); compare them with
      # `helm show values` when chart_version changes.
      extraArgs = [
        "--collector.filesystem.mount-points-exclude=^/(dev|proc|sys|run/containerd/.+|var/lib/docker/.+|var/lib/kubelet/.+)($|/)",
        "--collector.filesystem.fs-types-exclude=^(autofs|binfmt_misc|bpf|cgroup2?|configfs|debugfs|devpts|devtmpfs|fusectl|hugetlbfs|iso9660|mqueue|nsfs|overlay|proc|procfs|pstore|rpc_pipefs|securityfs|selinuxfs|squashfs|sysfs|tracefs|erofs)$",
        # The chart mounts the node's / at /host/root, read-only. A node without
        # this folder sets off NodeTextFileCollectorScrapeError, so run site.yml
        # on every node before applying this.
        "--collector.textfile.directory=/host/root/var/lib/node_exporter/textfile_collector",
      ]
    }

    additionalPrometheusRulesMap = {
      homelab-node-rules = {
        groups = [
          {
            name = "homelab.nodes"
            rules = [
              {
                alert = "NodeRebootRequired"
                # The join adds nodename, since instance is only an IP address.
                expr   = "(time() - node_reboot_required_since_seconds > 3 * 24 * 3600) * on (instance) group_left (nodename) node_uname_info"
                for    = "30m"
                labels = { severity = "warning" }
                annotations = {
                  summary     = "{{ $labels.nodename }} has been waiting {{ $value | humanizeDuration }} for a reboot"
                  description = "Updates are installed that only take effect after a restart. From ansible/: ansible-playbook -i inventory/hosts.ini ops-reboot.yml --ask-vault-pass --limit {{ $labels.nodename }}"
                }
              }
            ]
          }
        ]
      }
    }
  })
}
