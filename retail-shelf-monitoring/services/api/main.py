"""Shelf monitoring API. Run with ``uvicorn services.api.main:app``."""

from __future__ import annotations

import logging
import re
import struct
import threading
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Annotated, Literal

import cv2
import numpy as np
from fastapi import Depends, FastAPI, File, Form, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from PIL import Image
from sqlalchemy.orm import Session

from shelfmon import __version__
from shelfmon.config import Settings, get_settings
from shelfmon.inference.detector import Detector, load_detector
from shelfmon.persistence.database import create_schema, get_db_session, get_engine
from shelfmon.persistence.image_storage import (
    MEDIA_TYPES_BY_EXTENSION,
    ArtifactAlreadyExistsError,
    ImageStorage,
)
from shelfmon.persistence.repository import (
    DEFAULT_ANALYSIS_LIMIT,
    DEFAULT_UNRESOLVED_ALERT_LIMIT,
    MAX_ANALYSIS_LIMIT,
    MAX_UNRESOLVED_ALERT_LIMIT,
    PersistenceRepository,
    normalize_utc,
)
from shelfmon.pipeline import analyze_image
from shelfmon.postprocess.visualize import draw_annotations
from shelfmon.schemas import (
    AlertResponse,
    AnalysisResult,
    ResolveAlertRequest,
)

ALLOWED_CONTENT_TYPES = {"image/jpeg": ".jpg", "image/png": ".png"}
STORE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
AnalysisRunner = Callable[[np.ndarray, str], AnalysisResult]
ImageAnnotator = Callable[[np.ndarray, AnalysisResult], np.ndarray]
logger = logging.getLogger(__name__)


class APIError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message


def get_repository(session: Annotated[Session, Depends(get_db_session)]) -> PersistenceRepository:
    return PersistenceRepository(session)


def get_image_storage(settings: Annotated[Settings, Depends(get_settings)]) -> ImageStorage:
    return ImageStorage(settings.image_dir)


_DETECTOR_LOAD_LOCK = threading.Lock()


@lru_cache(maxsize=1, typed=True)
def _load_detector_cached(
    model_dir: Path,
    model_version: str,
    device: str,
    imgsz: int,
    yolo_end2end: bool,
    yolo_iou: float,
    yolo_max_det: int,
) -> Detector:
    return load_detector(
        model_dir,
        version=model_version,
        device=device,
        imgsz=imgsz,
        end2end=yolo_end2end,
        iou=yolo_iou,
        max_det=yolo_max_det,
    )


def _load_detector(
    model_dir: Path,
    model_version: str,
    device: str,
    imgsz: int,
    yolo_end2end: bool = False,
    yolo_iou: float = 0.6,
    yolo_max_det: int = 1000,
) -> Detector:
    with _DETECTOR_LOAD_LOCK:
        return _load_detector_cached(
            model_dir,
            model_version,
            device,
            imgsz,
            yolo_end2end,
            yolo_iou,
            yolo_max_det,
        )


_load_detector.cache_clear = _load_detector_cached.cache_clear  # type: ignore[attr-defined]
_load_detector.cache_info = _load_detector_cached.cache_info  # type: ignore[attr-defined]


def _analysis_not_ready(_: np.ndarray, __: str) -> AnalysisResult:
    raise APIError(503, "ANALYSIS_NOT_READY", "The analysis model is not available.")


def get_analysis_runner(settings: Annotated[Settings, Depends(get_settings)]) -> AnalysisRunner:
    """Build the real #42 runner while keeping a replaceable API dependency."""
    try:
        detector = _load_detector(
            settings.model_dir,
            settings.model_version,
            settings.device,
            settings.imgsz,
            settings.yolo_end2end,
            settings.yolo_iou,
            settings.yolo_max_det,
        )
    except Exception as exc:
        logger.warning("Analysis model could not be loaded: %s", exc)
        return _analysis_not_ready

    return lambda image, store_id: analyze_image(image, store_id, detector, settings)


def get_image_annotator() -> ImageAnnotator:
    """Provide #42's in-memory renderer through the replaceable API dependency."""
    return lambda image, result: draw_annotations(
        image,
        result.boxes,
        result.gaps,
        fill_rate=result.fill_rate,
        rows=result.rows,
        alert=result.alert,
    )


def _error_response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message}},
    )


def _decode_upload(image_bytes: bytes, max_pixels: int) -> np.ndarray:
    invalid_message = "The uploaded image could not be decoded."
    if not image_bytes:
        raise APIError(422, "INVALID_IMAGE", invalid_message)

    try:
        with Image.open(BytesIO(image_bytes), formats=("JPEG", "PNG")) as header:
            width, height = header.size
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise APIError(413, "IMAGE_TOO_LARGE", "Image dimensions are unsafe.") from exc
    except (EOFError, OSError, struct.error, SyntaxError, ValueError) as exc:
        raise APIError(422, "INVALID_IMAGE", invalid_message) from exc

    if width * height > max_pixels:
        raise APIError(413, "IMAGE_TOO_LARGE", f"Image exceeds the {max_pixels} pixel limit.")
    if Image.MAX_IMAGE_PIXELS is not None and width * height > Image.MAX_IMAGE_PIXELS:
        raise APIError(413, "IMAGE_TOO_LARGE", "Image dimensions are unsafe.")

    try:
        decoded = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
    except cv2.error as exc:
        raise APIError(422, "INVALID_IMAGE", invalid_message) from exc
    if decoded is None:
        raise APIError(422, "INVALID_IMAGE", invalid_message)
    return decoded


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    create_schema(get_engine(settings.database_url))
    yield


app = FastAPI(
    title="Retail Shelf Monitoring API",
    version=__version__,
    description="Analyze shelf photos and manage low-stock alerts.",
    lifespan=lifespan,
)


@app.exception_handler(APIError)
async def handle_api_error(_: Request, exc: APIError) -> JSONResponse:
    return _error_response(exc.status_code, exc.code, exc.message)


@app.exception_handler(RequestValidationError)
async def handle_validation_error(_: Request, __: RequestValidationError) -> JSONResponse:
    return _error_response(422, "VALIDATION_ERROR", "Request fields are invalid.")


@app.exception_handler(Exception)
async def handle_unexpected_error(_: Request, __: Exception) -> JSONResponse:
    return _error_response(500, "INTERNAL_ERROR", "An unexpected server error occurred.")


@app.get("/health", tags=["ops"])
def health() -> dict[str, str]:
    settings = get_settings()
    return {"status": "ok", "version": __version__, "model_version": settings.model_version}


@app.post("/v1/analyze", response_model=AnalysisResult, tags=["analysis"])
def analyze(
    image: Annotated[UploadFile, File(description="JPG or PNG, ≤ 10 MB")],
    store_id: Annotated[str, Form(min_length=1, max_length=64)],
    settings: Annotated[Settings, Depends(get_settings)],
    runner: Annotated[AnalysisRunner, Depends(get_analysis_runner)],
    annotator: Annotated[ImageAnnotator, Depends(get_image_annotator)],
    repository: Annotated[PersistenceRepository, Depends(get_repository)],
    image_storage: Annotated[ImageStorage, Depends(get_image_storage)],
) -> AnalysisResult:
    if image.content_type not in ALLOWED_CONTENT_TYPES:
        raise APIError(415, "UNSUPPORTED_FORMAT", "Only JPG and PNG images are supported.")
    if not STORE_ID_PATTERN.fullmatch(store_id):
        raise APIError(
            422,
            "VALIDATION_ERROR",
            "store_id must contain only letters, digits, '_' or '-'.",
        )

    max_bytes = settings.max_upload_mb * 1024 * 1024
    image_bytes = image.file.read(max_bytes + 1)
    if len(image_bytes) > max_bytes:
        raise APIError(
            413,
            "IMAGE_TOO_LARGE",
            f"Image exceeds the {settings.max_upload_mb} MB limit.",
        )

    decoded = _decode_upload(image_bytes, settings.max_image_pixels)

    try:
        result = runner(decoded, store_id)
        annotated = annotator(decoded, result)
        original_path, annotated_path = image_storage.save(
            store_id,
            result.analysis_id,
            image_bytes,
            annotated,
            ALLOWED_CONTENT_TYPES[image.content_type],
        )
        try:
            repository.save_analysis(
                result,
                original_path,
                annotated_path,
                {
                    "model_version": settings.model_version,
                    "device": settings.device,
                    "imgsz": settings.imgsz,
                    "yolo_end2end": settings.yolo_end2end,
                    "yolo_iou": settings.yolo_iou,
                    "yolo_max_det": settings.yolo_max_det,
                    "conf_threshold": settings.conf_threshold,
                    "gap_width_multiplier": settings.gap_width_multiplier,
                    "fill_rate_alert_threshold": settings.fill_rate_alert_threshold,
                    "max_image_side": settings.max_image_side,
                },
            )
        except Exception:
            image_storage.remove(original_path, annotated_path)
            raise
    except APIError:
        raise
    except ArtifactAlreadyExistsError as exc:
        raise APIError(
            409,
            "ANALYSIS_ID_COLLISION",
            "Analysis ID already has stored image artifacts.",
        ) from exc
    except Exception as exc:
        raise APIError(500, "INTERNAL_ERROR", "Analysis or persistence failed.") from exc

    return result


@app.get("/v1/alerts", response_model=list[AlertResponse], tags=["alerts"])
def list_unresolved_alerts(
    repository: Annotated[PersistenceRepository, Depends(get_repository)],
    status: Annotated[Literal["unresolved"], Query()] = "unresolved",
    limit: Annotated[
        int,
        Query(ge=1, le=MAX_UNRESOLVED_ALERT_LIMIT),
    ] = DEFAULT_UNRESOLVED_ALERT_LIMIT,
) -> list[AlertResponse]:
    alerts = repository.list_unresolved_alerts(limit=limit)
    return [AlertResponse.model_validate(alert) for alert in alerts]


@app.patch("/v1/alerts/{alert_id}", response_model=AlertResponse, tags=["alerts"])
def resolve_alert(
    alert_id: str,
    payload: ResolveAlertRequest,
    repository: Annotated[PersistenceRepository, Depends(get_repository)],
) -> AlertResponse:
    alert = repository.resolve_alert(alert_id)
    if alert is None:
        raise APIError(404, "NOT_FOUND", "Alert not found.")
    return AlertResponse.model_validate(alert)


@app.get("/v1/analyses", response_model=list[AnalysisResult], tags=["analysis"])
def list_analyses(
    repository: Annotated[PersistenceRepository, Depends(get_repository)],
    store_id: Annotated[str | None, Query()] = None,
    since: Annotated[datetime | None, Query()] = None,
    until: Annotated[datetime | None, Query()] = None,
    limit: Annotated[
        int,
        Query(ge=1, le=MAX_ANALYSIS_LIMIT),
    ] = DEFAULT_ANALYSIS_LIMIT,
) -> list[AnalysisResult]:
    if store_id is not None and not STORE_ID_PATTERN.fullmatch(store_id):
        raise APIError(
            422,
            "VALIDATION_ERROR",
            "store_id must contain only letters, digits, '_' or '-'.",
        )
    since_utc = normalize_utc(since)
    until_utc = normalize_utc(until)
    if since_utc is not None and until_utc is not None and since_utc > until_utc:
        raise APIError(
            422,
            "VALIDATION_ERROR",
            "since must be less than or equal to until.",
        )
    records = repository.list_analyses(
        store_id=store_id,
        since=since_utc,
        until=until_utc,
        limit=limit,
    )
    return [AnalysisResult.model_validate(record.result_json) for record in records]


@app.get("/v1/analyses/{analysis_id}/image", response_class=FileResponse, tags=["analysis"])
def get_annotated_image(
    analysis_id: str,
    repository: Annotated[PersistenceRepository, Depends(get_repository)],
    image_storage: Annotated[ImageStorage, Depends(get_image_storage)],
) -> FileResponse:
    record = repository.get_analysis(analysis_id)
    if record is None:
        raise APIError(404, "NOT_FOUND", "Analysis not found.")
    resolved_path = image_storage.resolve_path(record.annotated_image_path)
    if resolved_path is None:
        raise APIError(404, "NOT_FOUND", "Annotated image not found.")
    media_type = MEDIA_TYPES_BY_EXTENSION[resolved_path.suffix.lower()]
    return FileResponse(path=resolved_path, media_type=media_type)
