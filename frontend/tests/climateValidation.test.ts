import test from "node:test";
import assert from "node:assert/strict";
import {
  buildClimateTimelineData,
  extractMetricValue,
  formatOptionalNumber,
  validateHorizonForecast,
} from "../src/utils/climateValidation.ts";
import type { MultiHorizonPondForecast } from "../src/types/api-contracts.ts";

const sampleValidForecast: MultiHorizonPondForecast = {
  pond_id: 1,
  pond_name: "Pond 01",
  forecast_generated_at: "2026-11-11T12:00:00Z",
  data_freshness_seconds: 12,
  horizons: {
    "3h": {
      horizon_hours: 3,
      target_timestamp_utc: "2026-11-11T15:00:00Z",
      predictions: {
        water_temperature: { value: 30.2, unit: "°C", lower_90: 29.7, upper_90: 30.7 },
        dissolved_oxygen: { value: 5.4, unit: "mg/L", lower_90: 4.9, upper_90: 5.9, saturation_ceiling: 7.5 },
        salinity: { value: 20.1, unit: "ppt", lower_90: 19.7, upper_90: 20.5 },
        ph: { value: 8.1, unit: "pH", lower_90: 7.9, upper_90: 8.3 },
        tan: { value: 0.04, unit: "mg/L" },
        unionized_nh3: { value: 0.003, unit: "mg/L", lower_90: 0, upper_90: 0.01 },
        water_level: { value: 1.25, unit: "m", lower_90: 1.22, upper_90: 1.28 },
        biomass_kg: { value: 1280.5, unit: "kg" },
        feed_demand_batch_kg: { value: 0, unit: "kg/batch", feed_curtailment_active: true },
      },
    },
    "24h": {
      horizon_hours: 24,
      target_timestamp_utc: "2026-11-12T12:00:00Z",
      predictions: {
        water_temperature: { value: 31.1, unit: "°C", lower_90: 30.3, upper_90: 31.9 },
        dissolved_oxygen: { value: 6.0, unit: "mg/L", lower_90: 5.1, upper_90: 6.9, saturation_ceiling: 7.4 },
        salinity: { value: 20.0, unit: "ppt", lower_90: 19.3, upper_90: 20.7 },
        ph: { value: 8.2, unit: "pH", lower_90: 8.0, upper_90: 8.4 },
        tan: { value: 0.05, unit: "mg/L" },
        unionized_nh3: { value: 0.004, unit: "mg/L", lower_90: 0, upper_90: 0.012 },
        water_level: { value: 1.24, unit: "m", lower_90: 1.2, upper_90: 1.28 },
        biomass_kg: { value: 1295.0, unit: "kg" },
        feed_demand_batch_kg: { value: 7.8, unit: "kg/batch", feed_curtailment_active: false },
      },
    },
  },
};

test("validateHorizonForecast validates snake_case backend predictions and preserves 0 values", () => {
  const res = validateHorizonForecast(sampleValidForecast, "3h");
  assert.equal(res.status, "AVAILABLE");
  assert.equal(res.availableCount, 9);
  assert.deepEqual(res.missingMeasurements, []);
  assert.equal(res.metrics.dissolved_oxygen?.value, 5.4);
  assert.equal(res.metrics.feed_demand_batch_kg?.value, 0);
  assert.equal(formatOptionalNumber(0, 1), "0.0");
});

test("extractMetricValue safely rejects null, undefined, and non-finite prediction values", () => {
  assert.equal(extractMetricValue(null, "dissolved_oxygen"), null);
  assert.equal(
    extractMetricValue(
      { dissolved_oxygen: { value: Number.NaN, unit: "mg/L" } },
      "dissolved_oxygen"
    ),
    null
  );
  assert.equal(
    extractMetricValue({ dissolved_oxygen: null }, "dissolved_oxygen"),
    null
  );
});

test("validateHorizonForecast reports missing dissolved_oxygen cleanly without throwing", () => {
  const partialForecast: MultiHorizonPondForecast = {
    pond_id: 1,
    pond_name: "Pond 01",
    forecast_generated_at: "2026-11-11T12:00:00Z",
    data_freshness_seconds: 12,
    horizons: {
      "24h": {
        horizon_hours: 24,
        target_timestamp_utc: "2026-11-12T12:00:00Z",
        predictions: {
          water_temperature: { value: 30.8, unit: "°C" },
          dissolved_oxygen: null,
        },
      },
    },
  };

  const res = validateHorizonForecast(partialForecast, "24h");
  assert.equal(res.status, "PARTIAL");
  assert.equal(res.metrics.water_temperature?.value, 30.8);
  assert.equal(res.metrics.dissolved_oxygen, null);
  assert.ok(res.missingMeasurements.includes("Dissolved Oxygen (mg/L)"));
});

test("buildClimateTimelineData plots verified backend horizon predictions without fabricating missing history or hourly DO", () => {
  const result = buildClimateTimelineData({
    pondHistory: [],
    pondAnalysis: {
      pond_id: 1,
      pond_name: "Pond 01",
      analysis_timestamp_utc: "2026-11-11T12:00:00Z",
      active_condition: {
        key: "NORMAL_EQUILIBRIUM",
        title: "Normal",
        severity: "NORMAL",
        detected_stressors: [],
      },
      biological_status: {
        direct_measurements: {
          water_temperature_c: 29.5,
          dissolved_oxygen_mg_l: 6.1,
        },
        calculated_estimates: {},
      },
      adaptive_recommendations: {},
    },
    pondForecast: sampleValidForecast,
    forecastTimeline: [
      { timestamp_utc: "t1", hour_offset: 1, air_temperature_c: 31, relative_humidity_pct: 70, rainfall_mm: 0, solar_radiation_wm2: 500, wind_speed_kmh: 10 },
      { timestamp_utc: "t2", hour_offset: 2, air_temperature_c: 32, relative_humidity_pct: 68, rainfall_mm: 0, solar_radiation_wm2: 600, wind_speed_kmh: 10 },
      { timestamp_utc: "t3", hour_offset: 3, air_temperature_c: 33, relative_humidity_pct: 65, rainfall_mm: 1.5, solar_radiation_wm2: 700, wind_speed_kmh: 12 },
    ],
    weatherData: { air_temperature_c: 30.5, rainfall_mm: 0, is_simulated: true },
    directDataStatus: "SIMULATED",
    forecastStatus: "PREDICTED",
    weatherStatus: "SIMULATED",
  });

  assert.equal(result.hasHistoricalSeries, false);
  assert.equal(result.hasPredictedSeries, true);

  const nowPoint = result.points.find((p) => p.time === "Now");
  assert.equal(nowPoint?.dissolvedOxygen, 6.1);
  assert.equal(nowPoint?.bioSource, "SIMULATED");

  // +1h is not a model horizon -> should NOT fabricate DO or water temp
  const h1Point = result.points.find((p) => p.time === "+1h");
  assert.equal(h1Point?.dissolvedOxygen, null);
  assert.equal(h1Point?.waterTemp, null);
  assert.equal(h1Point?.airTemp, 31);
  assert.equal(h1Point?.bioSource, "UNAVAILABLE");

  // +3h comes from horizons["3h"].predictions.dissolved_oxygen.value
  const h3Point = result.points.find((p) => p.time === "+3h");
  assert.equal(h3Point?.dissolvedOxygen, 5.4);
  assert.equal(h3Point?.waterTemp, 30.2);
  assert.deepEqual(h3Point?.doRange, [4.9, 5.9]);
  assert.equal(h3Point?.bioSource, "PREDICTED");
});

test("buildClimateTimelineData survives null pondForecast without crashing", () => {
  const result = buildClimateTimelineData({
    pondHistory: [{ timestamp: "10:00", do: 5.8, temperature: 29.0 }],
    pondAnalysis: null,
    pondForecast: null,
    forecastTimeline: [
      { timestamp_utc: "t3", hour_offset: 3, air_temperature_c: 32, relative_humidity_pct: 60, rainfall_mm: 0, solar_radiation_wm2: 400, wind_speed_kmh: 8 },
    ],
    weatherData: null,
    directDataStatus: "UNAVAILABLE",
    forecastStatus: "UNAVAILABLE",
    weatherStatus: "UNAVAILABLE",
  });

  assert.equal(result.hasHistoricalSeries, true);
  assert.equal(result.hasPredictedSeries, false);
  assert.ok(result.missingTimelineHorizonFields.includes("3h: Dissolved Oxygen (mg/L)"));
});
