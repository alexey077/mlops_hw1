#!/usr/bin/env bash
set -euo pipefail

results_dir=${1:?Usage: bash benchmark/run.sh RESULTS_DIRECTORY}
mkdir -p "$results_dir"
results_dir=$(cd "$results_dir" && pwd -P)
if [[ -n "$(ls -A "$results_dir")" ]]; then
  printf 'Point the benchmark to an empty output directory: %s\n' "$results_dir" >&2
  exit 1
fi

k6_image=grafana/k6:1.6.0
run_k6() {
  timeout --kill-after=5s 40s docker run --rm --network host --user "$(id -u):$(id -g)" \
    --volume "$PWD:/src:ro" --volume "$results_dir:/results" --workdir /src \
    --env VUS="$1" --env DURATION="$2" --env REPETITION="$3" --env RESULT_PATH="$4" \
    "$k6_image" run --quiet benchmark/load.js
}

timeout --kill-after=5s 90s docker pull "$k6_image"
run_k6 1 5s 1 ''

for repetition in 1 2 3; do
  for vus in 1 5 20 50; do
    name="vus-$vus-repeat-$repetition"
    printf 'Benchmark: %s virtual users, repetition %s of 3\n' "$vus" "$repetition"
    run_k6 "$vus" 20s "$repetition" "/results/$name.json" &
    load_pid=$!
    while kill -0 "$load_pid" 2>/dev/null; do
      if ! timeout --kill-after=1s 5s docker stats --no-stream --format '{{json .}}' mnist; then
        printf 'Docker stats did not return a sample.\n' >&2
        sleep 1
      fi
    done > "$results_dir/$name.stats.jsonl"
    wait "$load_pid"
  done
done
