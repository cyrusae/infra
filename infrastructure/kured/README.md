# kured

Reboots workers that are waiting for a reboot after an update, so a new kernel doesn't sit unused. kured is short for Kubernetes Reboot Daemon.

Between 10 AM and 1 PM, each worker checks about once an hour whether Ubuntu has asked for a reboot. If so, it empties itself (pods move to other nodes), reboots, and takes pods again. One node at a time, with 5 minutes in between, and at most one reboot per node per day.

**Control-plane nodes are never touched**, so Babbage stays with `ansible/ops-reboot.yml`. Every setting has its reason in `helmrelease.yaml`.

## What keeps it from making things worse

It skips a reboot, and tries again later, when:

- any other node is down (the `KubeNodeNotReady` alert, from its first minute)
- another node is mid-reboot, or never came back from one
- Prometheus doesn't answer
- the node can't be emptied within 10 minutes, for example because it has the last healthy copy of a Longhorn volume

A node that's been skipped for more than 3 days sets off the `NodeRebootRequired` alert, if that's been applied from `terraform/08-prometheus-grafana`.

## Hold a node back

In `ansible/inventory/host_vars/<node>.yml`, quoted:

```yaml
k3s_node_labels:
  dawnfire.casa/auto-reboot: "false"
```

The next `site-k3s.yml` run applies it. For right now, or to undo it (removing the line doesn't remove the label):

```bash
kubectl label node <node> dawnfire.casa/auto-reboot=false
kubectl label node <node> dawnfire.casa/auto-reboot-
```

**Putting a laptop away for a while?** Run `kubectl cordon <node>` first. A node that's down and not cordoned holds up reboots everywhere else.

## Look at it

```bash
kubectl -n kured get pods -o wide     # one per worker, none on Babbage
kubectl -n kured logs ds/kured        # why it did or didn't reboot
```

Past reboots are in Grafana: Explore, Loki, `{namespace="kured"} |= "Triggering reboot"`.

To watch it work once, on a laptop that has been up for a day: `sudo touch /run/reboot-required`, then wait for the window.

## A node didn't come back

kured holds a lock for that node, so nothing else reboots. That's on purpose. Get the node back up, and it releases the lock itself.

If it's gone for good, delete the node, then the lock:

```bash
kubectl delete node <node>
kubectl -n kured annotate ds kured weave.works/kured-node-lock-
```

## When there are three control-plane nodes

Then one can be down without losing the cluster, and kured could look after them too. Remove the `node-role.kubernetes.io/control-plane` line from the affinity in `helmrelease.yaml`, and decide about Babbage separately: with its faulty CPU core and Longhorn's disk, `auto-reboot: "false"` may still suit it.
