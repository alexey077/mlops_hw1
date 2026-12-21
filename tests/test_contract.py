import argparse
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from math import isfinite, prod
from pathlib import Path
import random
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import unittest


BASE_URL = "http://127.0.0.1:8000"
MODEL = "/v2/models/mnist"
EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def request(path, payload=None, *, raw=None):
    body = json.dumps(payload).encode() if payload is not None else raw
    headers = {"Content-Type": "application/json"} if body is not None else {}
    try:
        response = urlopen(Request(BASE_URL + path, data=body, headers=headers), timeout=10)
    except HTTPError as error:
        response = error
    with response:
        raw_body = response.read()
        return response.code, json.loads(raw_body) if raw_body else None


def nested_image(data):
    return [[[data[start:start + 28] for start in range(0, len(data), 28)]]]


class InferenceContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.example = json.loads((EXAMPLES / "digit-7.json").read_text())
        status, cls.metadata = request(MODEL)
        if status != 200:
            raise AssertionError(f"Model metadata returned HTTP {status}: {cls.metadata}")
        cls.input, = cls.metadata["inputs"]
        cls.output, = cls.metadata["outputs"]

    def assert_prediction(self, payload, path=MODEL, *, digit=None):
        status, body = request(path + "/infer", payload)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["model_name"], "mnist")
        self.assertEqual(body["model_version"], "1")
        self.assertEqual(body.get("id"), payload.get("id"))
        output, = body["outputs"]
        self.assertEqual({key: output[key] for key in self.output}, self.output)
        scores = output["data"]
        self.assertEqual(len(scores), prod(self.output["shape"]))
        self.assertTrue(all(type(value) in (float, int) and isfinite(value) for value in scores))
        if digit is not None:
            self.assertEqual(max(range(len(scores)), key=scores.__getitem__), digit)
        return scores

    def test_health_and_metadata(self):
        for path in ("/v2/health/live", "/v2/health/ready"):
            with self.subTest(path=path):
                self.assertEqual(request(path), (200, {"live": True}))
        for path in (MODEL + "/ready", MODEL + "/versions/1/ready"):
            with self.subTest(path=path):
                self.assertEqual(request(path), (200, {"name": "mnist", "ready": True}))
        status, server = request("/v2")
        self.assertEqual(status, 200)
        self.assertEqual(set(server), {"name", "version", "extensions"})
        self.assertEqual(request(MODEL + "/versions/1"), (200, self.metadata))
        self.assertEqual(self.metadata["versions"], ["1"])
        self.assertEqual(self.metadata["platform"], "onnx_onnxv1")
        self.assertEqual(self.input, {"name": "Input3", "datatype": "FP32", "shape": [1, 1, 28, 28]})
        self.assertEqual(self.output, {"name": "Plus214_Output_0", "datatype": "FP32", "shape": [1, 10]})

    def test_real_digit_and_nested_input(self):
        flat_scores = self.assert_prediction(self.example, digit=7)
        self.assertEqual(self.assert_prediction({**self.example, "outputs": []}, digit=7), flat_scores)
        nested = deepcopy(self.example)
        del nested["id"]
        del nested["outputs"]
        tensor = nested["inputs"][0]
        tensor["data"] = nested_image(tensor["data"])
        self.assertEqual(self.assert_prediction(nested, MODEL + "/versions/1", digit=7), flat_scores)

    def test_real_samples_cover_all_digits(self):
        samples = json.loads((EXAMPLES / "mnist-test-samples.json").read_text())
        for digit in range(10):
            with self.subTest(digit=digit):
                self.assertEqual(sum(sample["label"] == digit for sample in samples), 3)

        for sample in samples:
            with self.subTest(index=sample["index"], label=sample["label"]):
                pixels = [pixel / 255 for row in sample["pixels"] for pixel in row]
                payload = {
                    "id": f"mnist-test-{sample['index']}",
                    "inputs": [{**self.input, "data": pixels}],
                    "outputs": [{"name": self.output["name"]}],
                }
                self.assert_prediction(payload, digit=sample["label"])

    def test_generated_inputs_from_metadata(self):
        rng = random.Random(10431)
        count = prod(self.input["shape"])
        data = [[0.0] * count, [1.0] * count]
        data.extend([rng.uniform(-2.0, 2.0) for _ in range(count)] for _ in range(40))
        data.extend([rng.randrange(256) / 255 for _ in range(count)] for _ in range(40))
        payloads = [
            {
                "id": f"generated-{index}",
                "inputs": [{**self.input, "data": nested_image(pixels) if index % 2 else pixels}],
            }
            for index, pixels in enumerate(data)
        ]
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(self.assert_prediction, payloads))
        self.assertNotEqual(results[0], results[1], "Different images should change the scores")

    def test_invalid_tensor_data(self):
        template = [0] * prod(self.input["shape"])
        cases = [
            {"name": "unknown"},
            {"datatype": "INT32"},
            {"shape": [28, 28]},
            {"shape": [1, True, 28, 28]},
            {"shape": [1, 1, 28.0, 28]},
            {"data": template[:-1]},
            {"data": template + [0]},
            {"data": [template]},
            {"data": [[template], [1]]},
        ]
        cases.extend({"data": template[:-1] + [value]} for value in
                     ("0", True, None, float("nan"), float("inf"), 1e40, 10**500))
        for index, fields in enumerate(cases):
            with self.subTest(case=index):
                status, body = request(MODEL + "/infer", {"inputs": [{**self.input, "data": template, **fields}]})
                self.assertEqual(status, 400, body)
                self.assertIsInstance(body["error"], str)

    def test_invalid_request_and_missing_model(self):
        for path, payload, expected in (
            (MODEL + "/infer", {}, 400),
            (MODEL + "/infer", {"inputs": []}, 400),
            (MODEL + "/infer", {**self.example, "inputs": self.example["inputs"] * 2}, 400),
            (MODEL + "/infer", {**self.example, "outputs": [{"name": "unknown"}]}, 400),
            (MODEL + "/infer", {**self.example, "outputs": self.example["outputs"] * 2}, 400),
            (MODEL + "/infer", {**self.example, "id": 123}, 400),
            ("/v2/models/unknown", None, 404),
            (MODEL + "/versions/2/ready", None, 404),
            (MODEL + "/versions/2/infer", self.example, 404),
        ):
            with self.subTest(path=path, expected=expected):
                status, body = request(path, payload)
                self.assertEqual(status, expected, body)
                self.assertIsInstance(body["error"], str)
        status, body = request(MODEL + "/infer", raw=b"{")
        self.assertEqual(status, 400)
        self.assertIsInstance(body["error"], str)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--base-url", default=BASE_URL)
    options = cli.parse_args()
    BASE_URL = options.base_url.rstrip("/")
    unittest.main(argv=[__file__], verbosity=2)
