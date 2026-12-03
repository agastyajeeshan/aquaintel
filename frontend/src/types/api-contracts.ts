/**
 * AQUAINTEL SHARED API CONTRACTS
 * 
 * Reusable, framework-agnostic TypeScript definitions defining the complete
 * client-server contract for AquaIntel Web, Edge Gateways, and Android Mobile Applications.
 * 
 * SENSE → VALIDATE → ANALYZE → PREDICT → DECIDE → ACT → VERIFY
 */

// ==========================================
// 1. GENERIC API RESPONSE & ERROR ENVELOPES
// ==========================================

export interface ApiResponse<T = any> {
  success: boolean;
  data: T;
  message?: string;
  timestamp: string; // ISO-8601 UTC (e.g. 2026-11-03T01:30:00Z)
  request_id?: string;
}

export interface PaginatedResponse<T = any> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface ApiErrorDetail {
  code: string;
  message: string;
  field?: string;
  details?: Record<string, any>;
}

export interface ApiErrorResponse {
  success: false;
  status: number;
  error: {
    code: string;
    message: string;
    details?: ApiErrorDetail[];
  };
  timestamp: string;
  path: string;
}

// ==========================================
// 2. USER, AUTHENTICATION & ACCESS CONTROL
// ==========================================

export type UserRole = "PLATFORM_ADMIN" | "ADMIN" | "FARM_MANAGER" | "OPERATOR" | "VIEWER" | "RESEARCHER";

export interface UserProfile {
  id: number;
  username: string;
  email: string;
  full_name: string;
  role: UserRole;
  is_platform_admin?: boolean;
  phone?: string;
  farm_id?: number;
  is_active?: boolean;
  created_at?: string;
}

export interface AuthCredentials {
  username: string;
  password: string;
  device_id?: string;
  client_type?: "WEB" | "ANDROID" | "EDGE_GATEWAY";
}

export interface AuthTokenResponse {
  access_token: string;
  token_type: "Bearer";
  expires_in_seconds: number;
  refresh_token?: string;
  user: UserProfile;
}

// ==========================================
// 3. FARM & INFRASTRUCTURE
// ==========================================

export interface FarmConnectivityStatus {
  internet: "ONLINE" | "OFFLINE" | "DEGRADED";
  lora_gateway: "ONLINE" | "STANDBY_OFFLINE";
  sync_queue_records: number;
  data_sync: "ACTIVE" | "QUEUED" | "FAILED";
  last_edge_heartbeat?: string;
}

export interface FarmOverview {
  farm_name: string;
  location: string;
  coordinates?: {
    latitude: number;
    longitude: number;
  };
  total_area_ha: number;
  total_ponds: number;
  healthy_ponds: number;
  warning_ponds: number;
  critical_ponds: number;
  total_biomass_kg: number;
  today_feed_kg: number;
  energy_consumption_kwh: number;
  energy_cost_inr: number;
  active_alerts_count: number;
  devices_online_ratio: string;
  connectivity: FarmConnectivityStatus;
}

// ==========================================
// 4. POND & WATER QUALITY METRICS
// ==========================================

export type PondStatus = "GREEN" | "YELLOW" | "ORANGE" | "RED";

export interface WaterQualityMetrics {
  do: number; // Dissolved Oxygen in mg/L (Target: 5.0 - 7.5 mg/L, Min: 3.8 mg/L)
  ph: number; // Acidity/Alkalinity pH units (Target: 7.5 - 8.3)
  temperature: number; // Water Temperature in Celsius (°C)
  ammonia: number; // Total Ammonia Nitrogen (TAN) in mg/L
  salinity: number; // Salinity in parts per thousand (ppt)
  turbidity: number; // Turbidity (NTU or Secchi disc cm)
  nitrite?: number; // Nitrite (NO2-) in mg/L
  water_depth_m?: number; // Water Depth in meters
  stale?: boolean; // True if sensor readings exceed freshness threshold (>60s)
  last_updated?: string; // ISO-8601 UTC timestamp
}

export interface AeratorSummary {
  active_count: number;
  total_count: number;
  status: "NORMAL" | "DEFICIT" | "EMERGENCY_BOOST" | "ALL_STOPPED";
}

export interface FeedingSummary {
  status: "NORMAL" | "REDUCED" | "LOCKOUT" | "COMPLETED";
  dispensed_today_kg: number;
  daily_quota_kg: number;
  next_feeding_time: string;
}

export interface PondSummary {
  id: number;
  pond_number: number;
  name: string;
  area_ha: number;
  water_volume_m3: number;
  shrimp_species: string;
  current_age_days: number;
  stocking_date?: string;
  estimated_biomass_kg: number;
  survival_rate_pct: number;
  target_fcr: number;
  status: PondStatus;
  active_event?: string;
  water_quality: WaterQualityMetrics;
  aerator_summary: AeratorSummary;
  feeding_summary: FeedingSummary;
  disease_risk: "LOW" | "MEDIUM" | "HIGH" | "CRITICAL" | "UNKNOWN";
  disease_risk_score: number;
}

// ==========================================
// 5. IOT SENSOR & TELEMETRY PACKETS
// ==========================================

export type SensorType = "DO" | "PH" | "TEMP" | "SALINITY" | "ORP" | "TURBIDITY" | "DEPTH";

export interface SensorStatus {
  sensor_id: string;
  sensor_type: SensorType;
  pond_id: number;
  value: number;
  unit: string;
  is_valid: boolean;
  probe_status: "NORMAL" | "FAULT" | "CALIBRATION_REQUIRED" | "DISCONNECTED";
  last_calibrated_at?: string;
}

export interface IoTDeviceItem {
  id: number;
  device_id: string;
  pond_id?: number;
  device_type: string;
  status: "ONLINE" | "WARNING" | "OFFLINE";
  battery_pct: number;
  signal_rssi_dbm: number;
  signal_quality: string;
  firmware_version: string;
  ip_address: string;
  uptime_hours: number;
  last_seen_seconds_ago: number;
}

export interface TelemetryPacket {
  packet_id: string;
  gateway_id: string;
  pond_id: number;
  timestamp: string; // ISO-8601 UTC
  source: "PHYSICAL_SENSOR" | "EDGE_SIMULATION" | "CLOUD_SYNTHETIC";
  metrics: WaterQualityMetrics;
  sensors: SensorStatus[];
  battery_level_pct?: number;
  rssi_dbm?: number;
}

export interface WebSocketTelemetryMessage {
  event: "telemetry_update" | "alert_triggered" | "command_acknowledged" | "connection_heartbeat";
  data: TelemetryPacket | any;
  timestamp: string;
}

// ==========================================
// 6. EQUIPMENT & ACTUATION
// ==========================================

export type AeratorOperationalState = "RUNNING" | "STANDBY" | "STOPPED" | "EMERGENCY";

export interface AeratorItem {
  id: number;
  pond_id: number;
  aerator_code: string;
  name: string;
  aerator_type: "SURFACE_PADDLEWHEEL" | "DIFFUSED_AIR" | "JET_AERATOR" | "ASPIRATOR";
  power_rating_kw: number;
  status: AeratorOperationalState;
  mode: "AUTO" | "MANUAL" | "EMERGENCY_LOCK";
  pond_do: number;
  runtime_hours_today: number;
  total_kwh_today: number;
  reason?: string;
  can_switch?: boolean;
}

export interface FeederItem {
  id: number;
  pond_id: number;
  feeder_code: string;
  name: string;
  status: "ONLINE" | "FEEDING" | "STANDBY" | "EMPTY" | "LOCKOUT";
  hopper_capacity_kg: number;
  current_feed_level_kg: number;
  feed_type: string;
  feeding_mode: "SCHEDULED" | "DEMAND_CV" | "MANUAL";
  daily_quota_kg: number;
  dispensed_today_kg: number;
  recommended_today_kg: number;
  reduction_reason?: string;
  reduction_percentage: number;
  next_feeding_time: string;
}

// ==========================================
// 7. COMMAND LIFECYCLE & SAFETY CONTRACTS
// ==========================================

export type CommandLifecycleStage =
  | "REQUESTED"      // Client validated interlocks and prepared payload
  | "COMMAND_SENT"   // Dispatched over HTTPS/WSS to edge gateway
  | "ACKNOWLEDGED"   // Industrial controller (RTU/ESP32) accepted command
  | "VERIFIED"       // Physical telemetry confirmed actuation (e.g. current draw or DO change)
  | "FAILED"         // Command rejected by safety interlock or hardware fault
  | "TIMEOUT";       // No acknowledgment within timeout threshold

export interface EquipmentCommandRequest {
  command_id: string;
  target_subsystem: "AERATION" | "FEEDING" | "PUMP" | "MODE_SWITCH";
  target_device_id: number;
  pond_id: number;
  action: "START" | "STOP" | "SET_SPEED" | "DISPENSE" | "OVERRIDE";
  parameters?: Record<string, any>;
  operator_id?: string;
  operator_role?: UserRole;
  client_timestamp: string; // ISO-8601 UTC
}

export interface EquipmentCommandResponse {
  command_id: string;
  status: CommandLifecycleStage;
  target_device_id: number;
  executed_at?: string;
  acknowledged_by?: "EDGE_CONTROLLER" | "CLOUD_SYNTHETIC";
  telemetry_verification?: {
    verified: boolean;
    sensor_reading_before?: number;
    sensor_reading_after?: number;
  };
  safety_hold?: boolean;
  rejection_reason?: string;
}

// ==========================================
// 8. PREDICTIVE INTELLIGENCE & FORECASTING
// ==========================================

export type ClimateHorizonKey = "3h" | "6h" | "12h" | "24h" | "72h" | "168h";
export type ForecastHorizon = ClimateHorizonKey | "7d";

export type ClimateDataStatus =
  | "LIVE"
  | "PREDICTED"
  | "SIMULATED"
  | "CACHED"
  | "STALE"
  | "UNAVAILABLE";

export interface PredictedMetricValue {
  value: number;
  unit?: string;
  lower_90?: number;
  upper_90?: number;
  persistence_baseline?: number;
  saturation_ceiling?: number;
  toxic_threshold?: number;
  feed_curtailment_active?: boolean;
}

export interface PondForecastPredictions {
  water_temperature?: PredictedMetricValue | null;
  dissolved_oxygen?: PredictedMetricValue | null;
  salinity?: PredictedMetricValue | null;
  ph?: PredictedMetricValue | null;
  tan?: PredictedMetricValue | null;
  unionized_nh3?: PredictedMetricValue | null;
  water_level?: PredictedMetricValue | null;
  biomass_kg?: PredictedMetricValue | null;
  feed_demand_batch_kg?: PredictedMetricValue | null;
  nitrite?: PredictedMetricValue | null;
  turbidity?: PredictedMetricValue | null;
}

export interface PondForecastHorizonEntry {
  horizon_hours: number;
  target_timestamp_utc: string;
  predictions: PondForecastPredictions;
}

export interface MultiHorizonPondForecast {
  pond_id: number;
  pond_name: string;
  forecast_generated_at: string;
  data_freshness_seconds: number;
  horizons: Partial<Record<ClimateHorizonKey, PondForecastHorizonEntry>>;
}

export interface WeatherForecastTimelinePoint {
  timestamp_utc: string;
  hour_offset: number;
  air_temperature_c: number;
  relative_humidity_pct: number;
  rainfall_mm: number;
  rainfall_probability_pct?: number;
  solar_radiation_wm2: number;
  cloud_cover_pct?: number;
  wind_speed_kmh: number;
}

export interface WeatherForecastResponse {
  status: string;
  forecast: {
    farm_coordinates?: {
      latitude: number;
      longitude: number;
      location: string;
    };
    forecast_generated_at: string;
    provider: string;
    horizons_hours: number;
    timeline: WeatherForecastTimelinePoint[];
  };
}

export interface PondClimateAnalysis {
  pond_id: number;
  pond_name: string;
  analysis_timestamp_utc: string;
  active_condition: {
    key: string;
    title: string;
    severity: "NORMAL" | "WARNING" | "HIGH" | "CRITICAL" | string;
    detected_stressors: string[];
  };
  biological_status: {
    direct_measurements: {
      water_temperature_c?: number | null;
      dissolved_oxygen_mg_l?: number | null;
      salinity_ppt?: number | null;
      ph?: number | null;
      tan_mg_l?: number | null;
      water_level_m?: number | null;
    };
    calculated_estimates: {
      unionized_ammonia_nh3_mg_l?: number | null;
      do_saturation_ceiling_mg_l?: number | null;
      do_saturation_percentage?: number | null;
      formula_used?: string;
    };
  };
  atmospheric_context?: {
    air_temperature_c?: number | null;
    relative_humidity_pct?: number | null;
    rainfall_mm?: number | null;
    solar_radiation_wm2?: number | null;
    wind_speed_kmh?: number | null;
    next_6h_forecast_rain_mm?: number | null;
    weather_provider?: string;
    is_weather_simulated?: boolean;
  };
  adaptive_recommendations: {
    aeration_action?: string;
    feeding_action?: string;
    recommended_feed_adjustment_pct?: number;
    actionable_steps?: string[];
    operator_approval_required?: boolean;
    automation_safety_mode?: string;
  };
}

export interface BenchmarkHorizonMetric {
  model_mae: number;
  persistence_mae?: number;
  seasonal_naive_mae?: number;
  model_rmse: number;
  persistence_rmse?: number;
  seasonal_naive_rmse?: number;
}

export interface ClimateModelBenchmarks {
  validation_method: string;
  metrics: Record<string, Record<string, BenchmarkHorizonMetric>>;
  uncertainty_method: string;
  data_freshness: string;
}

export interface ClimateBenchmarksResponse {
  status: string;
  benchmarks: ClimateModelBenchmarks;
}

// ==========================================
// 9. DISEASE INTELLIGENCE & BIO-SECURITY
// ==========================================

export interface DiseaseRiskAssessment {
  disease_key: "WSSV" | "EHP" | "EMS_AHPND" | "BLACK_GILL" | "VIBRIOSIS";
  disease_name: string;
  pathogen: string;
  risk_score: number; // 0 - 100 scale
  risk_level: "LOW" | "MEDIUM" | "HIGH" | "CRITICAL" | "UNKNOWN";
  contributors: Record<string, number>; // Factor -> percentage contribution
  explanations: string[];
  recommendations: string[];
  is_clinical_diagnosis: false; // Decision-support only!
  disclaimer: string;
}

// ==========================================
// 10. WEATHER OBSERVATIONS
// ==========================================

export interface WeatherObservation {
  timestamp: string;
  temperature_c: number;
  relative_humidity_pct: number;
  rainfall_mm: number;
  wind_speed_kmh: number;
  wind_direction_deg: number;
  surface_pressure_hpa: number;
  weather_condition: string;
  cloud_cover_pct?: number;
  location_name: string;
}

export interface CurrentWeatherObservation {
  air_temperature_c?: number | null;
  relative_humidity_pct?: number | null;
  rainfall_mm?: number | null;
  rainfall_probability_pct?: number | null;
  wind_speed_kmh?: number | null;
  wind_direction_deg?: number | null;
  cloud_cover_pct?: number | null;
  solar_radiation_wm2?: number | null;
  atmospheric_pressure_hpa?: number | null;
  weather_code?: number | null;
  weather_description?: string | null;
  timestamp_utc?: string | null;
  provider_name?: string | null;
  is_simulated?: boolean;
  data_freshness_seconds?: number | null;
  location_name?: string | null;
}

export interface CurrentWeatherResponse {
  status: string;
  weather: CurrentWeatherObservation | null;
  location_name?: string;
  provider?: string;
  is_simulated?: boolean;
  data_freshness_seconds?: number;
}

// ==========================================
// 11. ALERTS & NOTIFICATIONS
// ==========================================

export type AlertSeverity = "INFO" | "WARNING" | "HIGH" | "CRITICAL";
export type AlertStatus = "ACTIVE" | "ACKNOWLEDGED" | "RESOLVED" | "IGNORED";

export interface AlertItem {
  id: number;
  pond_id?: number;
  alert_type: string;
  severity: AlertSeverity;
  title: string;
  description: string;
  cause?: string;
  recommended_action?: string;
  status: AlertStatus;
  acknowledged_by?: string;
  resolved_by?: string;
  created_at: string;
  acknowledged_at?: string;
  resolved_at?: string;
}

// ==========================================
// 12. REPORTS & ANALYTICS
// ==========================================

export interface DailyFarmReport {
  report_date: string; // YYYY-MM-DD
  farm_name: string;
  total_ponds: number;
  total_feed_dispensed_kg: number;
  total_energy_kwh: number;
  average_fcr: number;
  mortality_count: number;
  abnormal_events_count: number;
  ponds_summary: Array<{
    pond_id: number;
    pond_number: number;
    do_min: number;
    do_max: number;
    ph_min: number;
    ph_max: number;
    temp_avg: number;
    feed_kg: number;
    status: PondStatus;
  }>;
}
