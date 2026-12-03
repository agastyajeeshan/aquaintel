import type {
  ClimateDataStatus,
  ClimateHorizonKey,
  CurrentWeatherObservation,
  MultiHorizonPondForecast,
  PondClimateAnalysis,
  PondForecastPredictions,
  PredictedMetricValue,
  WeatherForecastTimelinePoint,
} from "../types/api-contracts";

export interface PondHistoryChartPoint {
  timestamp: string;
  do?: number | null;
  temperature?: number | null;
}

export interface ClimateChartPoint {
  time: string;
  isHistorical: boolean;
  isCurrent: boolean;
  waterTemp: number | null;
  dissolvedOxygen: number | null;
  airTemp: number | null;
  rainMm: number | null;
  doLower: number | null;
  doUpper: number | null;
  doRange: [number, number] | null;
  bioSource: ClimateDataStatus;
  weatherSource: ClimateDataStatus;
}

export type PredictionMetricKey =
  | "water_temperature"
  | "dissolved_oxygen"
  | "salinity"
  | "ph"
  | "tan"
  | "unionized_nh3"
  | "water_level"
  | "biomass_kg"
  | "feed_demand_batch_kg";

const PREDICTION_FIELD_LABELS: Record<PredictionMetricKey, string> = {
  water_temperature: "Water Temperature (°C)",
  dissolved_oxygen: "Dissolved Oxygen (mg/L)",
  salinity: "Salinity (ppt)",
  ph: "pH Acidity",
  tan: "Total Ammonia Nitrogen (mg/L)",
  unionized_nh3: "Unionized NH₃ (mg/L)",
  water_level: "Pond Depth / Water Level (m)",
  biomass_kg: "Projected Biomass (kg)",
  feed_demand_batch_kg: "Feed Batch Demand (kg/batch)",
};

export interface ValidatedHorizonPredictions {
  status: "AVAILABLE" | "PARTIAL" | "UNAVAILABLE";
  targetTimestampUtc: string | null;
  metrics: Record<PredictionMetricKey, PredictedMetricValue | null>;
  missingMeasurements: string[];
  availableCount: number;
}

export function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

export function formatOptionalNumber(value: unknown, decimals = 1): string | null {
  if (!isFiniteNumber(value)) return null;
  return value.toFixed(decimals);
}

export function extractMetricValue(
  predictions: PondForecastPredictions | null | undefined,
  key: PredictionMetricKey
): PredictedMetricValue | null {
  if (!predictions || typeof predictions !== "object") {
    return null;
  }

  const raw = predictions[key];
  if (!raw || typeof raw !== "object" || !isFiniteNumber(raw.value)) {
    return null;
  }

  return {
    value: raw.value,
    unit: typeof raw.unit === "string" ? raw.unit : undefined,
    lower_90: isFiniteNumber(raw.lower_90) ? raw.lower_90 : undefined,
    upper_90: isFiniteNumber(raw.upper_90) ? raw.upper_90 : undefined,
    persistence_baseline: isFiniteNumber(raw.persistence_baseline)
      ? raw.persistence_baseline
      : undefined,
    saturation_ceiling: isFiniteNumber(raw.saturation_ceiling)
      ? raw.saturation_ceiling
      : undefined,
    toxic_threshold: isFiniteNumber(raw.toxic_threshold) ? raw.toxic_threshold : undefined,
    feed_curtailment_active:
      typeof raw.feed_curtailment_active === "boolean"
        ? raw.feed_curtailment_active
        : undefined,
  };
}

export function validateHorizonForecast(
  forecast: MultiHorizonPondForecast | null | undefined,
  horizon: ClimateHorizonKey
): ValidatedHorizonPredictions {
  const keys: PredictionMetricKey[] = [
    "water_temperature",
    "dissolved_oxygen",
    "salinity",
    "ph",
    "tan",
    "unionized_nh3",
    "water_level",
    "biomass_kg",
    "feed_demand_batch_kg",
  ];

  const metrics = {} as Record<PredictionMetricKey, PredictedMetricValue | null>;
  const missingMeasurements: string[] = [];

  const horizonEntry = forecast?.horizons?.[horizon];
  const predictions = horizonEntry?.predictions ?? null;

  let availableCount = 0;
  for (const key of keys) {
    const validated = extractMetricValue(predictions, key);
    metrics[key] = validated;
    if (validated) {
      availableCount += 1;
    } else {
      missingMeasurements.push(PREDICTION_FIELD_LABELS[key]);
    }
  }

  const status: "AVAILABLE" | "PARTIAL" | "UNAVAILABLE" =
    availableCount === 0
      ? "UNAVAILABLE"
      : availableCount === keys.length
      ? "AVAILABLE"
      : "PARTIAL";

  return {
    status,
    targetTimestampUtc: horizonEntry?.target_timestamp_utc ?? null,
    metrics,
    missingMeasurements,
    availableCount,
  };
}

export interface TimelineBuildInput {
  pondHistory?: PondHistoryChartPoint[] | null;
  pondAnalysis?: PondClimateAnalysis | null;
  pondForecast?: MultiHorizonPondForecast | null;
  forecastTimeline?: WeatherForecastTimelinePoint[] | null;
  weatherData?: CurrentWeatherObservation | null;
  directDataStatus: ClimateDataStatus;
  forecastStatus: ClimateDataStatus;
  weatherStatus: ClimateDataStatus;
}

export interface TimelineBuildResult {
  points: ClimateChartPoint[];
  hasHistoricalSeries: boolean;
  hasPredictedSeries: boolean;
  missingTimelineHorizonFields: string[];
}

const CHART_HORIZON_MAP: Record<number, ClimateHorizonKey> = {
  3: "3h",
  6: "6h",
  12: "12h",
  24: "24h",
};

export function buildClimateTimelineData(input: TimelineBuildInput): TimelineBuildResult {
  const {
    pondHistory,
    pondAnalysis,
    pondForecast,
    forecastTimeline,
    weatherData,
    directDataStatus,
    forecastStatus,
    weatherStatus,
  } = input;

  const points: ClimateChartPoint[] = [];
  let hasHistoricalSeries = false;
  let hasPredictedSeries = false;
  const missingFieldsSet = new Set<string>();

  // 1. Validated backend historical pond readings (never synthesized client-side)
  if (Array.isArray(pondHistory) && pondHistory.length > 0) {
    const recentHistory = pondHistory.slice(-12);
    for (const item of recentHistory) {
      const doVal = isFiniteNumber(item?.do) ? item.do : null;
      const tempVal = isFiniteNumber(item?.temperature) ? item.temperature : null;
      if (doVal !== null || tempVal !== null) {
        hasHistoricalSeries = true;
        points.push({
          time: String(item.timestamp || "Prev"),
          isHistorical: true,
          isCurrent: false,
          waterTemp: tempVal,
          dissolvedOxygen: doVal,
          airTemp: null,
          rainMm: null,
          doLower: null,
          doUpper: null,
          doRange: null,
          bioSource: directDataStatus,
          weatherSource: "UNAVAILABLE",
        });
      }
    }
  }

  // 2. Current observation anchor (only if real/validated readings are present)
  const direct = pondAnalysis?.biological_status?.direct_measurements;
  const currentTemp = isFiniteNumber(direct?.water_temperature_c)
    ? direct.water_temperature_c
    : null;
  const currentDO = isFiniteNumber(direct?.dissolved_oxygen_mg_l)
    ? direct.dissolved_oxygen_mg_l
    : null;
  const currentAirTemp = isFiniteNumber(weatherData?.air_temperature_c)
    ? weatherData.air_temperature_c
    : null;
  const currentRain = isFiniteNumber(weatherData?.rainfall_mm)
    ? weatherData.rainfall_mm
    : null;

  if (
    currentTemp !== null ||
    currentDO !== null ||
    currentAirTemp !== null ||
    currentRain !== null
  ) {
    points.push({
      time: "Now",
      isHistorical: false,
      isCurrent: true,
      waterTemp: currentTemp,
      dissolvedOxygen: currentDO,
      airTemp: currentAirTemp,
      rainMm: currentRain,
      doLower: null,
      doUpper: null,
      doRange: null,
      bioSource:
        currentTemp !== null || currentDO !== null ? directDataStatus : "UNAVAILABLE",
      weatherSource:
        currentAirTemp !== null || currentRain !== null ? weatherStatus : "UNAVAILABLE",
    });
  }

  // 3. Future weather + validated multi-horizon pond predictions (up to +24h)
  const safeWeatherTimeline = Array.isArray(forecastTimeline)
    ? forecastTimeline.slice(0, 24)
    : [];

  if (safeWeatherTimeline.length > 0) {
    safeWeatherTimeline.forEach((w, idx) => {
      const h = isFiniteNumber(w?.hour_offset) ? w.hour_offset : idx + 1;
      const hKey = CHART_HORIZON_MAP[h];
      const horizonEntry = hKey ? pondForecast?.horizons?.[hKey] : undefined;
      const preds = horizonEntry?.predictions;

      const doMetric = hKey ? extractMetricValue(preds, "dissolved_oxygen") : null;
      const tempMetric = hKey ? extractMetricValue(preds, "water_temperature") : null;

      if (hKey && !doMetric) {
        missingFieldsSet.add(`${hKey}: Dissolved Oxygen (mg/L)`);
      }
      if (hKey && !tempMetric) {
        missingFieldsSet.add(`${hKey}: Water Temperature (°C)`);
      }

      if (doMetric || tempMetric) {
        hasPredictedSeries = true;
      }

      const doLower = doMetric?.lower_90 ?? null;
      const doUpper = doMetric?.upper_90 ?? null;
      const doRange: [number, number] | null =
        doLower !== null && doUpper !== null ? [doLower, doUpper] : null;

      const hasValidPredictionPoint = doMetric !== null || tempMetric !== null;
      const resolvedBioStatus: ClimateDataStatus = hasValidPredictionPoint
        ? forecastStatus === "CACHED" || forecastStatus === "STALE"
          ? forecastStatus
          : "PREDICTED"
        : "UNAVAILABLE";

      points.push({
        time: `+${h}h`,
        isHistorical: false,
        isCurrent: false,
        waterTemp: tempMetric ? tempMetric.value : null,
        dissolvedOxygen: doMetric ? doMetric.value : null,
        airTemp: isFiniteNumber(w?.air_temperature_c) ? w.air_temperature_c : null,
        rainMm: isFiniteNumber(w?.rainfall_mm) ? w.rainfall_mm : null,
        doLower,
        doUpper,
        doRange,
        bioSource: resolvedBioStatus,
        weatherSource: weatherData?.is_simulated ? "SIMULATED" : "PREDICTED",
      });
    });
  } else if (pondForecast?.horizons) {
    // Even if hourly atmospheric timeline is unavailable, still plot discrete valid forecast horizons
    for (const h of [3, 6, 12, 24] as const) {
      const hKey = CHART_HORIZON_MAP[h];
      const preds = pondForecast.horizons[hKey]?.predictions;
      const doMetric = extractMetricValue(preds, "dissolved_oxygen");
      const tempMetric = extractMetricValue(preds, "water_temperature");

      if (!doMetric) missingFieldsSet.add(`${hKey}: Dissolved Oxygen (mg/L)`);
      if (!tempMetric) missingFieldsSet.add(`${hKey}: Water Temperature (°C)`);

      if (doMetric || tempMetric) {
        hasPredictedSeries = true;
        const doLower = doMetric?.lower_90 ?? null;
        const doUpper = doMetric?.upper_90 ?? null;
        points.push({
          time: `+${h}h`,
          isHistorical: false,
          isCurrent: false,
          waterTemp: tempMetric ? tempMetric.value : null,
          dissolvedOxygen: doMetric ? doMetric.value : null,
          airTemp: null,
          rainMm: null,
          doLower,
          doUpper,
          doRange: doLower !== null && doUpper !== null ? [doLower, doUpper] : null,
          bioSource:
            forecastStatus === "CACHED" || forecastStatus === "STALE"
              ? forecastStatus
              : "PREDICTED",
          weatherSource: "UNAVAILABLE",
        });
      }
    }
  }

  return {
    points,
    hasHistoricalSeries,
    hasPredictedSeries,
    missingTimelineHorizonFields: Array.from(missingFieldsSet),
  };
}
