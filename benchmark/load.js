import { check } from 'k6';
import { SharedArray } from 'k6/data';
import exec from 'k6/execution';
import http from 'k6/http';

const baseUrl = __ENV.BASE_URL || 'http://127.0.0.1:8000';
const vus = Number(__ENV.VUS || 1);
const duration = __ENV.DURATION || '20s';
const repetition = Number(__ENV.REPETITION || 1);
const samples = new SharedArray('MNIST test images', () => {
  return JSON.parse(open('../examples/mnist-test-samples.json')).map((image) => {
    const id = `mnist-test-${image.index}`;
    const payload = JSON.stringify({
      id,
      inputs: [{
        name: 'Input3',
        shape: [1, 1, 28, 28],
        datatype: 'FP32',
        data: image.pixels.flat().map((pixel) => pixel / 255),
      }],
    });
    return { id, label: image.label, payload };
  });
});

export const options = {
  scenarios: {
    inference: {
      executor: 'constant-vus',
      vus,
      duration,
      gracefulStop: '5s',
    },
  },
  summaryTrendStats: ['med', 'p(95)', 'p(99)'],
  thresholds: {
    http_req_failed: ['rate==0'],
    checks: ['rate==1'],
  },
};

function matchesPrediction(response, sample) {
  if (response.status !== 200) return false;
  let result;
  try {
    result = response.json();
  } catch (_) {
    return false;
  }
  const output = result?.outputs?.[0];
  return result?.id === sample.id &&
    result.model_name === 'mnist' &&
    result.model_version === '1' &&
    result.outputs?.length === 1 &&
    output?.name === 'Plus214_Output_0' &&
    output.datatype === 'FP32' &&
    output.shape?.length === 2 &&
    output.shape[0] === 1 &&
    output.shape[1] === 10 &&
    Array.isArray(output.data) &&
    output.data.length === 10 &&
    output.data.every(Number.isFinite) &&
    output.data.indexOf(Math.max(...output.data)) === sample.label;
}

export default function () {
  const sample = samples[exec.scenario.iterationInTest % samples.length];
  const result = http.post(`${baseUrl}/v2/models/mnist/infer`, sample.payload, {
    headers: { 'Content-Type': 'application/json' },
    timeout: '5s',
  });
  check(result, { 'valid prediction': (response) => matchesPrediction(response, sample) });
}

export function handleSummary(data) {
  const requests = data.metrics.http_reqs.values;
  const latency = data.metrics.http_req_duration.values;
  const failed = data.metrics.http_req_failed.values;
  const checks = data.metrics.checks.values;
  const summary = {
    vus,
    repetition,
    duration,
    requests: requests.count,
    requests_per_second: requests.rate,
    p50_ms: latency.med,
    p95_ms: latency['p(95)'],
    p99_ms: latency['p(99)'],
    http_errors: failed.passes,
    invalid_predictions: checks.fails,
  };
  const rendered = JSON.stringify(summary, null, 2) + '\n';
  const outputs = { stdout: rendered };
  if (__ENV.RESULT_PATH) outputs[__ENV.RESULT_PATH] = rendered;
  return outputs;
}
