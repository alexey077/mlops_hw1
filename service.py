from contextlib import asynccontextmanager
from dataclasses import dataclass
from math import prod
from pathlib import Path
from typing import Any

import numpy as np
import onnx
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from onnx.reference import ReferenceEvaluator
from pydantic import BaseModel, ConfigDict
from starlette.exceptions import HTTPException as StarletteHTTPException

MODEL_NAME = "mnist"
MODEL_VERSION = "1"
SERVER_VERSION = "1.0.0"
MODEL_PATH = Path(__file__).resolve().parent / "models" / "mnist-12.onnx"


@dataclass(frozen=True)
class TensorSpec:
    name: str
    shape: tuple[int, ...]

    @classmethod
    def from_onnx(cls, value: onnx.ValueInfoProto) -> "TensorSpec":
        tensor = value.type.tensor_type
        shape = tuple(dimension.dim_value for dimension in tensor.shape.dim)
        if tensor.elem_type != onnx.TensorProto.FLOAT or not shape or min(shape) < 1:
            raise RuntimeError(f"Expected a fixed-shape FP32 tensor for {value.name}")
        return cls(value.name, shape)

    def metadata(self) -> dict[str, Any]:
        return {"name": self.name, "datatype": "FP32", "shape": list(self.shape)}


class InferenceInput(BaseModel):
    model_config = ConfigDict(strict=True)

    name: str
    shape: list[int]
    datatype: str
    data: list[Any]
    parameters: dict[str, str | int | bool] | None = None

    def as_array(self, spec: TensorSpec) -> np.ndarray:
        if self.name != spec.name:
            raise HTTPException(400, f"Expected input named {spec.name}")
        if self.datatype != "FP32" or tuple(self.shape) != spec.shape:
            raise HTTPException(400, f"Expected FP32 input with shape {list(spec.shape)}")

        try:
            values = np.asarray(self.data, dtype=object)
        except (TypeError, ValueError, RecursionError) as error:
            raise HTTPException(400, "Invalid tensor data") from error
        if values.shape not in ((prod(spec.shape),), spec.shape):
            raise HTTPException(400, "Tensor data does not match the declared shape")
        if any(type(value) not in (float, int) for value in values.flat):
            raise HTTPException(400, "FP32 tensor data must contain only JSON numbers")
        try:
            with np.errstate(over="ignore", invalid="ignore"):
                result = values.astype(np.float32).reshape(spec.shape)
        except (OverflowError, ValueError) as error:
            raise HTTPException(400, "Tensor data is outside the FP32 range") from error
        if not np.isfinite(result).all():
            raise HTTPException(400, "Tensor data must contain only finite FP32 values")
        return result


class RequestedOutput(BaseModel):
    model_config = ConfigDict(strict=True)

    name: str
    parameters: dict[str, str | int | bool] | None = None


class InferenceRequest(BaseModel):
    model_config = ConfigDict(strict=True)

    inputs: list[InferenceInput]
    id: str | None = None
    parameters: dict[str, str | int | bool] | None = None
    outputs: list[RequestedOutput] | None = None


@dataclass(frozen=True)
class DigitModel:
    evaluator: ReferenceEvaluator
    input: TensorSpec
    output: TensorSpec

    @classmethod
    def load(cls) -> "DigitModel":
        graph = onnx.load(MODEL_PATH, load_external_data=False)
        onnx.checker.check_model(graph)
        input_tensor, = graph.graph.input
        output_tensor, = graph.graph.output
        model = cls(
            ReferenceEvaluator(graph),
            TensorSpec.from_onnx(input_tensor),
            TensorSpec.from_onnx(output_tensor),
        )
        calibration = np.zeros(model.input.shape, dtype=np.float32)
        if not np.isfinite(model.predict(calibration)).all():
            raise RuntimeError("The ONNX model returned invalid scores during startup")
        return model

    def predict(self, values: np.ndarray) -> np.ndarray:
        with np.errstate(over="ignore", invalid="ignore"):
            result, = self.evaluator.run(None, {self.input.name: values})
        if result.shape != self.output.shape or result.dtype != np.float32:
            raise RuntimeError("The ONNX output differs from the model metadata")
        return result


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.model = DigitModel.load()
    yield


app = FastAPI(title="MNIST Open Inference Protocol", version=SERVER_VERSION, lifespan=lifespan)


@app.exception_handler(StarletteHTTPException)
async def http_error(_request: Request, error: StarletteHTTPException) -> JSONResponse:
    return JSONResponse({"error": str(error.detail)}, status_code=error.status_code, headers=error.headers)


@app.exception_handler(RequestValidationError)
async def validation_error(_request: Request, error: RequestValidationError) -> JSONResponse:
    problem = error.errors()[0]
    location = ".".join(str(part) for part in problem["loc"])
    return JSONResponse({"error": f"{location}: {problem['msg']}"}, status_code=400)


def get_model(request: Request, model_name: str, model_version: str | None) -> DigitModel:
    if model_name != MODEL_NAME or model_version not in (None, MODEL_VERSION):
        raise HTTPException(404, "Model or model version not found")
    return request.app.state.model


@app.get("/v2")
def server_metadata() -> dict[str, Any]:
    return {"name": "mnist-inference", "version": SERVER_VERSION, "extensions": []}


@app.get("/v2/health/live")
@app.get("/v2/health/ready")
def server_health() -> dict[str, bool]:
    return {"live": True}


@app.get("/v2/models/{model_name}/ready")
@app.get("/v2/models/{model_name}/versions/{model_version}/ready")
def model_ready(request: Request, model_name: str, model_version: str | None = None) -> dict[str, Any]:
    get_model(request, model_name, model_version)
    return {"name": MODEL_NAME, "ready": True}


@app.get("/v2/models/{model_name}")
@app.get("/v2/models/{model_name}/versions/{model_version}")
def model_metadata(request: Request, model_name: str, model_version: str | None = None) -> dict[str, Any]:
    model = get_model(request, model_name, model_version)
    return {
        "name": MODEL_NAME,
        "versions": [MODEL_VERSION],
        "platform": "onnx_onnxv1",
        "inputs": [model.input.metadata()],
        "outputs": [model.output.metadata()],
    }


@app.post("/v2/models/{model_name}/infer")
@app.post("/v2/models/{model_name}/versions/{model_version}/infer")
def infer(
    request: Request,
    body: InferenceRequest,
    model_name: str,
    model_version: str | None = None,
) -> dict[str, Any]:
    model = get_model(request, model_name, model_version)
    if len(body.inputs) != 1:
        raise HTTPException(400, "Expected one input tensor")
    if body.outputs and [output.name for output in body.outputs] != [model.output.name]:
        raise HTTPException(400, f"Expected one output named {model.output.name}")
    values = body.inputs[0].as_array(model.input)
    scores = model.predict(values)
    if not np.isfinite(scores).all():
        raise HTTPException(400, "Input values exceed the model's numerical range")
    response = {
        "model_name": MODEL_NAME,
        "model_version": MODEL_VERSION,
        "outputs": [{**model.output.metadata(), "data": scores.ravel().tolist()}],
    }
    if body.id is not None:
        response["id"] = body.id
    return response
