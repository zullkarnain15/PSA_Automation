"""Lazy, CPU-only MODNet inference foundation for portrait matting."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from time import perf_counter
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from PIL import Image


from psa_automation.ai.registry import AIModelRegistry, get_ai_model_registry
from psa_automation.ai.runtime import create_cpu_session, numpy_module


MODEL_TASK = "portrait_matting"
MODEL_INPUT_SIZE = 512
MODEL_STRIDE = 32


class ModelCompatibilityError(RuntimeError):
    """Raised when the registered MODNet artifact cannot run with this runtime."""


class ModNetRuntime:
    """One lazily loaded ONNX Runtime CPU session.

    Importing this module does not import NumPy or ONNX Runtime and does not
    load the model. The first call to :meth:`load` or :meth:`infer_alpha` does
    that work, keeping the existing PSA startup path unchanged.
    """

    def __init__(
        self,
        model_id: str | None = None,
        *,
        registry: AIModelRegistry | None = None,
    ) -> None:
        self.registry = registry or get_ai_model_registry()
        self.model_id = model_id or self.registry.default_model_id(MODEL_TASK)
        self._session: Any | None = None
        self.load_seconds: float | None = None

    @property
    def model_path(self) -> Path:
        return self.registry.model_path(self.model_id, verify=False)

    @property
    def is_loaded(self) -> bool:
        return self._session is not None

    def load(self) -> Any:
        if self._session is not None:
            return self._session
        model_path = self.registry.model_path(self.model_id, verify=True)
        if not model_path.is_file():
            raise FileNotFoundError(f"MODNet model not found: {model_path}")

        started = perf_counter()
        try:
            session = create_cpu_session(model_path)
            self._validate_model_contract(session)
        except Exception as exc:
            raise ModelCompatibilityError(
                f"AI model '{self.model_id}' at {model_path} is not compatible with "
                "the bundled ONNX Runtime CPU engine. Restore a model with the "
                "registered input/output contract."
            ) from exc
        self._session = session
        self.load_seconds = perf_counter() - started
        return session

    @staticmethod
    def _validate_model_contract(session: Any) -> None:
        inputs = session.get_inputs()
        outputs = session.get_outputs()
        if len(inputs) != 1 or len(outputs) != 1:
            raise RuntimeError("Expected MODNet to have exactly one input and one output.")
        if inputs[0].type != "tensor(float)" or outputs[0].type != "tensor(float)":
            raise RuntimeError("Expected MODNet input and output tensors to be float32.")
        if len(inputs[0].shape) != 4 or len(outputs[0].shape) != 4:
            raise RuntimeError("Expected MODNet input and output tensors to be NCHW.")
        if inputs[0].shape[1] != 3 or outputs[0].shape[1] != 1:
            raise RuntimeError("Expected MODNet RGB input and single-channel alpha output.")

    @staticmethod
    def _inference_size(width: int, height: int) -> tuple[int, int]:
        if max(width, height) < MODEL_INPUT_SIZE or min(width, height) > MODEL_INPUT_SIZE:
            scale = MODEL_INPUT_SIZE / min(width, height)
            width = round(width * scale)
            height = round(height * scale)
        width = max(MODEL_STRIDE, width - width % MODEL_STRIDE)
        height = max(MODEL_STRIDE, height - height % MODEL_STRIDE)
        return width, height

    def preprocess(self, image: Image.Image) -> Any:
        """Convert a Pillow image to MODNet's normalized NCHW float32 input."""

        from PIL import Image

        np = numpy_module()
        rgb = image.convert("RGB")
        target_size = self._inference_size(*rgb.size)
        resized = rgb.resize(target_size, Image.Resampling.BILINEAR)
        array = np.asarray(resized, dtype=np.float32) / np.float32(255.0)
        array = (array - np.float32(0.5)) / np.float32(0.5)
        return np.transpose(array, (2, 0, 1))[None, ...]

    def infer_alpha(self, image: Image.Image) -> tuple[Image.Image, float]:
        """Return an original-size Pillow alpha mask and inference duration."""

        from PIL import Image

        np = numpy_module()
        session = self.load()
        tensor = self.preprocess(image)
        started = perf_counter()
        result = session.run(
            [session.get_outputs()[0].name],
            {session.get_inputs()[0].name: tensor},
        )[0]
        inference_seconds = perf_counter() - started

        if result.ndim != 4 or result.shape[0] != 1 or result.shape[1] != 1:
            raise RuntimeError(f"Unexpected MODNet alpha shape: {result.shape!r}")
        alpha = np.nan_to_num(result[0, 0], nan=0.0, posinf=1.0, neginf=0.0)
        alpha = np.clip(alpha, 0.0, 1.0)
        alpha_u8 = np.rint(alpha * np.float32(255.0)).astype(np.uint8)
        mask = Image.fromarray(alpha_u8, mode="L")
        return mask.resize(image.size, Image.Resampling.BILINEAR), inference_seconds

    def remove_background(self, image: Image.Image) -> tuple[Image.Image, float]:
        """Apply the inferred matte to an RGBA copy of ``image``."""

        rgba = image.convert("RGBA")
        alpha, inference_seconds = self.infer_alpha(image)
        rgba.putalpha(alpha)
        return rgba, inference_seconds


@lru_cache(maxsize=None)
def get_modnet_runtime(model_id: str | None = None) -> ModNetRuntime:
    """Return the process-wide reusable runtime without loading it eagerly."""

    return ModNetRuntime(model_id=model_id)
