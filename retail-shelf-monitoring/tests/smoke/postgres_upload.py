"""Run inside the Compose API container to exercise real PostgreSQL persistence."""

import cv2
import numpy as np
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from services.api import main as api
from shelfmon.config import get_settings
from shelfmon.inference.detector import FakeDetector
from shelfmon.persistence.database import get_engine
from shelfmon.persistence.repository import PersistenceRepository
from shelfmon.schemas import AnalysisResult, BoundingBox


def main() -> None:
    settings = get_settings()
    engine = get_engine(settings.database_url)
    assert engine.dialect.name == "postgresql", "Compose API must use PostgreSQL, not SQLite"

    detector = FakeDetector([BoundingBox(x1=5, y1=4, x2=15, y2=14, confidence=0.95)])
    api.app.dependency_overrides[api.get_analysis_runner] = lambda: (
        lambda image, store_id: api.analyze_image(image, store_id, detector, settings)
    )
    try:
        encoded_ok, photo = cv2.imencode(".png", np.zeros((40, 80, 3), dtype=np.uint8))
        assert encoded_ok
        with TestClient(api.app) as client:
            response = client.post(
                "/v1/analyze",
                files={"image": ("shelf.png", photo.tobytes(), "image/png")},
                data={"store_id": "SMOKE"},
            )
        assert response.status_code == 200, response.text
        result = AnalysisResult.model_validate(response.json())
        assert result.product_count == 1
        with Session(engine) as session:
            analysis = PersistenceRepository(session).get_analysis(result.analysis_id)
            assert analysis is not None, "Analysis is missing from PostgreSQL"
            assert analysis.result_json == result.model_dump(mode="json")
        print(f"Upload persisted to PostgreSQL: {result.analysis_id}")
    finally:
        api.app.dependency_overrides.pop(api.get_analysis_runner, None)
        engine.dispose()


if __name__ == "__main__":
    main()
