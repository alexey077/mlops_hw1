#!/usr/bin/env bash
set -euo pipefail

image=${1:?Usage: bash scripts/check_image.sh IMAGE}
container=mnist
base_url=http://127.0.0.1:8000

size=$(docker image inspect "$image" --format '{{.Size}}')
printf 'Local image size: %s bytes\n' "$size"
test "$size" -lt 1000000000

docker run --detach --name "$container" --cpus=4 --memory=16g \
  -p 127.0.0.1:8000:8000 "$image"
limits=$(docker inspect --format '{{.HostConfig.NanoCpus}} {{.HostConfig.Memory}}' "$container")
test "$limits" = '4000000000 17179869184'

for attempt in {1..30}; do
  if curl --fail --silent --max-time 2 --output /dev/null "$base_url/v2/health/ready"; then
    printf 'MNIST API is ready after %s readiness probe(s).\n' "$attempt"
    python3 tests/test_contract.py --base-url "$base_url"
    exit
  fi
  if [[ "$(docker inspect --format '{{.State.Running}}' "$container")" != true ]]; then
    printf 'MNIST container exited before becoming ready.\n' >&2
    exit 1
  fi
  sleep 1
done

printf 'MNIST API did not become ready within 30 probes.\n' >&2
exit 1
