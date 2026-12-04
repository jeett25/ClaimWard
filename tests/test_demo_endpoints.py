"""The public model playground.

These endpoints are the only unauthenticated surface that accepts an upload and
spends inference time, so what is asserted here is mostly what they REFUSE.
The happy path is covered with a stub adapter rather than real weights: loading
three YOLO models and a DINOv2 checkpoint would add minutes to a suite that
currently runs in about twenty seconds, and would test Ultralytics rather than
our validation.
"""
import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.ai_adapters.model_registry import ModelRegistry
from backend.main import app

client = TestClient(app)

BASE = "/api/demo"


def png_bytes(size=(64, 64), colour=(200, 120, 90)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, colour).save(buffer, format="PNG")
    return buffer.getvalue()


class StubDetector:
    """Stands in for a YOLO adapter, returning one plausible detection."""

    model_name = "spillage_detect"
    model_version = "stub"

    def verify(self, image, conf=0.25, iou=0.45, imgsz=768):
        return {
            "duration_ms": 12.5,
            "summary_verdict": "SPILL DETECTED",
            "detections": [
                {"idx": 0, "class": "spill", "confidence": 0.81, "bbox": [4, 4, 40, 40]},
                {"idx": 1, "class": "spill", "confidence": 0.44, "bbox": [10, 10, 30, 30]},
                {"idx": 2, "class": "neat", "confidence": 0.33, "bbox": [0, 0, 12, 12]},
            ],
        }


@pytest.fixture
def stubbed_spillage(monkeypatch):
    registry = ModelRegistry.get_instance()
    original = registry.get_adapter_by_name

    def fake(name):
        if name == "spillage_detect":
            return StubDetector()
        return original(name)

    monkeypatch.setattr(registry, "get_adapter_by_name", fake)
    return StubDetector()


# ---------------------------------------------------------------------------
# What it refuses
# ---------------------------------------------------------------------------

def test_an_unknown_model_is_a_404_not_a_crash():
    response = client.post(
        f"{BASE}/detect/does-not-exist",
        files={"image": ("a.png", png_bytes(), "image/png")},
    )
    assert response.status_code == 404
    assert "ingredients" in response.json()["detail"]


def test_a_non_image_content_type_is_refused_before_pillow_sees_it():
    response = client.post(
        f"{BASE}/detect/spillage",
        files={"image": ("payload.svg", b"<svg onload=alert(1)>", "image/svg+xml")},
    )
    assert response.status_code == 415


def test_bytes_that_are_not_an_image_are_refused():
    """A correct content-type is a claim, not proof."""
    response = client.post(
        f"{BASE}/detect/spillage",
        files={"image": ("liar.png", b"this is not a png", "image/png")},
    )
    assert response.status_code == 400
    assert "could not be read" in response.json()["detail"]


def test_an_oversized_upload_is_refused():
    too_big = b"\x89PNG\r\n\x1a\n" + b"0" * (9 * 1024 * 1024)
    response = client.post(
        f"{BASE}/detect/spillage",
        files={"image": ("big.png", too_big, "image/png")},
    )
    assert response.status_code == 413


def test_an_empty_upload_is_refused():
    response = client.post(
        f"{BASE}/detect/spillage",
        files={"image": ("empty.png", b"", "image/png")},
    )
    assert response.status_code == 400


def test_the_package_comparison_needs_both_images():
    response = client.post(
        f"{BASE}/compare/package",
        files={"reference": ("a.png", png_bytes(), "image/png")},
    )
    assert response.status_code == 422


# ---------------------------------------------------------------------------
# What it returns
# ---------------------------------------------------------------------------

def test_a_detection_comes_back_with_boxes_counts_and_an_overlay(stubbed_spillage):
    response = client.post(
        f"{BASE}/detect/spillage",
        files={"image": ("a.png", png_bytes(), "image/png")},
    )
    assert response.status_code == 200
    body = response.json()

    assert body["summary_verdict"] == "SPILL DETECTED"
    assert len(body["detections"]) == 3
    # The frequency count the UI shows, derived when the adapter does not
    # supply one of its own.
    assert body["counts"] == {"spill": 2, "neat": 1}
    assert body["best_confidence"]["spill"] == pytest.approx(0.81)
    assert body["annotated_image"].startswith("data:image/jpeg;base64,")
    assert body["image_width"] == 64


def test_out_of_range_slider_values_are_clamped_not_rejected(stubbed_spillage):
    """These arrive from sliders. A silly value is a bug upstream, not a 422."""
    response = client.post(
        f"{BASE}/detect/spillage?conf=50&iou=-3&imgsz=99999",
        files={"image": ("a.png", png_bytes(), "image/png")},
    )
    assert response.status_code == 200
    settings = response.json()["settings"]
    assert settings["conf"] == 0.95
    assert settings["iou"] == 0.1
    assert settings["imgsz"] == 1280


def test_a_large_image_is_capped_before_inference(stubbed_spillage):
    response = client.post(
        f"{BASE}/detect/spillage",
        files={"image": ("wide.png", png_bytes(size=(3200, 1600)), "image/png")},
    )
    assert response.status_code == 200
    body = response.json()
    assert max(body["image_width"], body["image_height"]) == 2000


# ---------------------------------------------------------------------------
# What it must never do
# ---------------------------------------------------------------------------

def test_the_playground_writes_nothing_to_the_database(stubbed_spillage, db_session):
    """A playground that leaves rows behind is not a playground.

    Counted across every mapped table rather than a chosen few, so a future
    edit that starts recording demo traffic fails here rather than quietly
    filling a production database with anonymous uploads.
    """
    from sqlalchemy import func, select

    from backend.models.entities import Base


    tables = list(Base.metadata.sorted_tables)
    before = {
        t.name: db_session.execute(select(func.count()).select_from(t)).scalar()
        for t in tables
    }

    client.post(
        f"{BASE}/detect/spillage",
        files={"image": ("a.png", png_bytes(), "image/png")},
    )

    after = {
        t.name: db_session.execute(select(func.count()).select_from(t)).scalar()
        for t in tables
    }
    assert before == after


def test_uploaded_bytes_are_not_written_to_the_storage_tree(stubbed_spillage):
    from tests.conftest import TEST_STORAGE

    before = sorted(p.name for p in TEST_STORAGE.rglob("*") if p.is_file())
    client.post(
        f"{BASE}/detect/spillage",
        files={"image": ("a.png", png_bytes(), "image/png")},
    )
    after = sorted(p.name for p in TEST_STORAGE.rglob("*") if p.is_file())
    assert before == after
