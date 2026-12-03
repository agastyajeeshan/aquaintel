"""
AquaIntel — Phase 4C & 4C.1 Comprehensive Test Suite
Real Telemetry Integration for Disease Intelligence & Stale Telemetry Safety

Validates:
1. Fresh telemetry assessment (<= 15m -> FRESH, authorized).
2. Acceptable-age telemetry assessment (15m to 2h -> ACCEPTABLE, authorized).
3. Stale telemetry handling (2h to 24h -> STALE, actuator hold, is_stale=True).
4. Very stale telemetry rejection (> 24h -> EXPIRED, INSUFFICIENT_DATA, UNKNOWN risk).
5. Missing sensor handling (INSUFFICIENT_DATA -> UNKNOWN risk, no hallucinated safety).
6. Invalid sensor value handling (Physical bounds violations -> INVALID_DATA).
7. Future timestamp rejection (Clock skew / temporal inversion -> INVALID_DATA).
8. Prevention of stale-data actuator commands (actuator_control_authorized=False).
9. Simulation mode provenance (EXPLICIT_SIMULATION_MODE).
10. Manual-input provenance (MANUAL_INPUT).
11. No simulator fallback in live mode (PERSISTED_OBSERVATIONS).
12. Existing DO and ammonia safety interlocks preserved.
13. Cross-pond telemetry isolation (Pond 1 never leaks to Pond 2).
"""

from datetime import datetime, timezone, timedelta
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.database import SessionLocal
from app.models import Pond, Sensor, SensorReading, Farm
from app.core.disease_telemetry import (
    extract_pond_real_telemetry,
    FRESH_THRESHOLD_SECONDS,
    ACCEPTABLE_THRESHOLD_SECONDS,
    STALE_THRESHOLD_SECONDS,
    EXPIRED_THRESHOLD_SECONDS,
    DIAGNOSTIC_DISCLAIMER
)

client = TestClient(app)


def test_fresh_telemetry_assessment():
    """
    1. Verify that readings observed within 15 minutes are classified as FRESH,
    data_completeness=COMPLETE, is_stale=False, and actuator_control_authorized=True.
    """
    db = SessionLocal()
    try:
        farm = db.query(Farm).first()
        fresh_pond = Pond(
            farm_id=farm.id,
            pond_number=61,
            name="Fresh Pond 61",
            area_ha=1.0,
            water_volume_m3=10000.0,
            shrimp_species="Litopenaeus vannamei",
            current_age_days=30,
            status="GREEN"
        )
        db.add(fresh_pond)
        db.commit()
        db.refresh(fresh_pond)
        fresh_pond_id = fresh_pond.id

        now = datetime.now(timezone.utc)
        reading_time = now - timedelta(minutes=5)

        params = [
            ("do", 6.2, "mg/L"),
            ("temperature", 28.5, "°C"),
            ("ph", 8.0, "pH"),
            ("salinity", 20.0, "ppt"),
            ("ammonia", 0.03, "mg/L")
        ]
        for p_name, val, unit in params:
            s = Sensor(
                pond_id=fresh_pond.id,
                sensor_type=p_name,
                device_id=f"SENS-P61-{p_name.upper()}",
                model="M",
                unit=unit,
                current_value=val,
                last_reading_at=reading_time,
                status="ONLINE"
            )
            db.add(s)
            db.commit()
            db.refresh(s)
            r = SensorReading(
                pond_id=fresh_pond.id,
                sensor_id=s.id,
                sensor_type=p_name,
                value=val,
                unit=unit,
                timestamp=reading_time,
                is_simulated=False
            )
            db.add(r)
        db.commit()
    finally:
        db.close()

    res = client.get(f"/api/v1/disease/risks?pond_id={fresh_pond_id}")
    assert res.status_code == 200
    data = res.json()[0]

    assert data["data_quality_status"] == "SUFFICIENT_DATA"
    assert data["data_completeness"] == "COMPLETE"
    assert data["data_freshness"] == "FRESH"
    assert data["is_stale"] is False
    assert data["actuator_control_authorized"] is True
    assert data["actuator_safety_hold_reason"] is None
    for pred in data["predictions"]:
        assert pred["is_assessed"] is True
        assert pred["assessment_status"] == "ASSESSED_CURRENT"
        assert pred["risk_level"] != "UNKNOWN"


def test_acceptable_age_telemetry_assessment():
    """
    2. Verify readings between 15 minutes and 2 hours old are classified as ACCEPTABLE,
    authorized for actuation, and evaluated without staleness warnings.
    """
    db = SessionLocal()
    try:
        farm = db.query(Farm).first()
        pond = Pond(
            farm_id=farm.id,
            pond_number=62,
            name="Acceptable Pond 62",
            area_ha=1.0,
            water_volume_m3=10000.0,
            shrimp_species="Litopenaeus vannamei",
            current_age_days=35,
            status="GREEN"
        )
        db.add(pond)
        db.commit()
        db.refresh(pond)
        pond_id = pond.id

        now = datetime.now(timezone.utc)
        reading_time = now - timedelta(minutes=45)

        params = [
            ("do", 5.9, "mg/L"),
            ("temperature", 29.0, "°C"),
            ("ph", 7.9, "pH"),
            ("salinity", 21.0, "ppt"),
            ("ammonia", 0.02, "mg/L")
        ]
        for p_name, val, unit in params:
            s = Sensor(
                pond_id=pond.id,
                sensor_type=p_name,
                device_id=f"SENS-P62-{p_name.upper()}",
                model="M",
                unit=unit,
                current_value=val,
                last_reading_at=reading_time,
                status="ONLINE"
            )
            db.add(s)
            db.commit()
            db.refresh(s)
            r = SensorReading(
                pond_id=pond.id,
                sensor_id=s.id,
                sensor_type=p_name,
                value=val,
                unit=unit,
                timestamp=reading_time,
                is_simulated=False
            )
            db.add(r)
        db.commit()
    finally:
        db.close()

    res = client.get(f"/api/v1/disease/risks?pond_id={pond_id}")
    assert res.status_code == 200
    data = res.json()[0]

    assert data["data_quality_status"] == "SUFFICIENT_DATA"
    assert data["data_freshness"] == "ACCEPTABLE"
    assert data["is_stale"] is False
    assert data["actuator_control_authorized"] is True


def test_stale_telemetry_handling():
    """
    3. Verify readings between 2 hours and 24 hours are classified as STALE,
    is_stale=True, actuator_control_authorized=False, and hold_reason=STALE_TELEMETRY_HOLD.
    """
    db = SessionLocal()
    try:
        farm = db.query(Farm).first()
        stale_pond = Pond(
            farm_id=farm.id,
            pond_number=63,
            name="Stale Pond 63",
            area_ha=1.0,
            water_volume_m3=10000.0,
            shrimp_species="Litopenaeus vannamei",
            current_age_days=40,
            status="GREEN"
        )
        db.add(stale_pond)
        db.commit()
        db.refresh(stale_pond)
        stale_pond_id = stale_pond.id

        now = datetime.now(timezone.utc)
        stale_time = now - timedelta(hours=4)

        params = [
            ("do", 5.8, "mg/L"),
            ("temperature", 28.5, "°C"),
            ("ph", 8.0, "pH"),
            ("salinity", 22.0, "ppt"),
            ("ammonia", 0.04, "mg/L")
        ]
        for p_name, val, unit in params:
            s = Sensor(
                pond_id=stale_pond.id,
                sensor_type=p_name,
                device_id=f"SENS-P63-{p_name.upper()}",
                model="M",
                unit=unit,
                current_value=val,
                last_reading_at=stale_time,
                status="ONLINE"
            )
            db.add(s)
            db.commit()
            db.refresh(s)
            r = SensorReading(
                pond_id=stale_pond.id,
                sensor_id=s.id,
                sensor_type=p_name,
                value=val,
                unit=unit,
                timestamp=stale_time,
                is_simulated=False
            )
            db.add(r)
        db.commit()
    finally:
        db.close()

    res = client.get(f"/api/v1/disease/risks?pond_id={stale_pond_id}")
    assert res.status_code == 200
    data = res.json()[0]

    assert data["data_quality_status"] == "STALE_DATA"
    assert data["data_freshness"] == "STALE"
    assert data["is_stale"] is True
    assert data["actuator_control_authorized"] is False
    assert data["actuator_safety_hold_reason"] == "STALE_TELEMETRY_HOLD"
    assert data["current_status"] == "STALE"

    for pred in data["predictions"]:
        assert pred["is_stale"] is True
        assert pred["assessment_status"] == "ASSESSED_STALE"
        assert any("stale" in exp.lower() for exp in pred.get("explanations", []))


def test_very_stale_expired_telemetry_rejection():
    """
    4. Verify readings older than 24 hours are treated as EXPIRED / INSUFFICIENT,
    refusing to represent outdated data as current, returning UNKNOWN risk.
    """
    db = SessionLocal()
    try:
        farm = db.query(Farm).first()
        expired_pond = Pond(
            farm_id=farm.id,
            pond_number=64,
            name="Expired Pond 64",
            area_ha=1.0,
            water_volume_m3=10000.0,
            shrimp_species="Litopenaeus vannamei",
            current_age_days=45,
            status="GREEN"
        )
        db.add(expired_pond)
        db.commit()
        db.refresh(expired_pond)
        expired_pond_id = expired_pond.id

        now = datetime.now(timezone.utc)
        expired_time = now - timedelta(hours=30)  # > 24 hours

        params = [
            ("do", 6.0, "mg/L"),
            ("temperature", 28.0, "°C"),
            ("ph", 8.0, "pH"),
            ("salinity", 20.0, "ppt"),
            ("ammonia", 0.02, "mg/L")
        ]
        for p_name, val, unit in params:
            s = Sensor(
                pond_id=expired_pond.id,
                sensor_type=p_name,
                device_id=f"SENS-P64-{p_name.upper()}",
                model="M",
                unit=unit,
                current_value=val,
                last_reading_at=expired_time,
                status="ONLINE"
            )
            db.add(s)
            db.commit()
            db.refresh(s)
            r = SensorReading(
                pond_id=expired_pond.id,
                sensor_id=s.id,
                sensor_type=p_name,
                value=val,
                unit=unit,
                timestamp=expired_time,
                is_simulated=False
            )
            db.add(r)
        db.commit()
    finally:
        db.close()

    res = client.get(f"/api/v1/disease/risks?pond_id={expired_pond_id}")
    assert res.status_code == 200
    data = res.json()[0]

    assert data["data_quality_status"] == "INSUFFICIENT_DATA"
    assert data["data_completeness"] == "INCOMPLETE"
    assert data["actuator_control_authorized"] is False
    assert len(data["missing_parameters"]) == 5

    for pred in data["predictions"]:
        assert pred["risk_level"] == "UNKNOWN"
        assert pred["is_assessed"] is False
        assert "UNASSESSED" in pred["assessment_status"]


def test_missing_sensor_handling():
    """
    5. Verify missing required sensors result in INSUFFICIENT_DATA,
    risk_level=UNKNOWN, is_assessed=False, and diagnostics listing missing sensors.
    """
    db = SessionLocal()
    try:
        farm = db.query(Farm).first()
        empty_pond = Pond(
            farm_id=farm.id,
            pond_number=65,
            name="Missing Sensor Pond 65",
            area_ha=1.0,
            water_volume_m3=10000.0,
            shrimp_species="Litopenaeus vannamei",
            current_age_days=30,
            status="GREEN"
        )
        db.add(empty_pond)
        db.commit()
        db.refresh(empty_pond)
        pond_id = empty_pond.id
    finally:
        db.close()

    res = client.get(f"/api/v1/disease/risks?pond_id={pond_id}")
    assert res.status_code == 200
    data = res.json()[0]

    assert data["data_quality_status"] == "INSUFFICIENT_DATA"
    assert data["data_completeness"] == "INCOMPLETE"
    assert data["actuator_control_authorized"] is False
    assert len(data["missing_parameters"]) == 5

    for pred in data["predictions"]:
        assert pred["risk_level"] == "UNKNOWN"
        assert pred["is_assessed"] is False
        assert "missing_parameters" in pred


def test_invalid_sensor_value_handling():
    """
    6. Verify physically impossible sensor values (negative DO, pH > 11) cause INVALID_DATA,
    actuator hold, and refuse to evaluate epidemiological risk on corrupted data.
    """
    db = SessionLocal()
    try:
        farm = db.query(Farm).first()
        invalid_pond = Pond(
            farm_id=farm.id,
            pond_number=66,
            name="Invalid Physics Pond 66",
            area_ha=1.0,
            water_volume_m3=10000.0,
            shrimp_species="Litopenaeus vannamei",
            current_age_days=35,
            status="GREEN"
        )
        db.add(invalid_pond)
        db.commit()
        db.refresh(invalid_pond)
        pond_id = invalid_pond.id

        now = datetime.now(timezone.utc)
        params = [
            ("do", -4.0, "mg/L"),       # IMPOSSIBLE: negative DO
            ("temperature", 28.0, "°C"),
            ("ph", 14.5, "pH"),         # IMPOSSIBLE: pH 14.5
            ("salinity", 20.0, "ppt"),
            ("ammonia", 0.05, "mg/L")
        ]
        for p_name, val, unit in params:
            s = Sensor(
                pond_id=invalid_pond.id,
                sensor_type=p_name,
                device_id=f"SENS-P66-{p_name.upper()}",
                model="M",
                unit=unit,
                current_value=val,
                last_reading_at=now,
                status="ONLINE"
            )
            db.add(s)
            db.commit()
            db.refresh(s)
            r = SensorReading(
                pond_id=invalid_pond.id,
                sensor_id=s.id,
                sensor_type=p_name,
                value=val,
                unit=unit,
                timestamp=now,
                is_simulated=False
            )
            db.add(r)
        db.commit()
    finally:
        db.close()

    res = client.get(f"/api/v1/disease/risks?pond_id={pond_id}")
    assert res.status_code == 200
    data = res.json()[0]

    assert data["data_quality_status"] == "INVALID_DATA"
    assert data["data_completeness"] == "INVALID"
    assert data["actuator_control_authorized"] is False
    assert "do" in data["invalid_parameters"]
    assert "ph" in data["invalid_parameters"]

    for pred in data["predictions"]:
        assert pred["risk_level"] == "UNKNOWN"
        assert pred["is_assessed"] is False


def test_future_timestamp_rejection():
    """
    7. Verify that observations with future timestamps (> 60s in future)
    are caught as temporal anomalies and rejected as INVALID_DATA.
    """
    db = SessionLocal()
    try:
        farm = db.query(Farm).first()
        pond = Pond(
            farm_id=farm.id,
            pond_number=67,
            name="Future Timestamp Pond 67",
            area_ha=1.0,
            water_volume_m3=10000.0,
            shrimp_species="Litopenaeus vannamei",
            current_age_days=30,
            status="GREEN"
        )
        db.add(pond)
        db.commit()
        db.refresh(pond)
        pond_id = pond.id

        future_time = datetime.now(timezone.utc) + timedelta(hours=2)

        s = Sensor(
            pond_id=pond.id,
            sensor_type="do",
            device_id="SENS-P67-DO",
            model="M",
            unit="mg/L",
            current_value=5.5,
            last_reading_at=future_time,
            status="ONLINE"
        )
        db.add(s)
        db.commit()
        db.refresh(s)
        r = SensorReading(
            pond_id=pond.id,
            sensor_id=s.id,
            sensor_type="do",
            value=5.5,
            unit="mg/L",
            timestamp=future_time,
            is_simulated=False
        )
        db.add(r)
        db.commit()
    finally:
        db.close()

    telemetry = extract_pond_real_telemetry(db, pond_id=pond_id)
    assert telemetry["data_quality_status"] == "INVALID_DATA"
    assert "do" in telemetry["invalid_parameters"]
    assert telemetry["metrics"]["do"]["validity_status"] == "INVALID_TEMPORAL_FUTURE"


def test_prevention_of_stale_data_actuator_commands():
    """
    8. Verify that stale observations strictly revoke actuator authorization
    and attach STALE_TELEMETRY_HOLD reason.
    """
    db = SessionLocal()
    try:
        farm = db.query(Farm).first()
        pond = Pond(
            farm_id=farm.id,
            pond_number=68,
            name="Safety Hold Pond 68",
            area_ha=1.0,
            water_volume_m3=10000.0,
            shrimp_species="Litopenaeus vannamei",
            current_age_days=30,
            status="GREEN"
        )
        db.add(pond)
        db.commit()
        db.refresh(pond)
        pond_id = pond.id

        now = datetime.now(timezone.utc)
        stale_time = now - timedelta(hours=3)

        params = [("do", 4.0), ("temperature", 28.0), ("ph", 8.0), ("salinity", 20.0), ("ammonia", 0.05)]
        for p_name, val in params:
            s = Sensor(pond_id=pond.id, sensor_type=p_name, device_id=f"SENS-P68-{p_name}", model="M", unit="u", current_value=val, last_reading_at=stale_time, status="ONLINE")
            db.add(s)
            db.commit()
            db.refresh(s)
            r = SensorReading(pond_id=pond.id, sensor_id=s.id, sensor_type=p_name, value=val, unit="u", timestamp=stale_time, is_simulated=False)
            db.add(r)
        db.commit()
    finally:
        db.close()

    telemetry = extract_pond_real_telemetry(db, pond_id=pond_id)
    assert telemetry["is_stale"] is True
    assert telemetry["actuator_control_authorized"] is False
    assert telemetry["actuator_safety_hold_reason"] == "STALE_TELEMETRY_HOLD"


def test_simulation_provenance():
    """
    9. Verify simulation mode is explicitly tagged with EXPLICIT_SIMULATION_MODE provenance,
    is_simulated=True, and actuator_control_authorized=False.
    """
    res = client.get("/api/v1/disease/risks?allow_simulation=true")
    assert res.status_code == 200
    data = res.json()
    for pond_risk in data:
        assert pond_risk["data_provenance"] == "EXPLICIT_SIMULATION_MODE"
        assert pond_risk["is_simulated"] is True
        assert pond_risk["actuator_control_authorized"] is False

    ai_payload = {"simulation_mode": True, "temperature_c": 26.5, "do_mg_l": 3.4}
    ai_res = client.post("/api/v1/ai/disease-risk/evaluate", json=ai_payload)
    assert ai_res.status_code == 200
    ai_data = ai_res.json()
    assert ai_data["data_provenance"] == "EXPLICIT_SIMULATION_MODE"
    assert ai_data["is_simulated"] is True
    assert ai_data["actuator_control_authorized"] is False


def test_manual_input_provenance():
    """
    10. Verify manual input evaluation is tagged with MANUAL_INPUT provenance,
    is_simulated=True, and actuator_control_authorized=False.
    """
    manual_payload = {
        "temperature_c": 27.5,
        "do_mg_l": 5.0,
        "ph": 8.0,
        "salinity_ppt": 20.0,
        "tan_mg_l": 0.04
    }
    res = client.post("/api/v1/ai/disease-risk/evaluate", json=manual_payload)
    assert res.status_code == 200
    data = res.json()
    assert data["data_provenance"] == "MANUAL_INPUT"
    assert data["is_simulated"] is True
    assert data["actuator_control_authorized"] is False


def test_no_simulator_fallback_in_live_mode():
    """
    11. Verify normal production GET /disease/risks never falls back to iot_simulator,
    and returns PERSISTED_OBSERVATIONS with is_simulated=False.
    """
    res = client.get("/api/v1/disease/risks")
    assert res.status_code == 200
    data = res.json()
    for pond_risk in data:
        assert pond_risk["data_provenance"] == "PERSISTED_OBSERVATIONS"
        assert pond_risk["is_simulated"] is False


def test_existing_do_and_ammonia_safety_interlocks():
    """
    12. Verify severe hypoxia (DO < 3.0) and ammonia spikes (> 0.10) trigger severe
    vulnerability risk scores without claiming clinical pathogen diagnosis.
    """
    custom_res = client.post(
        "/api/v1/disease/evaluate?disease_key=WSSV&do_mg_l=2.5&temp_c=24.0&ph=8.2&ammonia_mg_l=0.12"
    )
    assert custom_res.status_code == 200
    eval_res = custom_res.json()
    assert eval_res["risk_level"] in ["HIGH", "CRITICAL"]
    assert eval_res["clinical_confirmation_required"] is True
    assert eval_res["assessment_tier"] == "ENVIRONMENTAL_STRESS_ASSESSMENT"


def test_cross_pond_telemetry_isolation():
    """
    13. Verify strict pond isolation: Pond 71 acute stress telemetry never leaks into Pond 72.
    """
    db = SessionLocal()
    try:
        farm = db.query(Farm).first()
        now = datetime.now(timezone.utc)

        pond_a = Pond(farm_id=farm.id, pond_number=71, name="Stressed Pond 71", area_ha=1.0, water_volume_m3=10000.0, shrimp_species="L. vannamei", current_age_days=50, status="RED")
        pond_b = Pond(farm_id=farm.id, pond_number=72, name="Pristine Pond 72", area_ha=1.0, water_volume_m3=10000.0, shrimp_species="L. vannamei", current_age_days=50, status="GREEN")
        db.add_all([pond_a, pond_b])
        db.commit()
        db.refresh(pond_a)
        db.refresh(pond_b)
        pond_a_id = pond_a.id
        pond_b_id = pond_b.id

        specs_a = [("do", 2.8), ("temperature", 24.5), ("ph", 8.2), ("salinity", 15.0), ("ammonia", 3.0)]
        specs_b = [("do", 6.8), ("temperature", 29.0), ("ph", 8.0), ("salinity", 22.0), ("ammonia", 0.01)]

        for p_name, val in specs_a:
            s = Sensor(pond_id=pond_a.id, sensor_type=p_name, device_id=f"SENS-71-{p_name}", model="M", unit="u", current_value=val, last_reading_at=now, status="ONLINE")
            db.add(s)
            db.commit()
            db.refresh(s)
            r = SensorReading(pond_id=pond_a.id, sensor_id=s.id, sensor_type=p_name, value=val, unit="u", timestamp=now, is_simulated=False)
            db.add(r)

        for p_name, val in specs_b:
            s = Sensor(pond_id=pond_b.id, sensor_type=p_name, device_id=f"SENS-72-{p_name}", model="M", unit="u", current_value=val, last_reading_at=now, status="ONLINE")
            db.add(s)
            db.commit()
            db.refresh(s)
            r = SensorReading(pond_id=pond_b.id, sensor_id=s.id, sensor_type=p_name, value=val, unit="u", timestamp=now, is_simulated=False)
            db.add(r)
        db.commit()
    finally:
        db.close()

    res_a = client.get(f"/api/v1/disease/risks?pond_id={pond_a_id}").json()[0]
    res_b = client.get(f"/api/v1/disease/risks?pond_id={pond_b_id}").json()[0]

    assert res_a["live_metrics"]["do"] == 2.8
    assert res_b["live_metrics"]["do"] == 6.8
    assert res_a["live_metrics"]["ammonia"] == 3.0
    assert res_b["live_metrics"]["ammonia"] == 0.01

    wssv_a = next(p for p in res_a["predictions"] if p["disease_key"] == "WSSV")
    wssv_b = next(p for p in res_b["predictions"] if p["disease_key"] == "WSSV")

    assert wssv_a["risk_score"] > wssv_b["risk_score"]
    assert wssv_a["risk_level"] in ["HIGH", "CRITICAL"]
    assert wssv_b["risk_level"] == "LOW"
