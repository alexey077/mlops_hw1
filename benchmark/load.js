import http from 'k6/http';
import { check } from 'k6';

const payload = open('../examples/digit-7.json');

export const options = {
  scenarios: {
    inference: {
      executor: 'constant-vus',
      vus: Number(__ENV.VUS || 1),
      duration: __ENV.DURATION || '20s',
      gracefulStop: '3s',
    },
  },
  summaryTrendStats: ['med', 'p(95)', 'p(99)'],
  thresholds: {
    http_req_failed: ['rate==0'],
    checks: ['rate==1'],
  },
};

export default function () {
  const baseUrl = __ENV.BASE_URL || 'http://127.0.0.1:8000';
  const result = http.post(baseUrl + '/v2/models/mnist/infer', payload, {
    headers: { 'Content-Type': 'application/json' },
    timeout: '5s',
  });
  check(result, {
    'HTTP 200': (response) => response.status === 200,
    'correct model output': (response) => {
      if (response.status !== 200) return false;
      const result = response.json();
      const output = result.outputs?.[0];
      return result.id === 'example-digit-7' &&
        output?.name === 'Plus214_Output_0' &&
        output.datatype === 'FP32' &&
        output.shape?.[0] === 1 &&
        output.shape?.[1] === 10 &&
        output.data?.length === 10 &&
        output.data.every(Number.isFinite) &&
        output.data.indexOf(Math.max(...output.data)) === 7;
    },
  });
}

export function handleSummary(data) {
  const requests = data.metrics.http_reqs.values;
  const duration = data.metrics.http_req_duration.values;
  const failed = data.metrics.http_req_failed.values;
  const checks = data.metrics.checks.values;
  const summary = {
    vus: Number(__ENV.VUS || 1),
    duration: __ENV.DURATION || '20s',
    requests: requests.count,
    requests_per_second: requests.rate,
    p50_ms: duration.med,
    p95_ms: duration['p(95)'],
    p99_ms: duration['p(99)'],
    http_error_rate: failed.rate,
    check_failure_rate: 1 - checks.rate,
  };
  const rendered = JSON.stringify(summary, null, 2) + '\n';
  const outputs = { stdout: rendered };
  if (__ENV.RESULT_PATH) outputs[__ENV.RESULT_PATH] = rendered;
  return outputs;
}
