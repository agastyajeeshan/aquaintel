import io
from pathlib import Path
from PIL import Image
from fastapi.testclient import TestClient

from app.main import app
from app.database import SessionLocal
from app.models import Farm, Pond, User
from app.core.security import hash_password, create_access_token
from app.config import settings


def _auth_header_for_farm1() -> dict:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == "manager").first()
        if not user:
            farm = db.query(Farm).first()
            user = User(
                username="cv_tester",
                email="cv_tester@aquaintel.io",
                hashed_password=hash_password("pw123456"),
                full_name="CV Tester",
                role="FARM_MANAGER",
                farm_id=farm.id if farm else 1,
                is_active=True,
            )
            db.add(user)
            db.commit()
            db.refresh(user)
        token = create_access_token({"sub": user.username, "role": user.role, "user_id": user.id})
        return {"Authorization": f"Bearer {token}"}
    finally:
        db.close()


def test_cv_disease_model_status_and_curated_samples():
    client = TestClient(app)
    headers = _auth_header_for_farm1()

    r_status = client.get("/api/cv/disease-model-status", headers=headers)
    assert r_status.status_code == 200
    st = r_status.json()
    assert st["available"] is True
    assert st["architecture"] == "resnet18"
    assert st["can_deploy_production"] is False
    assert set(st["classes"]) == {
        "HEALTHY",
        "WSSV",
        "BLACK_GILL",
        "YELLOW_HEAD_DISEASE",
        "BLACK_GILL_AND_WSSV",
    }
    assert "PRODUCTION_DEPLOYMENT_BLOCKED" in st["governance_classifications"]
    assert st["independent_test_metrics"]["sample_count"] == 325

    r_samples = client.get("/api/cv/disease-samples", headers=headers)
    assert r_samples.status_code == 200
    samples = r_samples.json()
    assert len(samples) == 5
    # Guarantee frozen test images are never exposed as demo specimens
    assert all(s["split_partition"] == "validation" for s in samples)

    # Classify first curated specimen via real ResNet-18
    sample_id = samples[0]["sample_id"]
    r_cls = client.post(
        "/api/cv/disease-classify",
        headers=headers,
        data={"sample_id": sample_id, "confidence_threshold": "0.60", "include_gradcam": "true"},
    )
    assert r_cls.status_code == 200
    body = r_cls.json()
    assert body["mode"] == "MODE_A_IMAGE_COMPUTER_VISION"
    assert body["is_ai_model_inference"] is True
    assert body["can_deploy_production"] is False
    assert abs(sum(body["class_probabilities"].values()) - 1.0) < 1e-3
    assert body["input_preview_data_uri"].startswith("data:image/jpeg;base64,")
    assert body["gradcam_overlay_data_uri"].startswith("data:image/jpeg;base64,")


def test_cv_disease_classify_rejects_corrupt_and_blank_uploads():
    client = TestClient(app)
    headers = _auth_header_for_farm1()

    # Corrupt file bytes
    r_bad = client.post(
        "/api/cv/disease-classify",
        headers=headers,
        files={"file": ("corrupt.jpg", b"not-a-valid-image", "image/jpeg")},
    )
    assert r_bad.status_code == 200
    assert r_bad.json()["abstained"] is True
    assert r_bad.json()["uncertainty_status"] == "UNSUPPORTED_INPUT"

    # Tiny / blank image quality abstention
    blank = Image.new("RGB", (24, 24), (0, 0, 0))
    buf = io.BytesIO()
    blank.save(buf, format="JPEG")
    r_blank = client.post(
        "/api/cv/disease-classify",
        headers=headers,
        files={"file": ("blank.jpg", buf.getvalue(), "image/jpeg")},
    )
    assert r_blank.status_code == 200
    bjson = r_blank.json()
    assert bjson["abstained"] is True
    assert bjson["predicted_class"] is None
    assert bjson["uncertainty_status"] == "IMAGE_QUALITY_INSUFFICIENT"


def test_combined_disease_intelligence_side_by_side_and_safety_lockouts():
    client = TestClient(app)
    headers = _auth_header_for_farm1()

    samples = client.get("/api/cv/disease-samples", headers=headers).json()
    wssv_sample = next((s for s in samples if s["true_source_label"] == "WSSV"), samples[0])

    # Simulated severe stress (DO 3.0 < 3.2 triggers BOTH actuator lockout and AI feed stop advisory)
    r_comb = client.post(
        "/api/disease/combined-intelligence",
        headers=headers,
        data={
            "sample_id": wssv_sample["sample_id"],
            "pond_id": "1",
            "simulation_mode": "true",
            "do_mg_l": "3.0",
            "temperature_c": "25.5",
            "ph": "8.1",
            "salinity_ppt": "20.0",
            "tan_mg_l": "0.18",
            "mortality_count_24h": "25",
            "feeding_response": "REDUCED",
        },
    )
    assert r_comb.status_code == 200
    data = r_comb.json()

    mode_a = data["mode_a_computer_vision"]
    mode_b = data["mode_b_environmental_disease_risk"]
    mode_c = data["mode_c_combined_advisory"]

    assert mode_a["architecture"] == "resnet18"
    assert mode_b["is_synthetic_model"] is True
    assert mode_b["is_simulated"] is True
    assert mode_c["fusion_policy"] == "NO_PROBABILITY_FUSION_SIDE_BY_SIDE_RULE_ADVISORY"
    assert mode_c["combined_disease_probability"] is None
    assert mode_c["safety_controls"]["actuator_lockout_active"] is True
    assert mode_c["safety_controls"]["ai_feeding_stop_advisory"] is True
    assert mode_c["safety_controls"]["automatic_actuator_dispatch_permitted"] is False
    assert mode_c["safety_controls"]["automatic_chemical_dosing_permitted"] is False
    assert "RULE_DO_CRITICAL_STOP" in " ".join(mode_c["triggered_rules"])
    assert "RULE_DO_ACTUATOR_LOCKOUT" in " ".join(mode_c["triggered_rules"])


def test_combined_disease_intelligence_enforces_auth_and_tenant_isolation():
    client = TestClient(app)
    db = SessionLocal()
    try:
        # Create second tenant farm + pond
        f2 = Farm(name="Foreign Farm", location="East", total_area_ha=2.0, pond_count=1)
        db.add(f2)
        db.commit()
        db.refresh(f2)
        p2 = Pond(farm_id=f2.id, pond_number=99, name="Foreign Pond 99", area_ha=1.0)
        db.add(p2)
        db.commit()
        db.refresh(p2)
        foreign_pond_id = p2.id
    finally:
        db.close()

    headers = _auth_header_for_farm1()
    r_cross = client.post(
        "/api/disease/combined-intelligence",
        headers=headers,
        data={"pond_id": str(foreign_pond_id), "simulation_mode": "false"},
    )
    assert r_cross.status_code in (403, 404)

    # Also enforce 401 when DEMO_MODE is off and token absent
    prev_demo = settings.DEMO_MODE
    settings.DEMO_MODE = False
    try:
        r_unauth = client.post("/api/cv/disease-classify", data={"sample_id": "invalid"})
        assert r_unauth.status_code == 401
    finally:
        settings.DEMO_MODE = prev_demo
