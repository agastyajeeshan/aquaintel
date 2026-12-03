from datetime import datetime, timezone
from sqlalchemy import (
    Column, Integer, String, Float, Boolean, ForeignKey, Text, JSON, UniqueConstraint, Index
)
from sqlalchemy.orm import relationship
from ..database import Base
from ..core.datetime_utils import UTCDateTime, utc_now, ensure_utc

# Alias DateTime to UTCDateTime to ensure consistent, timezone-aware UTC datetime handling across all models
DateTime = UTCDateTime


class User(Base):
    __tablename__ = "users"
    
    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(50), unique=True, index=True, nullable=False)
    email = Column(String(120), unique=True, index=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)
    full_name = Column(String(100), nullable=True)
    role = Column(String(30), default="FARM_MANAGER")  # ADMIN, FARM_MANAGER, OPERATOR, VIEWER
    phone = Column(String(20), nullable=True)
    farm_id = Column(Integer, ForeignKey("farms.id"), nullable=True)
    is_active = Column(Boolean, default=True)
    is_platform_admin = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, default=utc_now)

class Farm(Base):
    __tablename__ = "farms"
    
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False)
    location = Column(String(200), default="Nellore, Andhra Pradesh, India")
    total_area_ha = Column(Float, default=10.0)
    pond_count = Column(Integer, default=10)
    water_source = Column(String(100), default="Estuarine Creek / Treated Brackish Borewell")
    power_backup = Column(String(100), default="125 kVA Silent Diesel Generator + Solar Hybrid")
    currency = Column(String(10), default="INR")
    created_at = Column(DateTime, default=utc_now)
    
    ponds = relationship("Pond", back_populates="farm", cascade="all, delete-orphan")

class Pond(Base):
    __tablename__ = "ponds"
    
    id = Column(Integer, primary_key=True, index=True)
    farm_id = Column(Integer, ForeignKey("farms.id"), nullable=False)
    pond_number = Column(Integer, unique=True, nullable=False)
    name = Column(String(50), nullable=False)  # e.g. "Pond 01"
    area_ha = Column(Float, default=1.0)  # 1 Hectare each
    water_volume_m3 = Column(Float, default=12000.0)  # 1.2m avg depth
    shrimp_species = Column(String(100), default="Litopenaeus vannamei")
    stocking_date = Column(DateTime, default=utc_now)
    current_age_days = Column(Integer, default=45)
    post_larvae_count = Column(Integer, default=450000)  # 45 PL/m2 density
    estimated_biomass_kg = Column(Float, default=1250.0)
    survival_rate_pct = Column(Float, default=82.5)
    target_fcr = Column(Float, default=1.25)
    status = Column(String(20), default="GREEN")  # GREEN, YELLOW, ORANGE, RED
    
    # Coordinates / Visual positioning on farm map
    grid_x = Column(Integer, default=0)
    grid_y = Column(Integer, default=0)
    
    is_archived = Column(Boolean, default=False)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utc_now)
    
    farm = relationship("Farm", back_populates="ponds")
    sensors = relationship("Sensor", back_populates="pond", cascade="all, delete-orphan")
    feeders = relationship("Feeder", back_populates="pond", cascade="all, delete-orphan")
    aerators = relationship("Aerator", back_populates="pond", cascade="all, delete-orphan")
    alerts = relationship("Alert", back_populates="pond", cascade="all, delete-orphan")
    disease_predictions = relationship("DiseasePrediction", back_populates="pond", cascade="all, delete-orphan")

class Sensor(Base):
    __tablename__ = "sensors"
    
    id = Column(Integer, primary_key=True, index=True)
    pond_id = Column(Integer, ForeignKey("ponds.id"), nullable=False)
    sensor_type = Column(String(50), nullable=False)  # do, ph, temperature, salinity, ammonia, turbidity, water_level
    device_id = Column(String(50), nullable=False)
    model = Column(String(100), default="Industrial Optical RS485")
    unit = Column(String(20), nullable=False)
    min_safe = Column(Float, default=4.0)
    max_safe = Column(Float, default=8.5)
    optimal_min = Column(Float, default=5.0)
    optimal_max = Column(Float, default=7.5)
    current_value = Column(Float, default=6.5)
    status = Column(String(20), default="ONLINE")  # ONLINE, WARNING, CRITICAL, OFFLINE
    last_reading_at = Column(DateTime, default=utc_now)
    created_at = Column(DateTime, default=utc_now)
    
    pond = relationship("Pond", back_populates="sensors")
    readings = relationship("SensorReading", back_populates="sensor", cascade="all, delete-orphan")

class SensorReading(Base):
    __tablename__ = "sensor_readings"
    
    id = Column(Integer, primary_key=True, index=True)
    sensor_id = Column(Integer, ForeignKey("sensors.id"), nullable=False)
    pond_id = Column(Integer, nullable=False, index=True)
    sensor_type = Column(String(50), nullable=False, index=True)
    value = Column(Float, nullable=False)
    unit = Column(String(20), nullable=False)
    status = Column(String(20), default="NORMAL")  # NORMAL, WARNING, CRITICAL
    is_simulated = Column(Boolean, default=True)
    timestamp = Column(DateTime, default=utc_now, index=True)
    
    sensor = relationship("Sensor", back_populates="readings")

class Feeder(Base):
    __tablename__ = "feeders"
    
    id = Column(Integer, primary_key=True, index=True)
    pond_id = Column(Integer, ForeignKey("ponds.id"), nullable=False)
    feeder_code = Column(String(50), unique=True, nullable=False)  # e.g. "FEEDER-P01"
    name = Column(String(100), default="Automated Solar Feeder 01")
    status = Column(String(30), default="STANDBY")  # ONLINE, FEEDING, STANDBY, ERROR, MAINTENANCE
    hopper_capacity_kg = Column(Float, default=120.0)
    current_feed_level_kg = Column(Float, default=85.0)
    feed_type = Column(String(50), default="Grower Pellet 38% Protein (1.8mm)")
    feeding_mode = Column(String(30), default="SMART_AUTO")  # SMART_AUTO, SCHEDULED, MANUAL
    daily_quota_kg = Column(Float, default=48.0)
    dispensed_today_kg = Column(Float, default=32.5)
    next_feeding_time = Column(String(50), default="16:30 IST")
    last_dispense_time = Column(DateTime, default=utc_now)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=utc_now)
    
    pond = relationship("Pond", back_populates="feeders")
    feeding_logs = relationship("FeedingLog", back_populates="feeder", cascade="all, delete-orphan")

class FeedingLog(Base):
    __tablename__ = "feeding_logs"
    
    id = Column(Integer, primary_key=True, index=True)
    pond_id = Column(Integer, ForeignKey("ponds.id"), nullable=False)
    feeder_id = Column(Integer, ForeignKey("feeders.id"), nullable=False)
    amount_kg = Column(Float, nullable=False)
    planned_amount_kg = Column(Float, nullable=False)
    reduction_reason = Column(String(255), nullable=True)  # e.g. "Reduced 20% due to DO below 4.8 mg/L"
    do_at_feeding = Column(Float, nullable=True)
    temp_at_feeding = Column(Float, nullable=True)
    feeding_response_score = Column(Float, default=8.5)  # 1-10 acoustic/tray response
    status = Column(String(30), default="COMPLETED")  # COMPLETED, REDUCED, SKIPPED, CANCELLED
    timestamp = Column(DateTime, default=utc_now, index=True)
    
    feeder = relationship("Feeder", back_populates="feeding_logs")

class Aerator(Base):
    __tablename__ = "aerators"
    
    id = Column(Integer, primary_key=True, index=True)
    pond_id = Column(Integer, ForeignKey("ponds.id"), nullable=False)
    aerator_code = Column(String(50), nullable=False)  # e.g. "AER-P01-A"
    name = Column(String(100), default="Paddlewheel Aerator 4-Arm")
    aerator_type = Column(String(50), default="paddlewheel")  # paddlewheel, spiral, root_blower, venturi
    power_rating_kw = Column(Float, default=1.5)  # 2 HP = ~1.5 kW
    status = Column(String(30), default="STANDBY")  # RUNNING, STANDBY, STOPPED, EMERGENCY, ERROR
    mode = Column(String(30), default="SMART_HYSTERESIS")  # SMART_HYSTERESIS, MANUAL, EMERGENCY, TIMED
    runtime_hours_today = Column(Float, default=6.5)
    total_kwh_today = Column(Float, default=9.75)
    min_on_seconds = Column(Integer, default=600)  # 10 min hysteresis
    min_off_seconds = Column(Integer, default=600)  # 10 min hysteresis
    last_state_change = Column(DateTime, default=utc_now)
    created_at = Column(DateTime, default=utc_now)
    
    pond = relationship("Pond", back_populates="aerators")
    events = relationship("AerationEvent", back_populates="aerator", cascade="all, delete-orphan")

class AerationEvent(Base):
    __tablename__ = "aeration_events"
    
    id = Column(Integer, primary_key=True, index=True)
    pond_id = Column(Integer, ForeignKey("ponds.id"), nullable=False)
    aerator_id = Column(Integer, ForeignKey("aerators.id"), nullable=False)
    action = Column(String(30), nullable=False)  # START, STOP, EMERGENCY_OVERRIDE, HYSTERESIS_HOLD
    trigger_reason = Column(String(255), nullable=False)
    trigger_do_level = Column(Float, nullable=True)
    duration_minutes = Column(Float, default=0.0)
    timestamp = Column(DateTime, default=utc_now, index=True)
    
    aerator = relationship("Aerator", back_populates="events")

class DiseasePrediction(Base):
    __tablename__ = "disease_predictions"
    
    id = Column(Integer, primary_key=True, index=True)
    pond_id = Column(Integer, ForeignKey("ponds.id"), nullable=False)
    disease_name = Column(String(100), nullable=False)  # WSSV, Vibriosis, EMS/AHPND
    risk_score = Column(Float, nullable=False)  # 0 to 100
    risk_level = Column(String(20), nullable=False)  # LOW, MEDIUM, HIGH, CRITICAL
    contributors = Column(JSON, nullable=False)  # {"low_do": 25, "temp_instability": 20, ...}
    explanation = Column(Text, nullable=False)
    recommendations = Column(JSON, nullable=False)  # ["Increase aeration", "Reduce feed by 30%"]
    is_demo = Column(Boolean, default=True)
    timestamp = Column(DateTime, default=utc_now, index=True)
    
    pond = relationship("Pond", back_populates="disease_predictions")

class Alert(Base):
    __tablename__ = "alerts"
    
    id = Column(Integer, primary_key=True, index=True)
    pond_id = Column(Integer, ForeignKey("ponds.id"), nullable=True)
    device_id = Column(String(64), nullable=True, index=True)
    alert_type = Column(String(50), nullable=False)  # LOW_DO, HIGH_AMMONIA, PH_DEV, TEMP_SPIKE, SENSOR_FAULT, DISEASE_RISK
    severity = Column(String(20), nullable=False)  # INFO, WARNING, HIGH, CRITICAL
    title = Column(String(150), nullable=False)
    description = Column(Text, nullable=False)
    cause = Column(String(255), nullable=True)
    recommended_action = Column(String(255), nullable=True)
    status = Column(String(20), default="ACTIVE")  # ACTIVE, ACKNOWLEDGED, RESOLVED, IGNORED
    acknowledged_by = Column(String(100), nullable=True)
    resolved_by = Column(String(100), nullable=True)
    created_at = Column(DateTime, default=utc_now, index=True)
    resolved_at = Column(DateTime, nullable=True)
    
    pond = relationship("Pond", back_populates="alerts")

class IoTDevice(Base):
    __tablename__ = "iot_devices"
    
    id = Column(Integer, primary_key=True, index=True)
    device_id = Column(String(50), unique=True, nullable=False)  # e.g. "ESP32-P01", "GW-LORA-CENTRAL"
    pond_id = Column(Integer, nullable=True)
    device_type = Column(String(50), nullable=False)  # ESP32_Pond_Master, LoRa_Gateway, Multi_Probe_Node, Smart_Feeder_RTU
    status = Column(String(20), default="ONLINE")  # ONLINE, WARNING, OFFLINE
    battery_pct = Column(Float, default=95.0)
    signal_rssi_dbm = Column(Integer, default=-68)
    signal_quality = Column(String(20), default="GOOD")  # EXCELLENT, GOOD, FAIR, POOR
    firmware_version = Column(String(30), default="v2.4.1-rc3")
    ip_address = Column(String(50), default="192.168.1.101")
    uptime_hours = Column(Float, default=248.5)
    last_seen = Column(DateTime, default=utc_now)
    last_heartbeat_at = Column(DateTime, nullable=True)
    last_telemetry_at = Column(DateTime, nullable=True)
    hardware_health = Column(String(30), default="HEALTHY")
    is_provisioned = Column(Boolean, default=True)
    created_at = Column(DateTime, default=utc_now)

class CameraObservation(Base):
    __tablename__ = "camera_observations"
    
    id = Column(Integer, primary_key=True, index=True)
    pond_id = Column(Integer, nullable=False)
    image_url = Column(String(255), nullable=False)
    sample_type = Column(String(50), default="tray_inspection")  # tray_inspection, water_surface, gut_check
    detected_category = Column(String(50), nullable=False)  # shrimp_activity, dead_shrimp, uneaten_feed, visual_abnormalities
    confidence_score = Column(Float, default=0.92)
    shrimp_count = Column(Integer, default=42)
    activity_level = Column(String(30), default="VIGOROUS")  # VIGOROUS, NORMAL, LETHARGIC
    uneaten_feed_detected = Column(Boolean, default=False)
    dead_shrimp_count = Column(Integer, default=0)
    abnormalities_detected = Column(JSON, default=list)  # ["White spot on carapace", "Empty gut syndrome"]
    notes = Column(Text, default="Healthy gut fullness and active feeding response noted.")
    disclaimer = Column(String(255), default="Computer vision provides preliminary observation only. Laboratory confirmation is required for disease diagnosis.")
    timestamp = Column(DateTime, default=utc_now)

class MaintenanceRecord(Base):
    __tablename__ = "maintenance_records"
    
    id = Column(Integer, primary_key=True, index=True)
    equipment_type = Column(String(50), nullable=False)  # Aerator, Feeder, Sensor, Generator, Pump
    equipment_code = Column(String(50), nullable=False)
    pond_id = Column(Integer, nullable=True)
    title = Column(String(150), nullable=False)
    priority = Column(String(20), default="MEDIUM")  # LOW, MEDIUM, HIGH, URGENT
    scheduled_date = Column(DateTime, nullable=False)
    completed_date = Column(DateTime, nullable=True)
    status = Column(String(30), default="PENDING")  # PENDING, IN_PROGRESS, COMPLETED
    technician = Column(String(100), default="Ramesh Kumar (Chief Tech)")
    notes = Column(Text, nullable=True)
    cost_inr = Column(Float, default=1500.0)

class FarmSettings(Base):
    __tablename__ = "farm_settings"
    
    id = Column(Integer, primary_key=True, index=True)
    farm_id = Column(Integer, default=1)
    setting_key = Column(String(100), unique=True, nullable=False)
    setting_value = Column(JSON, nullable=False)
    updated_at = Column(DateTime, default=utc_now)

class DeviceCommand(Base):
    __tablename__ = "device_commands"

    id = Column(Integer, primary_key=True, index=True)
    command_id = Column(String(64), unique=True, index=True, nullable=False)
    device_id = Column(String(50), nullable=False, index=True)
    pond_id = Column(Integer, nullable=True)
    action = Column(String(50), nullable=False)  # SET_STATE, DISPENSE, SET_MODE, CALIBRATE, RESTART
    payload = Column(JSON, default=dict)
    status = Column(String(30), default="PENDING")  # PENDING, SENT, ACKNOWLEDGED, COMPLETED, FAILED, EXPIRED
    reason = Column(String(255), nullable=True)
    mode = Column(String(30), default="AUTO")
    issued_at = Column(DateTime, default=utc_now, index=True)
    expires_at = Column(DateTime, nullable=True)
    acknowledged_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    error_message = Column(String(255), nullable=True)

class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, nullable=True)
    username = Column(String(50), nullable=True)
    action = Column(String(100), nullable=False, index=True)
    resource_type = Column(String(50), nullable=False)
    resource_id = Column(String(50), nullable=True)
    details = Column(JSON, default=dict)
    ip_address = Column(String(50), nullable=True)
    timestamp = Column(DateTime, default=utc_now, index=True)

class IngestedTelemetry(Base):
    __tablename__ = "ingested_telemetry"

    id = Column(Integer, primary_key=True, index=True)
    message_id = Column(String(64), unique=True, index=True, nullable=False)
    device_id = Column(String(50), nullable=False, index=True)
    farm_id = Column(String(50), nullable=True)
    pond_id = Column(Integer, nullable=True, index=True)
    mode = Column(String(30), default="SIMULATED")  # SIMULATED, LIVE, TEST
    payload = Column(JSON, nullable=False)
    received_at = Column(DateTime, default=utc_now, index=True)

class WeatherObservation(Base):
    __tablename__ = "weather_observations"

    id = Column(Integer, primary_key=True, index=True)
    farm_id = Column(Integer, ForeignKey("farms.id"), nullable=True)
    air_temperature_c = Column(Float, nullable=False)
    relative_humidity_pct = Column(Float, nullable=False)
    rainfall_mm = Column(Float, default=0.0)
    wind_speed_kmh = Column(Float, default=0.0)
    wind_direction_deg = Column(Float, default=0.0)
    cloud_cover_pct = Column(Float, default=0.0)
    solar_radiation_wm2 = Column(Float, default=0.0)
    atmospheric_pressure_hpa = Column(Float, default=1013.25)
    weather_code = Column(Integer, default=0)
    weather_description = Column(String(100), default="Clear")
    provider_name = Column(String(100), default="Open-Meteo")
    is_simulated = Column(Boolean, default=False)
    timestamp = Column(DateTime, default=utc_now, index=True)

class WeatherForecast(Base):
    __tablename__ = "weather_forecasts"

    id = Column(Integer, primary_key=True, index=True)
    farm_id = Column(Integer, ForeignKey("farms.id"), nullable=True)
    horizon_hours = Column(Integer, nullable=False)
    target_timestamp = Column(DateTime, nullable=False, index=True)
    air_temperature_c = Column(Float, nullable=False)
    relative_humidity_pct = Column(Float, nullable=False)
    rainfall_mm = Column(Float, default=0.0)
    rainfall_probability_pct = Column(Float, default=0.0)
    solar_radiation_wm2 = Column(Float, default=0.0)
    provider_name = Column(String(100), default="Open-Meteo")
    created_at = Column(DateTime, default=utc_now, index=True)

class ClimateAdaptationEvent(Base):
    __tablename__ = "climate_adaptation_events"

    id = Column(Integer, primary_key=True, index=True)
    pond_id = Column(Integer, ForeignKey("ponds.id"), nullable=False, index=True)
    condition_key = Column(String(50), nullable=False, index=True)  # SUMMER_RAIN, RAINY_SUNSHINE, HEAVY_RAIN, HOT_AFTERNOON, COLD_SNAP
    title = Column(String(150), nullable=False)
    severity = Column(String(20), default="NORMAL")  # NORMAL, WARNING, HIGH, CRITICAL
    detected_stressors = Column(JSON, default=list)
    aeration_action = Column(String(100), nullable=False)
    feeding_action = Column(String(100), nullable=False)
    feed_adjustment_pct = Column(Float, default=0.0)
    recommendations = Column(JSON, default=list)
    operator_approved = Column(Boolean, default=False)
    created_at = Column(DateTime, default=utc_now, index=True)

class PondForecastRecord(Base):
    __tablename__ = "pond_forecast_records"

    id = Column(Integer, primary_key=True, index=True)
    pond_id = Column(Integer, ForeignKey("ponds.id"), nullable=False, index=True)
    horizon_hours = Column(Integer, nullable=False)  # 3, 6, 12, 24, 72, 168
    target_timestamp = Column(DateTime, nullable=False, index=True)
    predicted_metrics = Column(JSON, nullable=False)
    uncertainty_bounds = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=utc_now, index=True)

class AutomationSafetyConfig(Base):
    __tablename__ = "automation_safety_configs"

    id = Column(Integer, primary_key=True, index=True)
    farm_id = Column(Integer, default=1, index=True)
    operating_mode = Column(String(30), default="AUTOMATIC_SAFETY", nullable=False)  # MONITOR, ASSISTED, AUTOMATIC_SAFETY, FULL_AUTOMATION
    
    # Critical Safety Thresholds
    emergency_do_threshold = Column(Float, default=3.8)  # mg/L
    boost_do_threshold = Column(Float, default=4.8)      # mg/L
    standby_do_threshold = Column(Float, default=6.8)    # mg/L
    max_safe_temp_c = Column(Float, default=33.5)        # °C
    min_safe_temp_c = Column(Float, default=26.0)        # °C
    tan_warning_mg_l = Column(Float, default=0.08)       # mg/L
    tan_critical_mg_l = Column(Float, default=0.15)      # mg/L
    unionized_nh3_critical_mg_l = Column(Float, default=0.05)  # Emerson formula
    ph_min = Column(Float, default=7.5)
    ph_max = Column(Float, default=8.5)
    salinity_min_ppt = Column(Float, default=12.0)
    salinity_max_ppt = Column(Float, default=28.0)
    flood_water_level_m = Column(Float, default=1.45)    # meters
    
    # Hysteresis & Motor Interlocks
    min_on_seconds = Column(Integer, default=600)        # 10 min
    min_off_seconds = Column(Integer, default=600)       # 10 min
    cooldown_seconds = Column(Integer, default=300)      # 5 min
    
    # Autonomous Permissions
    auto_aeration_enabled = Column(Boolean, default=True)
    auto_feeder_cutoff_enabled = Column(Boolean, default=True)
    auto_backup_failover_enabled = Column(Boolean, default=True)
    auto_flood_safeguard_enabled = Column(Boolean, default=True)
    auto_water_exchange_enabled = Column(Boolean, default=False)  # Requires explicit commissioning
    chemical_dosing_blocked = Column(Boolean, default=True)      # HARD SAFETY LOCK: Never automatic
    
    # Audit & Status
    last_mode_change_at = Column(DateTime, default=utc_now)
    changed_by_user = Column(String(100), default="Dr. K. Srinivas (Chief Agritech Director)")
    updated_at = Column(DateTime, default=utc_now)

class AutonomousDecisionEvent(Base):
    __tablename__ = "autonomous_decision_events"

    id = Column(Integer, primary_key=True, index=True)
    event_id = Column(String(64), unique=True, index=True, nullable=False)
    pond_id = Column(Integer, ForeignKey("ponds.id"), nullable=False, index=True)
    severity = Column(String(20), nullable=False, default="NORMAL")  # NORMAL, ADVISORY, WARNING, CRITICAL, EMERGENCY
    condition_type = Column(String(60), nullable=False, index=True)
    # e.g. LOW_DO_HYPOXIA, UNSAFE_FEEDING_TEMP, UNSAFE_FEEDING_TAN, HIGH_TOXIC_AMMONIA,
    # HEAVY_RAIN_FLOOD, AERATOR_TRIP_FAILOVER, SENSOR_ANOMALY_STALE, DISEASE_VULNERABILITY_SPIKE
    
    title = Column(String(150), nullable=False)
    trigger_parameters = Column(JSON, default=dict)      # Raw measurements & threshold breaches
    multi_parameter_analysis = Column(JSON, default=dict) # Calculated indexes: NH3, thermal-DO coupling, etc.
    weather_context = Column(JSON, default=dict)         # Temperature, rainfall, solar radiation
    decision_rationale = Column(Text, nullable=False)    # Deterministic rule explanation
    selected_action = Column(String(100), nullable=False)
    action_mode = Column(String(30), default="AUTOMATIC") # AUTOMATIC, ADVISORY_ONLY, BLOCKED_BY_SAFETY
    is_executed = Column(Boolean, default=False)
    status = Column(String(30), default="DETECTED")      # DETECTED, ACTION_EXECUTED, RECOVERY_VERIFIED, FAILED, ESCALATED
    created_at = Column(DateTime, default=utc_now, index=True)

class AutonomousActionRecord(Base):
    __tablename__ = "autonomous_action_records"

    id = Column(Integer, primary_key=True, index=True)
    action_id = Column(String(64), unique=True, index=True, nullable=False)
    decision_event_id = Column(String(64), ForeignKey("autonomous_decision_events.event_id"), nullable=True)
    pond_id = Column(Integer, nullable=False, index=True)
    equipment_type = Column(String(50), nullable=False)   # AERATOR, BACKUP_AERATOR, FEEDER, DRAIN_VALVE, PUMP
    equipment_code = Column(String(50), nullable=False)
    command_action = Column(String(50), nullable=False)   # START, STOP, CASCADE_ALL, SUSPEND, RESUME, FAILOVER_BACKUP
    command_id = Column(String(64), nullable=True)
    parameters = Column(JSON, default=dict)
    
    dispatched_at = Column(DateTime, default=utc_now, index=True)
    equipment_ack_at = Column(DateTime, nullable=True)
    equipment_ack_status = Column(String(30), default="PENDING")  # PENDING, ACKNOWLEDGED, MOTOR_FAULT_TRIPPED, TIMEOUT
    
    # Closed-Loop Verification
    recovery_verified = Column(Boolean, default=False)
    recovery_verified_at = Column(DateTime, nullable=True)
    recovery_telemetry = Column(JSON, default=dict)       # Reading confirming normalization
    notes = Column(Text, nullable=True)

class NotificationLog(Base):
    __tablename__ = "notification_logs"

    id = Column(Integer, primary_key=True, index=True)
    notification_id = Column(String(64), unique=True, index=True, nullable=False)
    pond_id = Column(Integer, nullable=True, index=True)
    event_id = Column(String(64), nullable=True, index=True)
    channel = Column(String(30), default="IN_APP")       # IN_APP, DASHBOARD, PUSH, SMS, EMAIL, VOICE
    severity = Column(String(20), default="INFO")        # INFO, ADVISORY, WARNING, CRITICAL, EMERGENCY
    title = Column(String(150), nullable=False)
    message = Column(Text, nullable=False)
    structured_payload = Column(JSON, default=dict)      # Exact readings, thresholds, timestamps, actions
    delivered = Column(Boolean, default=True)
    delivery_status = Column(String(30), default="DELIVERED")
    dedup_hash = Column(String(64), nullable=True, index=True)
    escalation_level = Column(Integer, default=1)
    timestamp = Column(DateTime, default=utc_now, index=True)

class FarmGateway(Base):
    __tablename__ = "farm_gateways"

    id = Column(Integer, primary_key=True, index=True)
    gateway_id = Column(String(64), unique=True, index=True, nullable=False)  # e.g. "GW-NELLORE-01"
    farm_id = Column(Integer, ForeignKey("farms.id"), default=1, index=True)
    name = Column(String(150), default="Nellore Central Farm Industrial Edge Gateway")
    status = Column(String(30), default="ONLINE")  # ONLINE, OFFLINE, SYNCING
    hardware_model = Column(String(100), default="Advantech UNO-2271G / Raspberry Pi CM4")
    firmware_version = Column(String(50), default="v3.2.0-edge-hybrid")
    ip_address = Column(String(50), default="192.168.1.1")
    mac_address = Column(String(50), default="B8:27:EB:4A:89:12")
    auth_token_hash = Column(String(128), default="sha256_mock_device_token_hash")
    hmac_secret = Column(String(128), default="aquaintel_edge_gateway_secret_2026")
    last_heartbeat_at = Column(DateTime, default=utc_now)
    connected_at = Column(DateTime, default=utc_now)
    disconnected_at = Column(DateTime, nullable=True)
    buffer_count = Column(Integer, default=0)
    local_storage_used_mb = Column(Float, default=42.8)
    lora_frequency_mhz = Column(Float, default=865.2)
    created_at = Column(DateTime, default=utc_now)

class EdgeSyncBatch(Base):
    __tablename__ = "edge_sync_batches"

    id = Column(Integer, primary_key=True, index=True)
    batch_id = Column(String(64), unique=True, index=True, nullable=False)
    gateway_id = Column(String(64), nullable=False, index=True)
    farm_id = Column(Integer, default=1, index=True)
    record_type = Column(String(50), default="TELEMETRY")  # TELEMETRY, DECISION_EVENTS, ACTION_RECORDS, AUDIT
    record_count = Column(Integer, default=0)
    synced_at = Column(DateTime, default=utc_now, index=True)
    duration_ms = Column(Integer, default=120)
    status = Column(String(30), default="SUCCESS")  # SUCCESS, PARTIAL, DUPLICATE_SKIPPED, FAILED
    idempotency_hash = Column(String(64), nullable=True, index=True)
    error_message = Column(Text, nullable=True)

class RemoteCommandRecord(Base):
    __tablename__ = "remote_command_records"

    id = Column(Integer, primary_key=True, index=True)
    command_id = Column(String(64), unique=True, index=True, nullable=False)  # CMD-REMOTE-XXXXXX
    farm_id = Column(Integer, default=1, index=True)
    pond_id = Column(Integer, nullable=True, index=True)
    device_id = Column(String(64), nullable=False)
    equipment_type = Column(String(50), nullable=False)  # AERATOR, FEEDER, PUMP, VALVE
    action = Column(String(50), nullable=False)  # START, STOP, CASCADE_ALL, SUSPEND, RESUME, DISPENSE
    parameters = Column(JSON, default=dict)
    
    # State Machine: QUEUED -> DELIVERED_TO_EDGE -> EXECUTED_ACK / EXPIRED / REJECTED_LOCAL_SAFETY_HOLD / MOTOR_FAULT_TRIPPED
    status = Column(String(40), default="QUEUED", index=True)
    issued_by_user = Column(String(100), default="Dr. K. Srinivas (Chief Agritech Director)")
    user_role = Column(String(50), default="FARM_MANAGER")
    issued_at = Column(DateTime, default=utc_now, index=True)
    expires_at = Column(DateTime, nullable=False)
    ttl_seconds = Column(Integer, default=120)
    delivered_to_edge_at = Column(DateTime, nullable=True)
    executed_at = Column(DateTime, nullable=True)
    equipment_feedback = Column(String(50), nullable=True)  # RUNNING, STANDBY, FAULT, JAMMED
    rejection_reason = Column(Text, nullable=True)

class EdgeTelemetryBuffer(Base):
    __tablename__ = "edge_telemetry_buffers"

    id = Column(Integer, primary_key=True, index=True)
    record_uuid = Column(String(64), unique=True, index=True, nullable=False)
    farm_id = Column(Integer, default=1, index=True)
    pond_id = Column(Integer, nullable=False, index=True)
    sensor_type = Column(String(50), nullable=False)
    value = Column(Float, nullable=False)
    unit = Column(String(20), nullable=False)
    timestamp = Column(DateTime, default=utc_now, index=True)
    is_synced = Column(Boolean, default=False, index=True)
    synced_batch_id = Column(String(64), nullable=True)

class DevicePushToken(Base):
    __tablename__ = "device_push_tokens"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    device_id = Column(String(100), nullable=True, index=True)
    token = Column(String(255), unique=True, index=True, nullable=False)
    platform = Column(String(30), default="android")  # android, ios, expo
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)

    user = relationship("User", backref="push_tokens")


# ============================================================================
# PHASE 4D.3: AI PREDICTION PERSISTENCE, OBSERVATION MATCHING & DRIFT LOGS
# ============================================================================

class PredictionRecord(Base):
    """
    Unified prediction record tracking every AI inference across Water Quality,
    Disease, Feeding, and Growth domains with full provenance, timestamps,
    uncertainty bounds, and strict simulation flags.
    """
    __tablename__ = "prediction_records"

    id = Column(Integer, primary_key=True, index=True)
    prediction_id = Column(String(64), unique=True, nullable=False, index=True)
    farm_id = Column(Integer, ForeignKey("farms.id"), nullable=False, index=True)
    pond_id = Column(Integer, ForeignKey("ponds.id"), nullable=True, index=True)
    domain = Column(String(40), nullable=False, index=True)  # WATER_QUALITY, DISEASE_RISK, SMART_FEEDING, GROWTH_BIOMASS
    prediction_type = Column(String(64), nullable=False, index=True)  # MULTI_HORIZON_WQ, DISEASE_RISK_ASSESSMENT, FEEDING_RECOMMENDATION, GROWTH_BIOMASS_ANALYSIS
    model_id = Column(String(64), nullable=False, index=True)
    model_version = Column(String(32), nullable=False)
    training_dataset_version = Column(String(64), nullable=True)
    feature_schema_version = Column(String(32), nullable=True)
    prediction_timestamp = Column(DateTime, nullable=False, default=utc_now, index=True)
    target_timestamp = Column(DateTime, nullable=True, index=True)
    forecast_horizon_hours = Column(Integer, nullable=True, index=True)
    predicted_value = Column(JSON, nullable=False)
    unit = Column(String(32), nullable=True)
    confidence_or_uncertainty = Column(JSON, nullable=True)
    uncertainty_type = Column(String(64), nullable=True)
    data_quality_status = Column(String(40), nullable=False, default="SUFFICIENT_DATA")
    data_provenance = Column(String(40), nullable=True)
    is_simulated = Column(Boolean, nullable=False, default=False, index=True)
    safety_interlock_status = Column(String(64), nullable=False, default="ADVISORY_ONLY_NOT_ACTUATED")
    input_data_refs = Column(JSON, nullable=True)
    input_observation_window = Column(JSON, nullable=True)
    metadata_payload = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utc_now, index=True)

    # Relationships
    pond = relationship("Pond")
    farm = relationship("Farm")
    matches = relationship("PredictionObservationMatch", back_populates="prediction", cascade="all, delete-orphan")


class PredictionObservationMatch(Base):
    """
    Evaluates predictions against subsequent verified observations with strict
    temporal leakage prevention, unit alignment, and simulation isolation.
    """
    __tablename__ = "prediction_observation_matches"

    id = Column(Integer, primary_key=True, index=True)
    prediction_id = Column(String(64), ForeignKey("prediction_records.prediction_id"), nullable=False, index=True)
    farm_id = Column(Integer, ForeignKey("farms.id"), nullable=False, index=True)
    pond_id = Column(Integer, ForeignKey("ponds.id"), nullable=True, index=True)
    domain = Column(String(40), nullable=False, index=True)
    variable_name = Column(String(40), nullable=False, index=True)  # do, temperature, ph, salinity, tan, nh3, abw_g, disease_risk
    predicted_numeric = Column(Float, nullable=True)
    predicted_value_json = Column(JSON, nullable=True)
    observed_numeric = Column(Float, nullable=True)
    observed_value_json = Column(JSON, nullable=True)
    unit = Column(String(32), nullable=False)
    target_timestamp = Column(DateTime, nullable=False, index=True)
    observed_timestamp = Column(DateTime, nullable=False, index=True)
    time_difference_seconds = Column(Float, nullable=False)
    error_absolute = Column(Float, nullable=True)
    error_signed = Column(Float, nullable=True)
    error_squared = Column(Float, nullable=True)
    match_status = Column(String(40), nullable=False, default="MATCHED", index=True)  # EXACT_MATCH, WINDOW_MATCH, UNMATCHED, UNIT_MISMATCH, REJECTED_STALE, REJECTED_SIMULATED
    is_simulated = Column(Boolean, nullable=False, default=False, index=True)
    observation_ref = Column(String(128), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utc_now)

    # Relationships
    prediction = relationship("PredictionRecord", back_populates="matches")


class ModelDriftLog(Base):
    """
    Advisory log of data drift (PSI, KS-statistic, mean/variance shifts) and
    prediction distribution shifts.
    """
    __tablename__ = "model_drift_logs"

    id = Column(Integer, primary_key=True, index=True)
    farm_id = Column(Integer, ForeignKey("farms.id"), nullable=True, index=True)
    pond_id = Column(Integer, ForeignKey("ponds.id"), nullable=True, index=True)
    model_id = Column(String(64), nullable=False, index=True)
    domain = Column(String(40), nullable=False, index=True)
    metric_name = Column(String(64), nullable=False, index=True)  # PSI, KS_STATISTIC, MEAN_SHIFT, VARIANCE_SHIFT, MISSING_RATE_SHIFT, PREDICTION_PSI
    feature_name = Column(String(64), nullable=True, index=True)
    drift_score = Column(Float, nullable=False)
    p_value = Column(Float, nullable=True)
    alert_level = Column(String(20), nullable=False, default="INFORMATIONAL", index=True)  # INFORMATIONAL, WARNING, CRITICAL
    reference_dataset_version = Column(String(64), nullable=True)
    monitoring_window_start = Column(DateTime, nullable=True)
    monitoring_window_end = Column(DateTime, nullable=True)
    sample_size_ref = Column(Integer, nullable=True)
    sample_size_curr = Column(Integer, nullable=True)
    details = Column(JSON, nullable=True)
    is_simulated = Column(Boolean, nullable=False, default=False, index=True)
    evaluated_at = Column(DateTime, nullable=False, default=utc_now, index=True)


class ModelMonitoringSnapshot(Base):
    """
    Durable snapshot of model monitoring state and advisory metrics, ensuring
    performance baselines, drift alerts, and monitoring statuses survive application restarts.
    """
    __tablename__ = "model_monitoring_snapshots"

    id = Column(Integer, primary_key=True, index=True)
    model_id = Column(String(64), nullable=False, index=True)
    model_version = Column(String(32), nullable=False, index=True)
    farm_id = Column(Integer, ForeignKey("farms.id"), nullable=True, index=True)
    monitoring_status = Column(String(32), nullable=False, default="ACTIVE_MONITORING")
    reference_dataset_version = Column(String(64), nullable=True)
    latest_performance = Column(JSON, nullable=True)
    active_drift_alerts = Column(JSON, nullable=True)
    last_evaluation_at = Column(DateTime, nullable=True)
    executed_at = Column(DateTime, nullable=False, default=utc_now, index=True)


# ============================================================================
# PHASE 4D.4: AUTOMATED RETRAINING, FEEDBACK LOOPS, ACTIVE LEARNING & MLOPS
# ============================================================================

class DatasetVersionRecord(Base):
    """
    Immutable dataset version tracking full provenance, schema versions,
    content checksums, quality status, and tenant isolation.
    """
    __tablename__ = "dataset_versions"
    __table_args__ = (
        UniqueConstraint("scope_key", "dataset_id", "version", name="uq_dataset_scope_id_ver"),
        Index("ix_dataset_versions_farm_domain", "farm_id", "domain"),
    )

    id = Column(Integer, primary_key=True, index=True)
    version_id = Column(String(96), unique=True, nullable=False, index=True)
    scope_key = Column(String(48), nullable=False, default="global", index=True)
    dataset_id = Column(String(64), nullable=False, index=True)
    dataset_name = Column(String(150), nullable=False)
    domain = Column(String(40), nullable=False, index=True)
    version = Column(String(32), nullable=False)
    parent_version = Column(String(32), nullable=True)
    farm_id = Column(Integer, ForeignKey("farms.id"), nullable=True, index=True)
    pond_id = Column(Integer, ForeignKey("ponds.id"), nullable=True, index=True)
    source = Column(String(150), nullable=False, default="UNKNOWN")
    source_reference = Column(String(255), nullable=True, default="UNKNOWN")
    license = Column(String(150), nullable=False, default="UNKNOWN")
    acquisition_date = Column(String(40), nullable=True, default="UNKNOWN")
    species = Column(String(100), nullable=False, default="Litopenaeus vannamei")
    geographic_region = Column(String(120), nullable=True, default="UNKNOWN")
    collection_methodology = Column(String(200), nullable=False, default="UNKNOWN")
    measurement_units = Column(JSON, default=dict)
    feature_schema = Column(JSON, default=dict)
    label_schema = Column(JSON, default=dict)
    feature_schema_version = Column(String(32), nullable=False, default="1.0.0")
    label_schema_version = Column(String(32), nullable=False, default="1.0.0")
    transformation_config = Column(JSON, default=dict)
    sample_count = Column(Integer, nullable=False, default=0)
    provenance_classification = Column(String(64), nullable=False, index=True)  # REAL_MEASURED, RESEARCH_DATA, EXPERT_ANNOTATED, LAB_CONFIRMED, SIMULATED_DATA, SYNTHETIC_DATA, AUGMENTED_DATA
    is_synthetic = Column(Boolean, nullable=False, default=False, index=True)
    source_checksum = Column(String(64), nullable=False)
    output_checksum = Column(String(64), nullable=False)
    storage_path = Column(String(255), nullable=True)
    data_quality_status = Column(String(40), nullable=False, default="PENDING_VALIDATION")
    approval_status = Column(String(32), nullable=False, default="PENDING_REVIEW", index=True)  # PENDING_REVIEW, APPROVED, REJECTED, QUARANTINED
    training_eligible = Column(Boolean, nullable=False, default=False, index=True)
    is_immutable = Column(Boolean, nullable=False, default=True)
    creator_identity = Column(String(100), nullable=False, default="system")
    created_at = Column(DateTime, nullable=False, default=utc_now, index=True)

    quality_reports = relationship("DatasetQualityReportRecord", back_populates="dataset_version", cascade="all, delete-orphan")


class DatasetQualityReportRecord(Base):
    """
    Structural and scientific validation audit report for an immutable dataset version.
    """
    __tablename__ = "dataset_quality_reports"

    id = Column(Integer, primary_key=True, index=True)
    report_id = Column(String(64), unique=True, nullable=False, index=True)
    version_id = Column(String(96), ForeignKey("dataset_versions.version_id"), nullable=False, index=True)
    farm_id = Column(Integer, ForeignKey("farms.id"), nullable=True, index=True)
    total_samples = Column(Integer, nullable=False, default=0)
    valid_samples = Column(Integer, nullable=False, default=0)
    invalid_samples = Column(Integer, nullable=False, default=0)
    missing_value_stats = Column(JSON, default=dict)
    duplicate_stats = Column(JSON, default=dict)
    class_distribution = Column(JSON, default=dict)
    feature_distribution = Column(JSON, default=dict)
    unit_conversion_summary = Column(JSON, default=dict)
    rejection_reasons = Column(JSON, default=list)
    scientific_stress_preserved_count = Column(Integer, nullable=False, default=0)
    provenance_completeness = Column(Float, nullable=False, default=0.0)
    data_leakage_warnings = Column(JSON, default=list)
    training_eligible = Column(Boolean, nullable=False, default=False)
    report_payload = Column(JSON, default=dict)
    created_at = Column(DateTime, nullable=False, default=utc_now, index=True)

    dataset_version = relationship("DatasetVersionRecord", back_populates="quality_reports")


class VerifiedFeedbackRecord(Base):
    """
    Verified ground-truth feedback integrating sensor measurements, laboratory PCR results,
    expert disease labels, measured shrimp ABW, biomass, harvest, and feeding observations.
    """
    __tablename__ = "verified_feedback"
    __table_args__ = (
        Index("ix_verified_feedback_farm_domain_status", "farm_id", "domain", "verification_status"),
    )

    id = Column(Integer, primary_key=True, index=True)
    feedback_id = Column(String(64), unique=True, nullable=False, index=True)
    prediction_id = Column(String(64), ForeignKey("prediction_records.prediction_id"), nullable=True, index=True)
    farm_id = Column(Integer, ForeignKey("farms.id"), nullable=False, index=True)
    pond_id = Column(Integer, ForeignKey("ponds.id"), nullable=True, index=True)
    domain = Column(String(40), nullable=False, index=True)
    feedback_type = Column(String(48), nullable=False, index=True)  # SENSOR_MEASUREMENT, LAB_PCR_DISEASE, EXPERT_DISEASE_REVIEW, MEASURED_ABW, VERIFIED_BIOMASS, HARVEST_MEASUREMENT, FEEDING_OBSERVATION
    observation_ref = Column(String(128), nullable=True)
    observation_timestamp = Column(DateTime, nullable=False, index=True)
    label_value = Column(JSON, nullable=False)
    verification_method = Column(String(64), nullable=False)
    verification_status = Column(String(32), nullable=False, default="PENDING", index=True)  # PENDING, UNDER_REVIEW, VERIFIED, REJECTED, SUPERSEDED
    reviewer_identity = Column(String(100), nullable=True)
    reviewer_notes = Column(Text, nullable=True)
    label_source = Column(String(64), nullable=False)
    data_quality_status = Column(String(40), nullable=False, default="SUFFICIENT_DATA")
    provenance = Column(String(64), nullable=False)  # REAL_MEASURED, LAB_CONFIRMED, EXPERT_ANNOTATED, SIMULATED_DATA, DISPENSED_FEED_ADHERENCE
    is_simulated = Column(Boolean, nullable=False, default=False, index=True)
    training_eligible = Column(Boolean, nullable=False, default=False, index=True)
    revision_number = Column(Integer, nullable=False, default=1)
    revision_history = Column(JSON, default=list)
    created_at = Column(DateTime, nullable=False, default=utc_now, index=True)
    updated_at = Column(DateTime, nullable=False, default=utc_now, onupdate=utc_now)


class ActiveLearningCandidateRecord(Base):
    """
    Human-in-the-loop active learning review queue candidate selected from actual model
    uncertainties, prediction errors, drift windows, or underrepresented classes.
    """
    __tablename__ = "active_learning_candidates"
    __table_args__ = (
        UniqueConstraint("farm_id", "domain", "observation_ref", name="uq_al_candidate_obs"),
        Index("ix_al_candidates_farm_status_prio", "farm_id", "review_status", "review_priority"),
    )

    id = Column(Integer, primary_key=True, index=True)
    candidate_id = Column(String(64), unique=True, nullable=False, index=True)
    domain = Column(String(40), nullable=False, index=True)
    model_id = Column(String(64), nullable=False, index=True)
    model_version = Column(String(32), nullable=False)
    dataset_ref = Column(String(96), nullable=True)
    observation_ref = Column(String(128), nullable=False, index=True)
    prediction_id = Column(String(64), ForeignKey("prediction_records.prediction_id"), nullable=True, index=True)
    farm_id = Column(Integer, ForeignKey("farms.id"), nullable=False, index=True)
    pond_id = Column(Integer, ForeignKey("ponds.id"), nullable=True, index=True)
    selection_strategy = Column(String(48), nullable=False)  # LOW_CONFIDENCE, PREDICTIVE_ENTROPY, MARGIN_SAMPLING, HIGH_PREDICTION_ERROR, HIGH_UNCERTAINTY, RARE_CLASS, FEATURE_DIVERSITY, DRIFT_RELATED
    selection_score = Column(Float, nullable=False)
    selection_reason = Column(Text, nullable=False)
    uncertainty_classification = Column(String(48), nullable=False, default="HEURISTIC_UNCALIBRATED")
    predicted_summary = Column(JSON, default=dict)
    feature_snapshot = Column(JSON, default=dict)
    review_priority = Column(Integer, nullable=False, default=50, index=True)  # 1-100 highest priority
    review_status = Column(String(32), nullable=False, default="PENDING", index=True)  # PENDING, IN_REVIEW, REVIEWED_VERIFIED, DISMISSED
    reviewer_identity = Column(String(100), nullable=True)
    verified_label = Column(JSON, nullable=True)
    feedback_id = Column(String(64), ForeignKey("verified_feedback.feedback_id"), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utc_now, index=True)
    reviewed_at = Column(DateTime, nullable=True)


class TrainingJobRecord(Base):
    """
    Durable training job orchestration state with idempotency, atomic claiming,
    resource limits, reproducibility metadata, and failure tracking.
    """
    __tablename__ = "training_jobs"
    __table_args__ = (
        Index("ix_training_jobs_farm_status", "farm_id", "status"),
    )

    id = Column(Integer, primary_key=True, index=True)
    job_id = Column(String(64), unique=True, nullable=False, index=True)
    idempotency_key = Column(String(128), unique=True, nullable=True, index=True)
    requested_by = Column(String(100), nullable=False)
    farm_id = Column(Integer, ForeignKey("farms.id"), nullable=False, index=True)
    pond_id = Column(Integer, ForeignKey("ponds.id"), nullable=True, index=True)
    domain = Column(String(40), nullable=False, index=True)
    trigger_type = Column(String(48), nullable=False, default="MANUAL_AUTHORIZED")
    base_model_id = Column(String(64), nullable=True)
    base_model_version = Column(String(32), nullable=True)
    dataset_version_id = Column(String(96), ForeignKey("dataset_versions.version_id"), nullable=False, index=True)
    feature_schema_version = Column(String(32), nullable=False, default="1.0.0")
    status = Column(String(32), nullable=False, default="CREATED", index=True)  # CREATED, QUEUED, VALIDATING_DATA, PREPARING_FEATURES, TRAINING, EVALUATING, REGISTERING_CANDIDATE, COMPLETED, FAILED, CANCELLED
    progress_pct = Column(Float, nullable=True)  # Measured step progress only; None if unmeasurable
    current_stage = Column(String(64), nullable=False, default="CREATED")
    training_config = Column(JSON, default=dict)
    hpo_config = Column(JSON, default=dict)
    random_seed = Column(Integer, nullable=False, default=42)
    dependency_versions = Column(JSON, default=dict)
    code_revision = Column(String(64), nullable=True)
    source_snapshot_id = Column(String(64), nullable=True)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    runtime_seconds = Column(Float, nullable=True)
    evaluation_results = Column(JSON, nullable=True)
    artifact_id = Column(String(64), nullable=True)
    artifact_checksum = Column(String(64), nullable=True)
    candidate_model_id = Column(String(64), nullable=True)
    candidate_model_version = Column(String(32), nullable=True)
    failure_category = Column(String(48), nullable=True)
    error_message = Column(Text, nullable=True)
    retry_count = Column(Integer, nullable=False, default=0)
    max_retries = Column(Integer, nullable=False, default=1)
    cancel_requested = Column(Boolean, nullable=False, default=False)
    worker_lock_id = Column(String(64), nullable=True)
    claimed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utc_now, index=True)

    trials = relationship("TrainingTrialRecord", back_populates="job", cascade="all, delete-orphan")


class TrainingTrialRecord(Base):
    """
    Recorded bounded hyperparameter optimization trial inside a training job.
    """
    __tablename__ = "training_trials"

    id = Column(Integer, primary_key=True, index=True)
    trial_id = Column(String(64), unique=True, nullable=False, index=True)
    job_id = Column(String(64), ForeignKey("training_jobs.job_id"), nullable=False, index=True)
    trial_number = Column(Integer, nullable=False)
    hyperparameters = Column(JSON, nullable=False)
    validation_metric_name = Column(String(48), nullable=False)
    validation_metric_value = Column(Float, nullable=True)
    secondary_metrics = Column(JSON, default=dict)
    status = Column(String(24), nullable=False, default="COMPLETED")
    runtime_seconds = Column(Float, nullable=False, default=0.0)
    created_at = Column(DateTime, nullable=False, default=utc_now)

    job = relationship("TrainingJobRecord", back_populates="trials")


class ModelEvaluationRecord(Base):
    """
    Independent model evaluation evidence record for candidate/champion comparison.
    """
    __tablename__ = "model_evaluations"
    __table_args__ = (
        Index("ix_model_evaluations_model_domain", "model_id", "model_version", "domain"),
    )

    id = Column(Integer, primary_key=True, index=True)
    evaluation_id = Column(String(64), unique=True, nullable=False, index=True)
    model_id = Column(String(64), nullable=False, index=True)
    model_version = Column(String(32), nullable=False, index=True)
    domain = Column(String(40), nullable=False, index=True)
    farm_id = Column(Integer, ForeignKey("farms.id"), nullable=True, index=True)
    dataset_version_id = Column(String(96), ForeignKey("dataset_versions.version_id"), nullable=False, index=True)
    feature_schema_version = Column(String(32), nullable=False)
    evaluation_window_start = Column(DateTime, nullable=True)
    evaluation_window_end = Column(DateTime, nullable=True)
    sample_count = Column(Integer, nullable=False, default=0)
    provenance = Column(String(64), nullable=False)
    is_synthetic = Column(Boolean, nullable=False, default=False)
    metrics = Column(JSON, nullable=False)
    baseline_comparison = Column(JSON, default=dict)
    uncertainty_evaluation = Column(JSON, default=dict)
    safety_metrics = Column(JSON, default=dict)
    known_limitations = Column(JSON, default=list)
    calibration_status = Column(String(48), nullable=False, default="UNCALIBRATED_EXPERIMENTAL_ESTIMATE")
    evaluated_by = Column(String(100), nullable=False, default="system")
    evaluated_at = Column(DateTime, nullable=False, default=utc_now, index=True)


class ModelArtifactRecord(Base):
    """
    Immutable versioned model artifact metadata and integrity verification record.
    """
    __tablename__ = "model_artifacts"
    __table_args__ = (
        UniqueConstraint("scope_key", "model_id", "model_version", name="uq_artifact_scope_model_version"),
    )

    id = Column(Integer, primary_key=True, index=True)
    artifact_id = Column(String(64), unique=True, nullable=False, index=True)
    scope_key = Column(String(48), nullable=False, default="global", index=True)
    model_id = Column(String(64), nullable=False, index=True)
    model_version = Column(String(32), nullable=False, index=True)
    domain = Column(String(40), nullable=False, index=True)
    farm_id = Column(Integer, ForeignKey("farms.id"), nullable=True, index=True)
    artifact_location = Column(String(255), nullable=False)
    artifact_format = Column(String(32), nullable=False)  # json_params, joblib_sklearn_verified
    artifact_checksum = Column(String(64), nullable=False)
    dataset_version_id = Column(String(96), ForeignKey("dataset_versions.version_id"), nullable=False)
    feature_schema_version = Column(String(32), nullable=False)
    preprocessing_config = Column(JSON, default=dict)
    training_config = Column(JSON, default=dict)
    evaluation_id = Column(String(64), ForeignKey("model_evaluations.evaluation_id"), nullable=True)
    dependency_versions = Column(JSON, default=dict)
    training_job_id = Column(String(64), ForeignKey("training_jobs.job_id"), nullable=True)
    is_synthetic = Column(Boolean, nullable=False, default=False)
    approval_status = Column(String(32), nullable=False, default="EXPERIMENTAL", index=True)  # EXPERIMENTAL, CANDIDATE, EVALUATED, APPROVED, DEPLOYED, REJECTED, RETIRED
    created_at = Column(DateTime, nullable=False, default=utc_now, index=True)


class ModelApprovalRecord(Base):
    """
    Explicit human governance approval/rejection audit record for candidate models.
    """
    __tablename__ = "model_approvals"

    id = Column(Integer, primary_key=True, index=True)
    approval_id = Column(String(64), unique=True, nullable=False, index=True)
    farm_id = Column(Integer, ForeignKey("farms.id"), nullable=True, index=True)
    model_id = Column(String(64), nullable=False, index=True)
    model_version = Column(String(32), nullable=False)
    domain = Column(String(40), nullable=False, index=True)
    decision = Column(String(24), nullable=False, index=True)  # REQUESTED, APPROVED, REJECTED, REVOKED
    requested_by = Column(String(100), nullable=False)
    decided_by = Column(String(100), nullable=True)
    decider_role = Column(String(32), nullable=True)
    rationale = Column(Text, nullable=False)
    evidence_summary = Column(JSON, default=dict)
    evaluation_id = Column(String(64), ForeignKey("model_evaluations.evaluation_id"), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utc_now, index=True)


class ModelPromotionRecord(Base):
    """
    Controlled promotion and rollback audit history in isolated/staging environments.
    """
    __tablename__ = "model_promotions"

    id = Column(Integer, primary_key=True, index=True)
    promotion_id = Column(String(64), unique=True, nullable=False, index=True)
    domain = Column(String(40), nullable=False, index=True)
    farm_id = Column(Integer, ForeignKey("farms.id"), nullable=True, index=True)
    environment = Column(String(32), nullable=False, default="TEST_ISOLATED")  # TEST_ISOLATED, STAGING, SHADOW
    target_model_id = Column(String(64), nullable=False)
    target_model_version = Column(String(32), nullable=False)
    previous_model_id = Column(String(64), nullable=True)
    previous_model_version = Column(String(32), nullable=True)
    action = Column(String(24), nullable=False)  # PROMOTE, ROLLBACK
    authorized_by = Column(String(100), nullable=False)
    reason = Column(Text, nullable=False)
    artifact_checksum_verified = Column(Boolean, nullable=False, default=False)
    feature_schema_compatible = Column(Boolean, nullable=False, default=False)
    status = Column(String(24), nullable=False, default="COMPLETED")
    created_at = Column(DateTime, nullable=False, default=utc_now, index=True)







