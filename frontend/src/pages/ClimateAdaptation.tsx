import React, { useState, useEffect, useCallback, useMemo, useRef } from "react";
import {
  CloudSun,
  CloudRain,
  Sun,
  Wind,
  Droplets,
  Gauge,
  Thermometer,
  AlertTriangle,
  CheckCircle2,
  Activity,
  Sparkles,
  RefreshCw,
  ShieldAlert,
  ArrowRight,
  Clock,
} from "lucide-react";
import {
  ResponsiveContainer,
  ComposedChart,
  Line,
  Area,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
} from "recharts";

import { api } from "../services/api";
import { useApp } from "../context/AppContext";
import type {
  ClimateDataStatus,
  ClimateHorizonKey,
  ClimateModelBenchmarks,
  CurrentWeatherObservation,
  MultiHorizonPondForecast,
  PondClimateAnalysis,
  WeatherForecastTimelinePoint,
} from "../types/api-contracts";
import {
  buildClimateTimelineData,
  formatOptionalNumber,
  isFiniteNumber,
  validateHorizonForecast,
  type PondHistoryChartPoint,
} from "../utils/climateValidation";

const STATUS_STYLES: Record<ClimateDataStatus, { label: string; cls: string }> = {
  LIVE: {
    label: "LIVE",
    cls: "bg-[#EAF6EE] text-[#21845A] border-[#C6E7D2]",
  },
  PREDICTED: {
    label: "PREDICTED",
    cls: "bg-[#E6F6F7] text-[#0E6368] border-[#B6E2E5]",
  },
  SIMULATED: {
    label: "SIMULATED",
    cls: "bg-[#EFF4F0] text-[#174D39] border-[#D5E1D8]",
  },
  CACHED: {
    label: "CACHED",
    cls: "bg-[#F1F5F9] text-[#475569] border-[#CBD5E1]",
  },
  STALE: {
    label: "STALE",
    cls: "bg-[#FEF7EC] text-[#B7791F] border-[#F6DFB3]",
  },
  UNAVAILABLE: {
    label: "UNAVAILABLE",
    cls: "bg-[#FDF2F2] text-[#C84040] border-[#F7C8C8]",
  },
};

const DataStatusPill: React.FC<{ status: ClimateDataStatus; detail?: string }> = ({
  status,
  detail,
}) => {
  const cfg = STATUS_STYLES[status];
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded-md text-[10px] font-bold uppercase tracking-wider border shrink-0 ${cfg.cls}`}
    >
      {cfg.label}
      {detail ? ` • ${detail}` : ""}
    </span>
  );
};

interface UnavailableNoticeProps {
  title: string;
  errorDetail?: string | null;
  missingMeasurements?: string[];
  lastSuccessfulUpdate?: Date | null;
  onRetry: () => void;
  isRetrying?: boolean;
  tone?: "error" | "warning";
}

const UnavailableNotice: React.FC<UnavailableNoticeProps> = ({
  title,
  errorDetail,
  missingMeasurements,
  lastSuccessfulUpdate,
  onRetry,
  isRetrying,
  tone = "warning",
}) => {
  const isError = tone === "error";
  return (
    <div
      role="status"
      className={`p-4 rounded-xl border flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs ${
        isError
          ? "bg-[#FDF2F2] border-[#F7C8C8] text-[#8E2B2B]"
          : "bg-[#FEF7EC] border-[#F6DFB3] text-[#8A5A14]"
      }`}
    >
      <div className="space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <AlertTriangle
            className={`h-4 w-4 shrink-0 ${isError ? "text-[#C84040]" : "text-[#B7791F]"}`}
          />
          <span className="font-bold">{title}</span>
          <DataStatusPill status="UNAVAILABLE" />
        </div>
        {errorDetail && <p className="opacity-90">Reason: {errorDetail}</p>}
        {missingMeasurements && missingMeasurements.length > 0 && (
          <p className="opacity-90">
            Missing / unavailable measurements: {missingMeasurements.join(", ")}
          </p>
        )}
        <p className="text-[11px] opacity-80 flex items-center gap-1">
          <Clock className="h-3 w-3 shrink-0" />
          <span>
            Last successful update:{" "}
            {lastSuccessfulUpdate ? lastSuccessfulUpdate.toLocaleTimeString() : "None yet for this pond"}
          </span>
        </p>
      </div>
      <button
        type="button"
        onClick={onRetry}
        disabled={isRetrying}
        className="px-3.5 py-2 rounded-lg bg-white border border-[#E3EAE5] hover:bg-[#EFF4F0] text-[#172820] font-bold flex items-center gap-1.5 shrink-0 transition disabled:opacity-50"
      >
        <RefreshCw className={`h-3.5 w-3.5 text-[#247653] ${isRetrying ? "animate-spin" : ""}`} />
        <span>Retry</span>
      </button>
    </div>
  );
};

interface ClimateErrors {
  weather?: string | null;
  weatherForecast?: string | null;
  analysis?: string | null;
  forecast?: string | null;
  benchmarks?: string | null;
  action?: string | null;
}

const SEASONAL_PROFILES: Record<string, { label: string; risk: string; action: string }> = {
  SUMMER: {
    label: "Summer Season (Peak Solar)",
    risk: "Thermal stratification (>32°C) & high afternoon evaporation rate",
    action: "Deep jet aeration circulation; reduce midday feed portion by 20%",
  },
  MONSOON: {
    label: "Monsoon Season (Active Coastal Delta Rains)",
    risk: "Rapid salinity drop & freshwater surface layer stratification",
    action: "Continuous paddlewheel mixing during downpours; buffer with agricultural lime (CaCO3)",
  },
  POST_MONSOON: {
    label: "Post-Monsoon (High Phytoplankton & Bloom Risk)",
    risk: "Heavy algal blooms crash overnight, causing sudden pre-dawn oxygen collapse",
    action: "Run 100% aerator capacity from 22:00 to 07:00; monitor Secchi turbidity depth daily",
  },
  WINTER: {
    label: "Winter Season (Lower Ambient Water Temps)",
    risk: "Water temp < 26°C reduces shrimp metabolic digestion rate and growth velocity",
    action: "Shift feed schedules to warmest diurnal window (11:00-14:00); inspect check-trays at 120 mins",
  },
  TRANSITION: {
    label: "Seasonal Transition Window",
    risk: "Abrupt diurnal temperature swings (ΔT > 5°C in 12h) inducing physiological molting stress",
    action: "Increase check-tray vigilance; run precautionary pre-dawn aeration buffer",
  },
};

const HORIZON_OPTIONS: ClimateHorizonKey[] = ["3h", "6h", "12h", "24h", "72h", "168h"];

export const ClimateAdaptation: React.FC = () => {
  const { overview, ponds, isDemoMode, isOffline } = useApp();
  const [selectedPondId, setSelectedPondId] = useState<number>(1);
  const [loading, setLoading] = useState<boolean>(true);
  const [isRefreshing, setIsRefreshing] = useState<boolean>(false);

  const [weatherData, setWeatherData] = useState<CurrentWeatherObservation | null>(null);
  const [forecastTimeline, setForecastTimeline] = useState<WeatherForecastTimelinePoint[]>([]);
  const [pondAnalysis, setPondAnalysis] = useState<PondClimateAnalysis | null>(null);
  const [pondForecast, setPondForecast] = useState<MultiHorizonPondForecast | null>(null);
  const [pondHistory, setPondHistory] = useState<PondHistoryChartPoint[]>([]);
  const [pondOverview, setPondOverview] = useState<{ provenance?: string; is_stale?: boolean } | null>(
    null
  );
  const [benchmarks, setBenchmarks] = useState<ClimateModelBenchmarks | null>(null);

  const [errors, setErrors] = useState<ClimateErrors>({});
  const [cachedFlags, setCachedFlags] = useState<{
    weather: boolean;
    analysis: boolean;
    forecast: boolean;
  }>({ weather: false, analysis: false, forecast: false });
  const [lastUpdated, setLastUpdated] = useState<{
    weather: Date | null;
    analysis: Date | null;
    forecast: Date | null;
  }>({ weather: null, analysis: null, forecast: null });

  const [simulating, setSimulating] = useState<boolean>(false);
  const [approvalStatus, setApprovalStatus] = useState<string | null>(null);
  const [selectedHorizon, setSelectedHorizon] = useState<ClimateHorizonKey>("24h");
  const [currentSeason, setCurrentSeason] = useState<
    "SUMMER" | "MONSOON" | "POST_MONSOON" | "WINTER" | "TRANSITION"
  >("MONSOON");

  const loadedPondIdRef = useRef<number | null>(null);
  const requestSeqRef = useRef<number>(0);

  const loadData = useCallback(async (pondId: number) => {
    const seq = ++requestSeqRef.current;
    const isSwitchingPond = loadedPondIdRef.current !== pondId;

    if (isSwitchingPond) {
      setLoading(true);
      setPondAnalysis(null);
      setPondForecast(null);
      setPondHistory([]);
      setPondOverview(null);
      setLastUpdated((prev) => ({ ...prev, analysis: null, forecast: null }));
      setCachedFlags((prev) => ({ ...prev, analysis: false, forecast: false }));
    } else {
      setIsRefreshing(true);
    }

    const results = await Promise.allSettled([
      api.getWeatherCurrent(),
      api.getWeatherForecast(72),
      api.getPondClimateAnalysis(pondId),
      api.getPondMultiHorizonForecast(pondId),
      api.getClimateModelPerformance(),
      api.getPondDetail(pondId, "24h"),
    ]);

    if (seq !== requestSeqRef.current) {
      return;
    }

    const [wRes, wfRes, aRes, fRes, bRes, pdRes] = results;
    const nextErrors: ClimateErrors = {};
    const now = new Date();

    // 1. Current Weather
    if (wRes.status === "fulfilled" && wRes.value?.weather && typeof wRes.value.weather === "object") {
      setWeatherData(wRes.value.weather);
      setCachedFlags((prev) => ({ ...prev, weather: false }));
      setLastUpdated((prev) => ({ ...prev, weather: now }));
    } else {
      nextErrors.weather =
        wRes.status === "rejected"
          ? wRes.reason?.message || "Failed to load meteorological observation"
          : "Current weather payload missing";
      setCachedFlags((prev) => ({ ...prev, weather: true }));
    }

    // 2. Atmospheric Forecast Timeline
    if (wfRes.status === "fulfilled" && Array.isArray(wfRes.value?.forecast?.timeline)) {
      setForecastTimeline(wfRes.value.forecast.timeline);
    } else {
      nextErrors.weatherForecast =
        wfRes.status === "rejected"
          ? wfRes.reason?.message || "Failed to load atmospheric forecast timeline"
          : "Atmospheric timeline unavailable";
    }

    // 3. Pond Climate Analysis
    if (
      aRes.status === "fulfilled" &&
      aRes.value &&
      typeof aRes.value === "object" &&
      aRes.value.biological_status
    ) {
      setPondAnalysis(aRes.value);
      setCachedFlags((prev) => ({ ...prev, analysis: false }));
      setLastUpdated((prev) => ({ ...prev, analysis: now }));
    } else {
      nextErrors.analysis =
        aRes.status === "rejected"
          ? aRes.reason?.message || "Failed to load pond climate analysis"
          : "Pond climate analysis response incomplete";
      if (isSwitchingPond) {
        setPondAnalysis(null);
      } else {
        setCachedFlags((prev) => ({ ...prev, analysis: true }));
      }
    }

    // 4. Pond Multi-Horizon Forecast
    if (
      fRes.status === "fulfilled" &&
      fRes.value &&
      typeof fRes.value === "object" &&
      fRes.value.horizons &&
      typeof fRes.value.horizons === "object"
    ) {
      setPondForecast(fRes.value);
      setCachedFlags((prev) => ({ ...prev, forecast: false }));
      setLastUpdated((prev) => ({ ...prev, forecast: now }));
    } else {
      nextErrors.forecast =
        fRes.status === "rejected"
          ? fRes.reason?.message || "Forecast service request failed"
          : "Forecast horizon payload unavailable or invalid";
      if (isSwitchingPond) {
        setPondForecast(null);
      } else {
        setCachedFlags((prev) => ({ ...prev, forecast: true }));
      }
    }

    // 5. Benchmarks
    if (bRes.status === "fulfilled" && bRes.value?.benchmarks?.metrics) {
      setBenchmarks(bRes.value.benchmarks);
    } else {
      nextErrors.benchmarks =
        bRes.status === "rejected"
          ? bRes.reason?.message || "Failed to load model benchmarks"
          : "Model benchmark metrics unavailable";
    }

    // 6. Real historical chart series + provenance from pond detail endpoint
    if (pdRes.status === "fulfilled" && pdRes.value) {
      setPondHistory(Array.isArray(pdRes.value.chart_series) ? pdRes.value.chart_series : []);
      setPondOverview(pdRes.value.overview || null);
    } else if (isSwitchingPond) {
      setPondHistory([]);
      setPondOverview(null);
    }

    loadedPondIdRef.current = pondId;
    setErrors(nextErrors);
    setLoading(false);
    setIsRefreshing(false);
  }, []);

  useEffect(() => {
    void loadData(selectedPondId);
  }, [selectedPondId, loadData]);

  const handleScenarioInject = async (scenario: string) => {
    try {
      setSimulating(true);
      setErrors((prev) => ({ ...prev, action: null }));
      await api.simulateClimateScenario(scenario);
      await loadData(selectedPondId);
    } catch (err: any) {
      console.error("Simulation failed:", err);
      setErrors((prev) => ({
        ...prev,
        action: err?.message || "Failed to inject climate scenario",
      }));
    } finally {
      setSimulating(false);
    }
  };

  const handleApproveAction = async (actionType: string) => {
    try {
      setErrors((prev) => ({ ...prev, action: null }));
      await api.approveClimateRecommendation(
        selectedPondId,
        actionType,
        "Operator confirmed via Climate Adaptation Console"
      );
      setApprovalStatus(`Approved: ${actionType}`);
      setTimeout(() => setApprovalStatus(null), 4000);
      await loadData(selectedPondId);
    } catch (err: any) {
      console.error("Approval error:", err);
      const detail = err?.details?.detail;
      setErrors((prev) => ({
        ...prev,
        action: detail || err?.message || "Failed to record operator approval",
      }));
    }
  };

  // Validate selected horizon predictions cleanly
  const horizonValidation = useMemo(
    () => validateHorizonForecast(pondForecast, selectedHorizon),
    [pondForecast, selectedHorizon]
  );

  // Determine honest provenance statuses
  const weatherStatus: ClimateDataStatus = useMemo(() => {
    if (!weatherData) return "UNAVAILABLE";
    if (cachedFlags.weather) return "CACHED";
    if (isOffline || (weatherData.data_freshness_seconds ?? 0) > 300) return "STALE";
    if (weatherData.is_simulated || isDemoMode) return "SIMULATED";
    return "LIVE";
  }, [weatherData, cachedFlags.weather, isOffline, isDemoMode]);

  const directSensorStatus: ClimateDataStatus = useMemo(() => {
    if (!pondAnalysis) return "UNAVAILABLE";
    if (cachedFlags.analysis) return "CACHED";
    if (pondOverview?.is_stale || isOffline) return "STALE";
    if (
      isDemoMode ||
      pondOverview?.provenance === "DEMO" ||
      pondAnalysis.atmospheric_context?.is_weather_simulated
    ) {
      return "SIMULATED";
    }
    return "LIVE";
  }, [pondAnalysis, cachedFlags.analysis, pondOverview, isOffline, isDemoMode]);

  const forecastStatus: ClimateDataStatus = useMemo(() => {
    if (!pondForecast || horizonValidation.status === "UNAVAILABLE") return "UNAVAILABLE";
    if (cachedFlags.forecast) return "CACHED";
    if ((pondForecast.data_freshness_seconds ?? 0) > 300) return "STALE";
    return "PREDICTED";
  }, [pondForecast, horizonValidation.status, cachedFlags.forecast]);

  // Chart timeline status using discrete horizon forecast validation (for 3h..24h chart anchors)
  const timelineResult = useMemo(
    () =>
      buildClimateTimelineData({
        pondHistory,
        pondAnalysis,
        pondForecast,
        forecastTimeline,
        weatherData,
        directDataStatus: directSensorStatus,
        forecastStatus,
        weatherStatus,
      }),
    [
      pondHistory,
      pondAnalysis,
      pondForecast,
      forecastTimeline,
      weatherData,
      directSensorStatus,
      forecastStatus,
      weatherStatus,
    ]
  );

  const pondIds = useMemo(() => {
    if (Array.isArray(ponds) && ponds.length > 0) {
      return ponds.map((p) => p.id);
    }
    return [1, 2, 3, 4, 5, 6, 7, 8, 9, 10];
  }, [ponds]);

  // Dynamic benchmark table rows derived strictly from backend /climate/models/performance response
  const benchmarkRows = useMemo(() => {
    if (!benchmarks?.metrics) return [];
    const paramLabels: Record<string, { label: string; unit: string; colorCls: string }> = {
      water_temperature: { label: "Water Temperature", unit: "°C", colorCls: "text-emerald-700" },
      dissolved_oxygen: { label: "Dissolved Oxygen", unit: "mg/L", colorCls: "text-teal-700" },
      salinity: { label: "Salinity", unit: "ppt", colorCls: "text-blue-700" },
    };

    const rows: Array<{
      param: string;
      horizonLabel: string;
      modelMae: string;
      baselineMae: string;
      modelRmse: string;
      baselineRmse: string;
      gainPct: string | null;
      colorCls: string;
    }> = [];

    for (const [paramKey, horizonsObj] of Object.entries(benchmarks.metrics)) {
      const meta = paramLabels[paramKey] || {
        label: paramKey.replace(/_/g, " "),
        unit: "",
        colorCls: "text-slate-700",
      };
      if (!horizonsObj || typeof horizonsObj !== "object") continue;

      for (const [hzKey, metric] of Object.entries(horizonsObj)) {
        if (!metric || !isFiniteNumber(metric.model_mae) || !isFiniteNumber(metric.model_rmse)) {
          continue;
        }
        const baseMae = isFiniteNumber(metric.persistence_mae)
          ? metric.persistence_mae
          : isFiniteNumber(metric.seasonal_naive_mae)
          ? metric.seasonal_naive_mae
          : null;
        const baseName = isFiniteNumber(metric.persistence_mae)
          ? "Persistence"
          : isFiniteNumber(metric.seasonal_naive_mae)
          ? "Seasonal-Naive"
          : "Baseline";
        const baseRmse = isFiniteNumber(metric.persistence_rmse)
          ? metric.persistence_rmse
          : isFiniteNumber(metric.seasonal_naive_rmse)
          ? metric.seasonal_naive_rmse
          : null;

        const gain =
          baseMae !== null && baseMae > 0
            ? (((baseMae - metric.model_mae) / baseMae) * 100).toFixed(1)
            : null;

        rows.push({
          param: meta.label,
          horizonLabel: hzKey.replace("horizon_", "").replace("h", " Hours"),
          modelMae: `${metric.model_mae}${meta.unit ? ` ${meta.unit}` : ""}`,
          baselineMae:
            baseMae !== null
              ? `${baseMae}${meta.unit ? ` ${meta.unit}` : ""} (${baseName})`
              : "Unavailable",
          modelRmse: `${metric.model_rmse}${meta.unit ? ` ${meta.unit}` : ""}`,
          baselineRmse:
            baseRmse !== null ? `${baseRmse}${meta.unit ? ` ${meta.unit}` : ""}` : "Unavailable",
          gainPct: gain,
          colorCls: meta.colorCls,
        });
      }
    }

    return rows;
  }, [benchmarks]);

  if (loading) {
    return (
      <div className="flex items-center justify-center min-h-[420px]">
        <div className="flex flex-col items-center space-y-3 text-slate-500">
          <RefreshCw className="h-8 w-8 animate-spin text-teal-600" />
          <p className="text-sm font-medium">
            Loading meteorological observations &amp; predictions for Pond{" "}
            {selectedPondId.toString().padStart(2, "0")}...
          </p>
        </div>
      </div>
    );
  }

  const condition = pondAnalysis?.active_condition ?? null;
  const direct = pondAnalysis?.biological_status?.direct_measurements ?? null;
  const calculated = pondAnalysis?.biological_status?.calculated_estimates ?? null;
  const recommendations = pondAnalysis?.adaptive_recommendations ?? null;
  const pred = horizonValidation.metrics;

  const airTempStr = formatOptionalNumber(weatherData?.air_temperature_c, 1);
  const humidityStr = formatOptionalNumber(weatherData?.relative_humidity_pct, 0);
  const rainfallStr = formatOptionalNumber(weatherData?.rainfall_mm, 1);
  const solarStr = formatOptionalNumber(weatherData?.solar_radiation_wm2, 0);
  const windStr = formatOptionalNumber(weatherData?.wind_speed_kmh, 1);
  const pressureStr = formatOptionalNumber(weatherData?.atmospheric_pressure_hpa, 1);

  const directDO = formatOptionalNumber(direct?.dissolved_oxygen_mg_l, 2);
  const directTemp = formatOptionalNumber(direct?.water_temperature_c, 1);
  const directSalinity = formatOptionalNumber(direct?.salinity_ppt, 1);
  const directPh = formatOptionalNumber(direct?.ph, 2);
  const calcDoSat = formatOptionalNumber(calculated?.do_saturation_ceiling_mg_l, 2);
  const feedAdjustPct = recommendations?.recommended_feed_adjustment_pct;

  const isPredictionSectionDegraded =
    Boolean(errors.forecast) ||
    horizonValidation.status !== "AVAILABLE" ||
    forecastStatus === "CACHED" ||
    forecastStatus === "STALE";

  return (
    <div className="space-y-6">
      {/* Page Title & Location Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 bg-white p-6 rounded-xl border border-[#E3EAE5] shadow-subtle">
        <div>
          <div className="flex items-center space-x-2 text-xs font-semibold text-[#168B91] uppercase tracking-wider mb-1">
            <CloudSun className="h-4 w-4 text-[#168B91]" />
            <span>Dynamic Climate Adaptation &amp; Predictive Intelligence</span>
          </div>
          <h1 className="text-2xl font-bold text-[#172820] tracking-tight">
            Climate Intelligence Console
          </h1>
          <p className="text-sm text-[#68776F] mt-1">
            Atmospheric modeling for {overview?.farm_name || "AquaIntel Marine Estate"} (
            {overview?.location || weatherData?.location_name || "Coastal Aquaculture Delta"}).
          </p>
        </div>

        {/* Live Provider & Freshness Badge */}
        <div className="flex flex-wrap items-center gap-2">
          <DataStatusPill status={weatherStatus} />
          <div className="px-3 py-1.5 bg-[#F6F8F6] border border-[#E3EAE5] rounded-lg text-xs flex items-center space-x-2">
            <span className="font-medium text-[#172820]">
              {weatherData?.provider_name || "Weather Provider Unavailable"}
            </span>
            {isFiniteNumber(weatherData?.data_freshness_seconds) && (
              <>
                <span className="text-[#CBD5E1]">|</span>
                <span className="text-[#68776F] tabular-nums">
                  Fresh: {weatherData.data_freshness_seconds}s
                </span>
              </>
            )}
          </div>

          <button
            type="button"
            onClick={() => void loadData(selectedPondId)}
            disabled={isRefreshing}
            className="p-2 border border-[#E3EAE5] rounded-lg hover:bg-[#EFF4F0] text-[#172820] transition disabled:opacity-50"
            title="Refresh weather and predictions"
            aria-label="Refresh weather and predictions"
          >
            <RefreshCw className={`h-4 w-4 ${isRefreshing ? "animate-spin" : ""}`} />
          </button>
        </div>
      </div>

      {errors.action && (
        <div className="p-3 rounded-xl bg-[#FDF2F2] border border-[#F7C8C8] text-[#C84040] text-xs font-semibold flex items-center justify-between gap-2">
          <span>{errors.action}</span>
          <button
            type="button"
            onClick={() => setErrors((prev) => ({ ...prev, action: null }))}
            className="underline font-bold"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Seasonal Climate Adaptation Selector */}
      <div className="bg-white border border-[#E3EAE5] p-4 rounded-xl space-y-3 shadow-xs">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div className="flex items-center space-x-2">
            <Sun className="h-4 w-4 text-[#168B91]" />
            <span className="text-xs font-bold uppercase tracking-wider text-[#172820]">
              Active Seasonal Regime &amp; Physiological Strategy:
            </span>
          </div>
          <span className="text-[11px] font-semibold text-[#247653] bg-[#E3F3E9] px-2.5 py-0.5 rounded-full border border-[#C6E7D2]">
            Adaptive Feed &amp; Aeration Bias Armed
          </span>
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-2">
          {(["SUMMER", "MONSOON", "POST_MONSOON", "WINTER", "TRANSITION"] as const).map((s) => (
            <button
              key={s}
              type="button"
              onClick={() => setCurrentSeason(s)}
              className={`p-2.5 rounded-xl border text-left transition-all ${
                currentSeason === s
                  ? "bg-[#247653] text-white border-[#247653] shadow-sm"
                  : "bg-[#F6F8F6] text-[#172820] border-[#E3EAE5] hover:bg-[#EFF4F0]"
              }`}
            >
              <span className="text-xs font-bold block truncate">
                {s === "SUMMER"
                  ? "Summer"
                  : s === "MONSOON"
                  ? "Monsoon"
                  : s === "POST_MONSOON"
                  ? "Post-Monsoon"
                  : s === "WINTER"
                  ? "Winter"
                  : "Transition"}
              </span>
              <span
                className={`text-[10px] block mt-0.5 line-clamp-1 ${
                  currentSeason === s ? "text-white/80" : "text-[#68776F]"
                }`}
              >
                {SEASONAL_PROFILES[s]?.risk}
              </span>
            </button>
          ))}
        </div>

        <div className="p-2.5 rounded-lg bg-[#EFF4F0] border border-[#E3EAE5] text-xs flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div>
            <span className="font-bold text-[#172820]">{SEASONAL_PROFILES[currentSeason]?.label}: </span>
            <span className="text-[#68776F]">{SEASONAL_PROFILES[currentSeason]?.risk}</span>
          </div>
          <span className="text-[#247653] font-bold shrink-0">
            Strategy: {SEASONAL_PROFILES[currentSeason]?.action}
          </span>
        </div>
      </div>

      {/* Scenario Injection Demonstration Toolbar */}
      <div className="bg-[#EFF4F0]/60 border border-[#E3EAE5] p-4 rounded-xl flex flex-col md:flex-row md:items-center justify-between gap-3 text-xs">
        <div className="flex items-center space-x-2 text-[#172820] font-semibold">
          <Sparkles className="h-4 w-4 text-[#168B91]" />
          <span>Interactive Climate Scenario Simulator (Test Non-Linear Weather Anomaly Failovers):</span>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {[
            { id: "SUMMER_RAIN", label: "Summer + Sudden Rain", cls: "hover:border-amber-400 hover:text-amber-700" },
            { id: "RAINY_SUNSHINE", label: "Monsoon + Solar Flare", cls: "hover:border-emerald-400 hover:text-emerald-700" },
            { id: "HEAVY_RAIN", label: "Torrential Downpour", cls: "hover:border-rose-400 hover:text-rose-700" },
            { id: "HOT_AFTERNOON", label: "38°C Midday Heatwave", cls: "hover:border-orange-400 hover:text-orange-700" },
            { id: "COLD_SNAP", label: "Chilled Cold Snap", cls: "hover:border-blue-400 hover:text-blue-700" },
          ].map((sc) => (
            <button
              key={sc.id}
              type="button"
              onClick={() => void handleScenarioInject(sc.id)}
              disabled={simulating}
              className={`px-2.5 py-1 bg-white border border-[#E3EAE5] ${sc.cls} rounded-md font-medium text-[#172820] transition disabled:opacity-50`}
            >
              {sc.label}
            </button>
          ))}
          <button
            type="button"
            onClick={() => void handleScenarioInject("RESET")}
            disabled={simulating}
            className="px-2.5 py-1 bg-[#247653] hover:bg-[#174D39] text-white rounded-md font-semibold transition disabled:opacity-50"
          >
            Reset to Live
          </button>
        </div>
      </div>

      {/* Pond Selector Bar */}
      <div className="flex items-center space-x-2 overflow-x-auto pb-1">
        <span className="text-xs font-bold text-[#68776F] uppercase tracking-wider shrink-0 mr-1">
          Active Pond:
        </span>
        {pondIds.map((id) => {
          const isSelected = selectedPondId === id;
          return (
            <button
              key={id}
              type="button"
              onClick={() => setSelectedPondId(id)}
              className={`px-3.5 py-1.5 rounded-lg text-xs font-semibold shrink-0 transition-all ${
                isSelected
                  ? "bg-[#247653] text-white shadow-subtle font-bold"
                  : "bg-white border border-[#E3EAE5] text-[#68776F] hover:bg-[#EFF4F0] hover:text-[#172820]"
              }`}
            >
              Pond {id.toString().padStart(2, "0")}
            </button>
          );
        })}
      </div>

      {/* Current Atmospheric Readings Grid */}
      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <h2 className="text-xs font-bold uppercase tracking-wider text-[#68776F]">
            Current Atmospheric Observations
          </h2>
          <DataStatusPill
            status={weatherStatus}
            detail={
              lastUpdated.weather ? `Updated ${lastUpdated.weather.toLocaleTimeString()}` : undefined
            }
          />
        </div>

        {errors.weather && !weatherData ? (
          <UnavailableNotice
            title="Current weather observation unavailable"
            errorDetail={errors.weather}
            missingMeasurements={[
              "Air Temperature",
              "Humidity",
              "Rainfall",
              "Solar Radiation",
              "Wind Speed",
              "Atmospheric Pressure",
            ]}
            lastSuccessfulUpdate={lastUpdated.weather}
            onRetry={() => void loadData(selectedPondId)}
            isRetrying={isRefreshing}
            tone="error"
          />
        ) : (
          <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
            {[
              { label: "Air Temp", value: airTempStr !== null ? `${airTempStr}°C` : "Unavailable", icon: Thermometer, iconBg: "bg-amber-50 text-amber-700" },
              { label: "Humidity", value: humidityStr !== null ? `${humidityStr}%` : "Unavailable", icon: Droplets, iconBg: "bg-blue-50 text-blue-700" },
              { label: "Rainfall", value: rainfallStr !== null ? `${rainfallStr} mm` : "Unavailable", icon: CloudRain, iconBg: "bg-teal-50 text-teal-700" },
              { label: "Solar Rad", value: solarStr !== null ? `${solarStr} W/m²` : "Unavailable", icon: Sun, iconBg: "bg-orange-50 text-orange-700" },
              { label: "Wind Speed", value: windStr !== null ? `${windStr} km/h` : "Unavailable", icon: Wind, iconBg: "bg-emerald-50 text-emerald-700" },
              { label: "Pressure", value: pressureStr !== null ? `${pressureStr} hPa` : "Unavailable", icon: Gauge, iconBg: "bg-indigo-50 text-indigo-700" },
            ].map((item) => {
              const Icon = item.icon;
              const isUnavailable = item.value === "Unavailable";
              return (
                <div
                  key={item.label}
                  className="bg-white p-3.5 rounded-xl border border-[#E3EAE5] shadow-subtle flex items-center space-x-3"
                >
                  <div className={`p-2 rounded-lg shrink-0 ${item.iconBg}`}>
                    <Icon className="h-5 w-5" />
                  </div>
                  <div className="min-w-0">
                    <p className="text-[11px] font-semibold text-[#68776F] uppercase">
                      {item.label}
                    </p>
                    <p
                      className={`text-lg font-bold tabular-nums truncate ${
                        isUnavailable ? "text-[#C84040] text-xs mt-1" : "text-[#172820]"
                      }`}
                    >
                      {item.value}
                    </p>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Dynamic Climate Condition Alert Banner */}
      {pondAnalysis && condition ? (
        <div
          className={`p-5 rounded-xl border ${
            condition.severity === "CRITICAL"
              ? "bg-[#FDF2F2] border-[#F7C8C8] text-[#8E2B2B]"
              : condition.severity === "HIGH"
              ? "bg-[#FEF7EC] border-[#F6DFB3] text-[#8A5A14]"
              : condition.severity === "WARNING"
              ? "bg-yellow-50 border-yellow-200 text-yellow-900"
              : "bg-[#EAF6EE] border-[#C6E7D2] text-[#174D39]"
          }`}
        >
          <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-3">
            <div className="flex items-start space-x-3">
              <div className="p-2 rounded-lg bg-white/80 shrink-0 mt-0.5">
                {condition.severity === "CRITICAL" || condition.severity === "HIGH" ? (
                  <ShieldAlert className="h-6 w-6 text-[#C84040]" />
                ) : condition.severity === "WARNING" ? (
                  <AlertTriangle className="h-6 w-6 text-[#B7791F]" />
                ) : (
                  <CheckCircle2 className="h-6 w-6 text-[#21845A]" />
                )}
              </div>
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-bold uppercase tracking-wider px-2 py-0.5 rounded bg-white/75">
                    {condition.severity} STRESSOR DETECTED
                  </span>
                  <span className="text-xs opacity-75">
                    Pond {selectedPondId.toString().padStart(2, "0")} Context
                  </span>
                  <DataStatusPill status={directSensorStatus} />
                </div>
                <h3 className="text-lg font-bold mt-1">{condition.title}</h3>
                <ul className="mt-2 space-y-1 text-sm font-medium opacity-90 list-disc list-inside">
                  {(Array.isArray(condition.detected_stressors)
                    ? condition.detected_stressors
                    : []
                  ).map((st: string, idx: number) => (
                    <li key={idx}>{st}</li>
                  ))}
                </ul>
              </div>
            </div>

            <div className="text-xs bg-white/75 rounded-lg p-3 border border-black/5 shrink-0 space-y-1 tabular-nums">
              <div className="font-bold text-[#172820]">
                Sensor Snapshot ({directSensorStatus})
              </div>
              <div>DO: {directDO !== null ? `${directDO} mg/L` : "Unavailable"}</div>
              <div>Temp: {directTemp !== null ? `${directTemp}°C` : "Unavailable"}</div>
              <div>
                Salinity: {directSalinity !== null ? `${directSalinity} ppt` : "Unavailable"} • pH:{" "}
                {directPh ?? "Unavailable"}
              </div>
            </div>
          </div>
        </div>
      ) : (
        <UnavailableNotice
          title={`Pond ${selectedPondId.toString().padStart(2, "0")} climate stressor analysis unavailable`}
          errorDetail={errors.analysis || "Analysis endpoint did not return biological status"}
          missingMeasurements={[
            "Active Climate Stressor Classification",
            "Current Pond Sensor Snapshot",
            "Adaptive Recommendations",
          ]}
          lastSuccessfulUpdate={lastUpdated.analysis}
          onRetry={() => void loadData(selectedPondId)}
          isRetrying={isRefreshing}
          tone="error"
        />
      )}

      {/* Recharts Timeline: Observed Telemetry + Validated Forecast Predictions */}
      <div className="bg-white p-6 rounded-xl border border-[#E3EAE5] shadow-subtle space-y-4">
        <div className="flex flex-col md:flex-row md:items-center justify-between pb-3 border-b border-[#EEF2EF] gap-2">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-base font-bold text-[#172820]">
                Weather &amp; Pond Telemetry: Observed Status &amp; Validated 24h Forecast Anchors
              </h3>
              <DataStatusPill status={timelineResult.hasPredictedSeries ? forecastStatus : "UNAVAILABLE"} />
            </div>
            <p className="text-xs text-[#68776F] mt-0.5">
              Displays verified pond telemetry ({directSensorStatus}) alongside multi-horizon model anchors (+3h, +6h, +12h, +24h) and hourly meteorological forecasts without synthetic curve fabrication.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-3 text-xs font-semibold shrink-0">
            <span className="flex items-center space-x-1.5 text-teal-700">
              <span className="h-2.5 w-2.5 bg-teal-600 rounded-full" />
              <span>Dissolved Oxygen (mg/L)</span>
            </span>
            <span className="flex items-center space-x-1.5 text-amber-700">
              <span className="h-2.5 w-2.5 bg-amber-500 rounded-full" />
              <span>Water Temp (°C)</span>
            </span>
            <span className="flex items-center space-x-1.5 text-blue-600">
              <span className="h-2.5 w-2.5 bg-blue-400 rounded-full" />
              <span>Rainfall (mm)</span>
            </span>
          </div>
        </div>

        {!timelineResult.hasPredictedSeries && (
          <UnavailableNotice
            title="Forecast trajectory curves are currently unavailable"
            errorDetail={
              errors.forecast ||
              (horizonValidation.status === "UNAVAILABLE"
                ? "Backend returned no valid multi-horizon DO or temperature predictions"
                : undefined)
            }
            missingMeasurements={timelineResult.missingTimelineHorizonFields}
            lastSuccessfulUpdate={lastUpdated.forecast}
            onRetry={() => void loadData(selectedPondId)}
            isRetrying={isRefreshing}
          />
        )}

        {timelineResult.points.length === 0 ? (
          <div className="h-64 flex items-center justify-center rounded-xl border border-dashed border-[#E3EAE5] bg-[#F6F8F6] text-xs text-[#68776F]">
            No validated atmospheric or pond timeline observations available to plot.
          </div>
        ) : (
          <div className="h-72 w-full min-w-0">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart
                data={timelineResult.points}
                margin={{ top: 10, right: 16, bottom: 10, left: 0 }}
              >
                <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#EEF2EF" />
                <XAxis dataKey="time" stroke="#94a3b8" fontSize={11} tickLine={false} />
                <YAxis yAxisId="left" domain={[0, 14]} stroke="#0d9488" fontSize={11} tickLine={false} />
                <YAxis
                  yAxisId="right"
                  orientation="right"
                  domain={[20, 42]}
                  stroke="#d97706"
                  fontSize={11}
                  tickLine={false}
                />

                <Tooltip
                  content={({ active, payload, label }) => {
                    if (active && payload && payload.length) {
                      const d = payload[0].payload;
                      return (
                        <div className="bg-white p-3 rounded-lg shadow-lg border border-[#E3EAE5] text-xs space-y-1">
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-bold text-[#172820]">{label}</span>
                            <DataStatusPill status={d.bioSource} />
                          </div>
                          <p className="text-teal-700 font-semibold">
                            Dissolved Oxygen:{" "}
                            {d.dissolvedOxygen !== null ? `${d.dissolvedOxygen} mg/L` : "Unavailable"}
                          </p>
                          {d.doLower !== null && d.doUpper !== null && (
                            <p className="text-[#68776F] text-[10px]">
                              DO 90% Bound: [{d.doLower} – {d.doUpper} mg/L]
                            </p>
                          )}
                          <p className="text-amber-700 font-semibold">
                            Water Temp: {d.waterTemp !== null ? `${d.waterTemp}°C` : "Unavailable"}
                          </p>
                          <p className="text-[#68776F]">
                            Air Temp ({d.weatherSource}):{" "}
                            {d.airTemp !== null ? `${d.airTemp}°C` : "Unavailable"}
                          </p>
                          {isFiniteNumber(d.rainMm) && d.rainMm > 0 && (
                            <p className="text-blue-600 font-bold">Rain: {d.rainMm} mm</p>
                          )}
                        </div>
                      );
                    }
                    return null;
                  }}
                />

                <Area
                  yAxisId="left"
                  type="monotone"
                  dataKey="doRange"
                  stroke="none"
                  fill="#ccfbf1"
                  fillOpacity={0.45}
                  connectNulls
                  name="DO 90% Confidence Band"
                />

                <Bar
                  yAxisId="left"
                  dataKey="rainMm"
                  fill="#93c5fd"
                  maxBarSize={18}
                  opacity={0.65}
                  name="Rainfall (mm)"
                />

                <Line
                  yAxisId="left"
                  type="monotone"
                  dataKey="dissolvedOxygen"
                  stroke="#0d9488"
                  strokeWidth={2.5}
                  dot={{ r: 3 }}
                  connectNulls
                  name="Dissolved Oxygen"
                />

                <Line
                  yAxisId="right"
                  type="monotone"
                  dataKey="waterTemp"
                  stroke="#d97706"
                  strokeWidth={2}
                  dot={{ r: 3 }}
                  connectNulls
                  name="Water Temperature"
                />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>

      {/* Multi-Horizon Forecast Horizon Selector & Forecast Metrics Grid */}
      <div className="bg-white p-6 rounded-xl border border-[#E3EAE5] shadow-subtle space-y-4">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-base font-bold text-[#172820]">
                Multi-Horizon Biological &amp; Water Quality Forecast Matrix
              </h3>
              <DataStatusPill
                status={forecastStatus}
                detail={
                  selectedHorizon === "168h"
                    ? "7d Horizon"
                    : `${selectedHorizon.toUpperCase()} Horizon`
                }
              />
            </div>
            <p className="text-xs text-[#68776F] mt-0.5">
              Modeled future predictions with 90% confidence intervals. Unavailable measurements are marked explicitly without substituting sensor readings.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-1 bg-[#EFF4F0] p-1 rounded-lg border border-[#E3EAE5]">
            {HORIZON_OPTIONS.map((hz) => (
              <button
                key={hz}
                type="button"
                onClick={() => setSelectedHorizon(hz)}
                className={`px-3 py-1 text-xs font-bold rounded-md transition ${
                  selectedHorizon === hz
                    ? "bg-white text-[#172820] shadow-sm"
                    : "text-[#68776F] hover:text-[#172820]"
                }`}
              >
                {hz === "168h" ? "7 Days" : hz.toUpperCase()}
              </button>
            ))}
          </div>
        </div>

        {/* 7-Day Horizon High Uncertainty Callout */}
        {selectedHorizon === "168h" && (
          <div className="p-3.5 rounded-xl bg-[#FEF7EC] border border-[#F6DFB3] text-[#8A5A14] text-xs flex flex-col sm:flex-row sm:items-center justify-between gap-2">
            <div className="flex items-center space-x-2">
              <AlertTriangle className="h-4 w-4 shrink-0 text-[#B7791F]" />
              <p>
                <strong>Extended 7-Day Predictive Horizon:</strong> Multi-day meteorological dispersion introduces broader confidence intervals. Prioritize 3h–24h horizons for immediate operational decisions.
              </p>
            </div>
            <span className="text-[10px] font-bold px-2 py-0.5 rounded bg-[#F6DFB3] text-[#8A5A14] shrink-0 self-start sm:self-auto">
              HIGH UNCERTAINTY
            </span>
          </div>
        )}

        {/* Unavailable / Degraded / Partial Forecast State Notice */}
        {isPredictionSectionDegraded && (
          <UnavailableNotice
            title={
              horizonValidation.status === "UNAVAILABLE" || errors.forecast
                ? forecastStatus === "CACHED"
                  ? "Forecast refresh failed — showing last cached prediction snapshot"
                  : "Climate prediction currently unavailable"
                : "Some horizon predictions are unavailable"
            }
            errorDetail={errors.forecast}
            missingMeasurements={horizonValidation.missingMeasurements}
            lastSuccessfulUpdate={lastUpdated.forecast}
            onRetry={() => void loadData(selectedPondId)}
            isRetrying={isRefreshing}
            tone={errors.forecast && !pondForecast ? "error" : "warning"}
          />
        )}

        {/* Prediction Cards Grid strictly driven by validated backend predictions */}
        <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-3">
          {/* 1. Water Temperature */}
          <PredictionMetricCard
            title="1. Water Temp"
            metric={pred.water_temperature}
            unit="°C"
            decimals={2}
            status={pred.water_temperature ? forecastStatus : "UNAVAILABLE"}
            subtitle={
              pred.water_temperature &&
              isFiniteNumber(pred.water_temperature.lower_90) &&
              isFiniteNumber(pred.water_temperature.upper_90)
                ? `90% CI: [${pred.water_temperature.lower_90} – ${pred.water_temperature.upper_90}]`
                : "90% CI unavailable"
            }
          />

          {/* 2. Dissolved Oxygen */}
          <PredictionMetricCard
            title="2. Dissolved Oxygen"
            metric={pred.dissolved_oxygen}
            unit="mg/L"
            decimals={2}
            valueClassName="text-teal-700"
            status={pred.dissolved_oxygen ? forecastStatus : "UNAVAILABLE"}
            subtitle={
              pred.dissolved_oxygen && isFiniteNumber(pred.dissolved_oxygen.saturation_ceiling)
                ? `Sat Ceiling: ${pred.dissolved_oxygen.saturation_ceiling} mg/L`
                : "Saturation ceiling unavailable"
            }
          />

          {/* 3. Salinity */}
          <PredictionMetricCard
            title="3. Salinity"
            metric={pred.salinity}
            unit="ppt"
            decimals={2}
            status={pred.salinity ? forecastStatus : "UNAVAILABLE"}
            subtitle={
              pred.salinity &&
              isFiniteNumber(pred.salinity.lower_90) &&
              isFiniteNumber(pred.salinity.upper_90)
                ? `90% CI: [${pred.salinity.lower_90} – ${pred.salinity.upper_90}]`
                : "90% CI unavailable"
            }
          />

          {/* 4. pH Acidity */}
          <PredictionMetricCard
            title="4. pH Acidity"
            metric={pred.ph}
            unit=""
            decimals={2}
            status={pred.ph ? forecastStatus : "UNAVAILABLE"}
            subtitle="Safe envelope: [7.5 – 8.5]"
          />

          {/* 5. TAN */}
          <PredictionMetricCard
            title="5. Total Ammonia (TAN)"
            metric={pred.tan}
            unit="mg/L"
            decimals={3}
            status={pred.tan ? forecastStatus : "UNAVAILABLE"}
            subtitle="Precursor to toxic NH₃"
          />

          {/* 6. Unionized NH3 */}
          <PredictionMetricCard
            title="6. Unionized NH₃"
            metric={pred.unionized_nh3}
            unit="mg/L"
            decimals={4}
            status={pred.unionized_nh3 ? forecastStatus : "UNAVAILABLE"}
            subtitle="Toxic Limit: < 0.05 mg/L"
          />

          {/* 7. Pond Depth / Level */}
          <PredictionMetricCard
            title="7. Pond Depth / Level"
            metric={pred.water_level}
            unit="m"
            decimals={3}
            status={pred.water_level ? forecastStatus : "UNAVAILABLE"}
            subtitle={
              pred.water_level &&
              isFiniteNumber(pred.water_level.lower_90) &&
              isFiniteNumber(pred.water_level.upper_90)
                ? `90% CI: [${pred.water_level.lower_90} – ${pred.water_level.upper_90} m]`
                : "90% CI unavailable"
            }
          />

          {/* 8. Projected Biomass */}
          <PredictionMetricCard
            title="8. Projected Biomass"
            metric={pred.biomass_kg}
            unit="kg"
            decimals={1}
            status={pred.biomass_kg ? forecastStatus : "UNAVAILABLE"}
            subtitle="Modeled standing crop"
          />

          {/* 9. Feed Batch Demand */}
          <PredictionMetricCard
            title="9. Feed Batch Demand"
            metric={pred.feed_demand_batch_kg}
            unit="kg/batch"
            decimals={2}
            valueClassName="text-emerald-800"
            status={pred.feed_demand_batch_kg ? forecastStatus : "UNAVAILABLE"}
            subtitle={
              pred.feed_demand_batch_kg
                ? pred.feed_demand_batch_kg.feed_curtailment_active
                  ? "Curtailment Active"
                  : "Full Ration Safe"
                : "Feeding forecast unavailable"
            }
            subtitleClassName={
              pred.feed_demand_batch_kg
                ? pred.feed_demand_batch_kg.feed_curtailment_active
                  ? "text-[#C84040] font-semibold"
                  : "text-[#21845A] font-semibold"
                : undefined
            }
          />
        </div>
      </div>

      {/* Adaptive Decision-Support: Aeration & Feeding Interlocks */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Adaptive Aeration Card */}
        <div className="bg-white p-6 rounded-xl border border-[#E3EAE5] shadow-subtle flex flex-col justify-between">
          <div>
            <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-[#EEF2EF]">
              <div className="flex items-center space-x-2 text-[#172820] font-bold">
                <Wind className="h-5 w-5 text-[#168B91]" />
                <span>Predictive Aeration Dispatch</span>
              </div>
              <span className="px-2.5 py-1 text-xs font-bold rounded-full bg-teal-50 text-teal-800">
                {recommendations?.aeration_action || "UNAVAILABLE"}
              </span>
            </div>

            <div className="mt-4 space-y-2 text-sm text-[#68776F]">
              <p className="font-semibold text-[#172820]">Biological &amp; Physical Rationale:</p>
              <ul className="list-disc list-inside space-y-1 text-xs text-[#68776F]">
                <li>
                  Measured DO ({directSensorStatus}):{" "}
                  {directDO !== null ? `${directDO} mg/L` : "Unavailable"} (Target: &gt; 5.0 mg/L)
                </li>
                <li>
                  Calculated saturation ceiling:{" "}
                  {calcDoSat !== null ? `${calcDoSat} mg/L` : "Unavailable"} at{" "}
                  {directTemp !== null ? `${directTemp}°C` : "unavailable temp"}
                </li>
                <li>
                  Hysteresis timer: Minimum 10-minute anti-cycle motor protection enforced at edge controller
                </li>
              </ul>
            </div>
          </div>

          <div className="mt-6 pt-4 border-t border-[#EEF2EF] flex items-center justify-between">
            <span className="text-xs text-[#68776F]">Edge controller fail-safe: Active</span>
            <button
              type="button"
              onClick={() => void handleApproveAction("AERATION_SCHEDULE_OVERRIDE")}
              className="px-4 py-2 bg-[#247653] hover:bg-[#174D39] text-white text-xs font-bold rounded-lg transition flex items-center space-x-1.5"
            >
              <span>Authorize Aerator Dispatch</span>
              <ArrowRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        {/* Adaptive Feeding Card */}
        <div className="bg-white p-6 rounded-xl border border-[#E3EAE5] shadow-subtle flex flex-col justify-between">
          <div>
            <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-[#EEF2EF]">
              <div className="flex items-center space-x-2 text-[#172820] font-bold">
                <Activity className="h-5 w-5 text-[#21845A]" />
                <span>Bio-Energetic Feeding Recommendation</span>
              </div>
              <span
                className={`px-2.5 py-1 text-xs font-bold rounded-full ${
                  isFiniteNumber(feedAdjustPct) && feedAdjustPct < 0
                    ? "bg-[#FDF2F2] text-[#C84040]"
                    : isFiniteNumber(feedAdjustPct)
                    ? "bg-[#EAF6EE] text-[#21845A]"
                    : "bg-[#EFF4F0] text-[#68776F]"
                }`}
              >
                {isFiniteNumber(feedAdjustPct)
                  ? feedAdjustPct < 0
                    ? `${feedAdjustPct}% Curtailment`
                    : "Full Ration Safe"
                  : "Adjustment Unavailable"}
              </span>
            </div>

            <div className="mt-4 space-y-2 text-sm text-[#68776F]">
              <p className="font-semibold text-[#172820]">Dynamic Decision Rules Applied:</p>
              <ul className="list-disc list-inside space-y-1 text-xs text-[#68776F]">
                <li>Action directive: {recommendations?.feeding_action || "UNAVAILABLE"}</li>
                <li>Specific Dynamic Action (SDA) metabolic demand protected</li>
                <li>Hypoxic cutoff interlock: Active below 3.2 mg/L DO</li>
              </ul>
            </div>

            {approvalStatus && (
              <div className="mt-3 p-2 bg-[#EAF6EE] border border-[#C6E7D2] text-[#21845A] text-xs rounded-lg font-semibold flex items-center space-x-2">
                <CheckCircle2 className="h-4 w-4" />
                <span>{approvalStatus}</span>
              </div>
            )}
          </div>

          <div className="mt-6 pt-4 border-t border-[#EEF2EF] flex items-center justify-between">
            <span className="text-xs text-[#68776F]">Operator sign-off required: Yes</span>
            <button
              type="button"
              onClick={() => void handleApproveAction("FEEDING_RATE_ADJUSTMENT")}
              className="px-4 py-2 bg-[#168B91] hover:bg-[#0E6368] text-white text-xs font-bold rounded-lg transition flex items-center space-x-1.5"
            >
              <span>Approve Feed Adjustment</span>
              <ArrowRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </div>

      {/* Model Benchmark & Chronological Validation Table */}
      <div className="bg-white p-6 rounded-xl border border-[#E3EAE5] shadow-subtle space-y-3">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div>
            <h4 className="text-sm font-bold text-[#172820]">
              Model Evaluation &amp; Chronological Walk-Forward Benchmarks
            </h4>
            <p className="text-xs text-[#68776F]">
              {benchmarks?.validation_method ||
                "Empirical comparison of physics-informed forecasts vs Persistence and Seasonal-Naive baselines."}
            </p>
          </div>
          <span className="text-xs px-2.5 py-1 bg-[#EFF4F0] rounded text-[#68776F] font-medium self-start sm:self-auto">
            {benchmarks ? "Zero Look-Ahead Leakage" : "Unavailable"}
          </span>
        </div>

        {benchmarkRows.length === 0 ? (
          <UnavailableNotice
            title="Model benchmark metrics unavailable"
            errorDetail={errors.benchmarks}
            missingMeasurements={["MAE / RMSE Chronological Validation Benchmarks"]}
            onRetry={() => void loadData(selectedPondId)}
            isRetrying={isRefreshing}
          />
        ) : (
          <div className="overflow-x-auto text-xs">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-[#E3EAE5] bg-[#F6F8F6] text-[#68776F] font-semibold uppercase text-[10px]">
                  <th className="p-2.5">Parameter</th>
                  <th className="p-2.5">Forecast Horizon</th>
                  <th className="p-2.5">Model MAE</th>
                  <th className="p-2.5">Baseline MAE</th>
                  <th className="p-2.5">Model RMSE</th>
                  <th className="p-2.5">Baseline RMSE</th>
                  <th className="p-2.5">Performance Gain</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#EEF2EF] text-[#172820]">
                {benchmarkRows.map((row, idx) => (
                  <tr key={`${row.param}-${row.horizonLabel}-${idx}`}>
                    <td className="p-2.5 font-bold">{row.param}</td>
                    <td className="p-2.5">{row.horizonLabel}</td>
                    <td className={`p-2.5 font-semibold tabular-nums ${row.colorCls}`}>
                      {row.modelMae}
                    </td>
                    <td className="p-2.5 text-[#68776F] tabular-nums">{row.baselineMae}</td>
                    <td className="p-2.5 tabular-nums">{row.modelRmse}</td>
                    <td className="p-2.5 text-[#68776F] tabular-nums">{row.baselineRmse}</td>
                    <td className={`p-2.5 font-bold tabular-nums ${row.colorCls}`}>
                      {row.gainPct !== null ? `+${row.gainPct}% improvement` : "Unavailable"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};

interface PredictionMetricCardProps {
  title: string;
  metric: {
    value: number;
    unit?: string;
  } | null;
  unit: string;
  decimals: number;
  status: ClimateDataStatus;
  subtitle: string;
  valueClassName?: string;
  subtitleClassName?: string;
}

const PredictionMetricCard: React.FC<PredictionMetricCardProps> = ({
  title,
  metric,
  unit,
  decimals,
  status,
  subtitle,
  valueClassName = "text-[#172820]",
  subtitleClassName = "text-[#68776F]",
}) => {
  const formatted = metric ? formatOptionalNumber(metric.value, decimals) : null;

  return (
    <div className="p-3.5 bg-[#F6F8F6] border border-[#E3EAE5] rounded-xl flex flex-col justify-between gap-2">
      <div className="flex items-start justify-between gap-1.5">
        <span className="text-[11px] font-semibold text-[#68776F] uppercase leading-tight">
          {title}
        </span>
        <DataStatusPill status={status} />
      </div>

      <div>
        {formatted !== null ? (
          <p className={`text-lg font-bold tabular-nums ${valueClassName}`}>
            {formatted}{" "}
            {unit && <span className="text-xs font-normal text-[#68776F]">{unit}</span>}
          </p>
        ) : (
          <p className="text-sm font-bold text-[#C84040]">Unavailable</p>
        )}
        <p className={`text-[10px] mt-0.5 ${subtitleClassName}`}>{subtitle}</p>
      </div>
    </div>
  );
};
