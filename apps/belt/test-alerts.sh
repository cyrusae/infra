#!/bin/sh
# Check this folder's alerts: that Prometheus accepts them, and that each fires
# when it should and stays quiet when it shouldn't (alerts.test.yaml).
#
#   apps/belt/test-alerts.sh
#
# Needs only Docker. promtool reads plain rule files, so the rules are first
# lifted out of the PrometheusRule objects.
set -eu
cd "$(dirname "$0")"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

for file in prometheusrule.yaml monitoring.yaml; do
  docker run --rm -i mikefarah/yq:4 \
    'select(.kind == "PrometheusRule") | {"groups": .spec.groups}' \
    < "$file" > "$work/$file"
done
cp alerts.test.yaml "$work/"

docker run --rm -v "$work:/t:ro" -w /t --entrypoint promtool prom/prometheus:latest \
  check rules prometheusrule.yaml monitoring.yaml
docker run --rm -v "$work:/t:ro" -w /t --entrypoint promtool prom/prometheus:latest \
  test rules alerts.test.yaml
