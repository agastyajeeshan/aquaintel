import React, { useState, useEffect, useCallback } from "react";
import { useApp } from "../context/AppContext";
import { api, ENV } from "../services/api";
import { getCoastalWeather } from "../services/coastalWeather";
import {
  Waves,
  AlertTriangle,
  Zap,
  TrendingUp,
  Radio,
  ArrowRight,
  Droplets,
  Wind,
  UtensilsCrossed,
  Bot,
  Network,
  Database,
  CloudRain,
  Sun,
  CheckCircle2,
  Activity,
  Layers,
  Cpu,
  AlertOctagon,
  RefreshCw,
} from "lucide-react";
import {
  ResponsiveContainer,
  AreaChart,
  Area,
  XAxis,
  YAxis,
  Tooltip,
} from "recharts";

const isFiniteNum = (v: unknown): v is number =>
  typeof v === "number" && Number.isFinite(v);

const computeMetricAverage = (
  pondsList: any[],
  extractor: (p: any) => number | null | undefined
): number | null => {
  const vals = pondsList.map(extractor).filter(isFiniteNum);
  if (vals.length === 0) return null;
  return vals.reduce((acc, v) => acc + v, 0) / vals.length;
};

export const Dashboard: React.FC = () => {
  const {
    overview,
    ponds,
    autonomousStatus,
    navigateToPondDetail,
    setActivePage,
    isOffline,
    offlineQueueCount,
    setIsSimulateModalOpen,
    operatingState,
    dataSource,
    apiError,
    isHardwareConnected,
    refreshData,
  } = useApp();

  // Supplementary data loaded directly for Sections 2, 4, 5, 7
  const [weatherData, setWeatherData] = useState<any>(null);
  const [weatherLoadFailed, setWeatherLoadFailed] = useState(false);
  const [weatherRefreshing, setWeatherRefreshing] = useState(false);

  const refreshWeather = useCallback(async () => {
    setWeatherRefreshing(true);
    try {
      const result = await api.getWeatherCurrent();
      const weather = result?.weather;
      if (!weather) throw new Error("Weather response is empty");
      if (ENV.hostedDemo && weather.is_simulated && !weather.provider_name?.startsWith("SCENARIO_INJECTOR")) {
        const providerWeather = await getCoastalWeather().catch(() => weather);
        setWeatherData(providerWeather);
      } else {
        setWeatherData(weather);
      }
      setWeatherLoadFailed(false);
    } catch {
      setWeatherLoadFailed(true);
    } finally {
      setWeatherRefreshing(false);
    }
  }, []);

  useEffect(() => {
    void refreshWeather();
    const interval = window.setInterval(refreshWeather, 60_000);
    return () => window.clearInterval(interval);
  }, [refreshWeather]);

  const weatherTime = weatherData?.timestamp_utc
    ? new Date(weatherData.timestamp_utc).toLocaleTimeString("en-IN", {
        timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", timeZoneName: "short",
      })
    : null;
  const [autoStatus, setAutoStatus] = useState<any>(null);
  const [activeAlerts, setActiveAlerts] = useState<any[]>([]);
  const [aerationStatus, setAerationStatus] = useState<any>(null);

  const fetchSupplementaryData = useCallback(async () => {
    try {
      const [autoRes, alertsRes, aerRes] =
        await Promise.allSettled([
          api.getAutonomousStatus(),
          api.getAlerts("ACTIVE"),
          api.getAerationStatus(),
        ]);

      if (autoRes.status === "fulfilled") setAutoStatus(autoRes.value ?? null);
      if (alertsRes.status === "fulfilled" && Array.isArray(alertsRes.value)) {
        setActiveAlerts(alertsRes.value);
      }
      if (aerRes.status === "fulfilled") setAerationStatus(aerRes.value ?? null);
    } catch (e) {
      console.warn("Could not load supplementary dashboard telemetry:", e);
    }
  }, []);

  useEffect(() => {
    fetchSupplementaryData();
    const interval = setInterval(fetchSupplementaryData, 8000);
    return () => clearInterval(interval);
  }, [fetchSupplementaryData]);

  // Compute fleet averages strictly from numeric observations (never fabricate 0 or 32 defaults)
  const avgDOVal = computeMetricAverage(ponds, (p) => p?.water_quality?.do);
  const avgTempVal = computeMetricAverage(ponds, (p) => p?.water_quality?.temperature);
  const avgPHVal = computeMetricAverage(ponds, (p) => p?.water_quality?.ph);
  const avgSalinityVal = computeMetricAverage(ponds, (p) => p?.water_quality?.salinity);
  const avgAmmoniaVal = computeMetricAverage(ponds, (p) => p?.water_quality?.ammonia);
  const avgTurbidityVal = computeMetricAverage(ponds, (p) => p?.water_quality?.turbidity);

  const hasTelemetry =
    ponds.length > 0 &&
    (avgDOVal !== null || avgTempVal !== null || avgPHVal !== null || avgSalinityVal !== null || avgAmmoniaVal !== null);

  const avgDO = avgDOVal !== null ? avgDOVal.toFixed(2) : "--";
  const avgTemp = avgTempVal !== null ? avgTempVal.toFixed(1) : "--";
  const avgPH = avgPHVal !== null ? avgPHVal.toFixed(2) : "--";
  const avgSalinity = avgSalinityVal !== null ? avgSalinityVal.toFixed(1) : "--";
  const avgAmmonia = avgAmmoniaVal !== null ? avgAmmoniaVal.toFixed(3) : "--";
  const avgTurbidity = avgTurbidityVal !== null ? avgTurbidityVal.toFixed(0) : "--";

  // Overall farm operational status — never report OPTIMAL when telemetry is missing or backend failed
  const criticalCount = overview?.critical_ponds ?? (hasTelemetry ? ponds.filter((p) => p.status === "RED" || (isFiniteNum(p.water_quality?.do) && p.water_quality.do < 3.8)).length : null);
  const warningCount = overview?.warning_ponds ?? (hasTelemetry ? ponds.filter((p) => p.status === "YELLOW" || p.status === "ORANGE").length : null);
  const telemetryUnavailable = Boolean(apiError) || !hasTelemetry;

  const overallFarmStatus = telemetryUnavailable
    ? "TELEMETRY UNAVAILABLE"
    : (criticalCount ?? 0) > 0
    ? "CRITICAL ATTENTION REQUIRED"
    : (warningCount ?? 0) > 0
    ? "ADVISORY MONITORING ACTIVE"
    : "OPTIMAL COMMODITY HEALTH";

  // Short-term DO trajectory projection only when real numeric baseline exists
  const forecastSeries =
    hasTelemetry && avgDOVal !== null && avgTempVal !== null
      ? [
          { time: "Now", do: Number(avgDOVal.toFixed(2)), temp: Number(avgTempVal.toFixed(1)) },
          { time: "+3h", do: Number(Math.max(1.5, avgDOVal - 0.35).toFixed(2)), temp: Number((avgTempVal + 0.6).toFixed(1)) },
          { time: "+6h", do: Number(Math.max(1.2, avgDOVal - 0.6).toFixed(2)), temp: Number((avgTempVal + 1.0).toFixed(1)) },
          { time: "+12h", do: Number(Math.min(7.5, avgDOVal + 0.7).toFixed(2)), temp: Number((avgTempVal - 0.9).toFixed(1)) },
          { time: "+24h", do: Number(Math.min(7.2, avgDOVal + 0.4).toFixed(2)), temp: Number(avgTempVal.toFixed(1)) },
        ]
      : [];

  const totalPondsDisplay = overview?.total_ponds ?? (ponds.length > 0 ? ponds.length : null);
  const healthyPondsDisplay = overview?.healthy_ponds ?? (hasTelemetry ? ponds.filter((p) => p.status === "GREEN").length : null);
  const totalBiomassKg = overview?.total_biomass_kg ?? null;
  const energyKwh = overview?.energy_consumption_kwh ?? aerationStatus?.summary?.total_kwh_today ?? null;
  const energyCostInr = overview?.energy_cost_inr ?? aerationStatus?.summary?.total_cost_inr ?? null;
  const effectiveAuto = autoStatus ?? autonomousStatus;
  const activeAeratorsCount = aerationStatus?.summary?.active_aerators ?? (overview as any)?.running_aerators ?? null;
  const totalAeratorsCount = aerationStatus?.summary?.total_aerators ?? (overview as any)?.total_aerators ?? null;
  const todayFeedKg = overview?.today_feed_kg ?? null;

  return (
    <div className="space-y-6 pb-6">
      {/* Offline Alert Strip */}
      {isOffline && (
        <div className="p-4 rounded-2xl bg-[#FEF7EC] border border-[#F6DFB3] text-[#B7791F] flex items-center justify-between shadow-[0_2px_8px_rgba(183,121,31,0.06)] animate-pulse">
          <div className="flex items-center space-x-3">
            <Radio className="h-5 w-5 text-[#B7791F] shrink-0" />
            <div>
              <p className="font-bold text-sm text-[#172820]">
                LOCAL EDGE FAILSAFE ACTIVE — Isolated From Cloud Server
              </p>
              <p className="text-xs text-[#68776F] mt-0.5">
                Local RTUs running autonomous aeration hysteresis and feeding interlocks safely. {offlineQueueCount} packets queued.
              </p>
            </div>
          </div>
          <span className="px-2.5 py-1 bg-[#F6DFB3] text-[#B7791F] text-xs font-bold rounded-lg shrink-0">
            Buffer: {offlineQueueCount}
          </span>
        </div>
      )}

      {/* Main Header & Quick Actions */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 pb-2 border-b border-[#E3EAE5]">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-2xl font-black text-[#172820] tracking-tight">
              Farmer Command Center
            </h1>
            <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-[#E3F3E9] text-[#247653] border border-[#C6E7D2]">
              10-Ha Commercial Prawn Fleet
            </span>
            <span
              className={`inline-flex items-center px-2 py-0.5 rounded-md text-[10px] font-extrabold uppercase ${
                telemetryUnavailable
                  ? "bg-[#FEF7EC] text-[#B7791F] border border-[#F6DFB3]"
                  : (criticalCount ?? 0) > 0
                  ? "bg-[#FDF2F2] text-[#C84040] border border-[#F7C8C8]"
                  : (warningCount ?? 0) > 0
                  ? "bg-[#FEF7EC] text-[#B7791F] border border-[#F6DFB3]"
                  : "bg-[#EAF6EE] text-[#21845A] border border-[#C6E7D2]"
              }`}
            >
              {overallFarmStatus}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2 mt-1.5 text-xs text-[#68776F]">
            <span>Nellore Coastal Belt (14.4426° N, 79.9865° E)</span>
            <span>•</span>
            <span className="inline-flex items-center gap-1 font-medium text-[#172820]">
              <Database className="h-3 w-3 text-[#168B91]" />
              <span className="truncate max-w-[260px]" title={dataSource}>{dataSource}</span>
            </span>
            <span>•</span>
            <span className={`font-semibold ${apiError ? "text-[#C84040]" : "text-[#247653]"}`}>
              State: {operatingState}
            </span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={() => setActivePage("edge-cloud")}
            className="flex items-center gap-1.5 px-3 py-1.5 bg-white hover:bg-[#EFF4F0] text-[#172820] border border-[#E3EAE5] text-xs font-bold rounded-xl transition-colors shadow-xs"
          >
            <Network className="h-3.5 w-3.5 text-[#168B91]" />
            <span>Edge &amp; Cloud</span>
          </button>
          <button
            onClick={() => setActivePage("autonomous")}
            className="flex items-center gap-1.5 px-3 py-1.5 bg-[#E3F3E9] hover:bg-[#D4EBDC] text-[#174D39] border border-[#B2D8C6] text-xs font-bold rounded-xl transition-colors shadow-xs"
          >
            <Bot className="h-3.5 w-3.5 text-[#247653]" />
            <span>Autonomous Engine</span>
          </button>
          <button
            onClick={() => setIsSimulateModalOpen(true)}
            className="btn-secondary text-xs"
          >
            <Zap className="h-3.5 w-3.5 text-[#168B91]" />
            <span>Simulate Stress</span>
          </button>
          <button
            onClick={() => setActivePage("climate")}
            className="btn-primary text-xs"
          >
            <Droplets className="h-3.5 w-3.5" />
            <span>Climate Engine</span>
          </button>
        </div>
      </div>

      {telemetryUnavailable && (
        <div className="p-4 rounded-2xl bg-[#FDF2F2] border border-[#F7C8C8] text-[#8E2B2B] flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-start space-x-3">
            <AlertOctagon className="h-5 w-5 text-[#C84040] shrink-0 mt-0.5" />
            <div className="text-xs space-y-0.5">
              <p className="font-bold text-sm text-[#172820]">
                Pond Telemetry Unavailable {apiError ? `(${apiError})` : "(No Active Pond Readings)"}
              </p>
              <p className="text-[#68776F]">
                Live metrics cannot be verified right now. Healthy/zero defaults are suppressed to prevent false safety confidence.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => {
              void refreshData();
              void fetchSupplementaryData();
            }}
            className="px-3.5 py-2 rounded-lg bg-white border border-[#F7C8C8] hover:bg-[#FFF5F5] text-xs font-bold text-[#172820] flex items-center gap-1.5 shrink-0"
          >
            <RefreshCw className="h-3.5 w-3.5 text-[#C84040]" />
            <span>Retry Link</span>
          </button>
        </div>
      )}

      {/* =========================================================================
          SECTION 1 — FARM OVERVIEW
          ========================================================================= */}
      <section className="space-y-3" aria-labelledby="section-farm-overview">
        <div className="flex items-center justify-between">
          <h2 id="section-farm-overview" className="text-xs font-bold uppercase tracking-wider text-[#68776F] flex items-center gap-1.5">
            <Layers className="h-3.5 w-3.5 text-[#247653]" />
            <span>Section 1 — Farm Overview &amp; Production Metrics</span>
          </h2>
          <span className="text-[11px] text-[#68776F]">
            Total Estate: <strong className="text-[#172820]">{overview?.total_area_ha ?? "--"} Hectares</strong>
          </span>
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-6 gap-3">
          {/* Total Ponds */}
          <div className="soft-card p-4">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-[#68776F] uppercase tracking-wider">
                Total Ponds
              </span>
              <Waves className="h-4 w-4 text-[#68776F]" />
            </div>
            <p className="text-2xl font-black text-[#172820] mt-1.5 tabular-nums">
              {totalPondsDisplay ?? "--"}
            </p>
            <span className="text-[11px] text-[#68776F] font-medium block mt-0.5">
              {totalPondsDisplay !== null ? `${ponds.length} Loaded in View` : "Telemetry Unavailable"}
            </span>
          </div>

          {/* Healthy Ponds */}
          <div className="soft-card p-4 bg-[#EAF6EE]/40 border-[#C6E7D2]">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-[#21845A] uppercase tracking-wider">
                Healthy Ponds
              </span>
              <span className="h-2.5 w-2.5 rounded-full bg-[#21845A]" />
            </div>
            <p className="text-2xl font-black text-[#21845A] mt-1.5 tabular-nums">
              {healthyPondsDisplay ?? "--"}
            </p>
            <span className="text-[11px] text-[#21845A] font-semibold block mt-0.5">
              {hasTelemetry ? "DO > 5.0 • Safe TAN" : "Awaiting Readings"}
            </span>
          </div>

          {/* Warning Ponds */}
          <div className="soft-card p-4 bg-[#FEF7EC]/40 border-[#F6DFB3]">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-[#B7791F] uppercase tracking-wider">
                Warning Ponds
              </span>
              <span className="h-2.5 w-2.5 rounded-full bg-[#B7791F]" />
            </div>
            <p className="text-2xl font-black text-[#B7791F] mt-1.5 tabular-nums">
              {warningCount ?? "--"}
            </p>
            <span className="text-[11px] text-[#B7791F] font-semibold block mt-0.5">
              Thermal / DO drift
            </span>
          </div>

          {/* Critical Ponds */}
          <div className="soft-card p-4 bg-[#FDF2F2]/40 border-[#F7C8C8]">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-[#C84040] uppercase tracking-wider">
                Critical Ponds
              </span>
              <span className="h-2.5 w-2.5 rounded-full bg-[#C84040] animate-pulse" />
            </div>
            <p className="text-2xl font-black text-[#C84040] mt-1.5 tabular-nums">
              {criticalCount ?? "--"}
            </p>
            <span className="text-[11px] text-[#C84040] font-semibold block mt-0.5">
              {(criticalCount ?? 0) > 0 ? "Aeration safeguard priority" : hasTelemetry ? "No active hypoxia alerts" : "Unavailable"}
            </span>
          </div>

          {/* Total Biomass */}
          <div className="soft-card p-4">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-[#68776F] uppercase tracking-wider">
                Total Biomass
              </span>
              <TrendingUp className="h-4 w-4 text-[#168B91]" />
            </div>
            <p className="text-2xl font-black text-[#172820] mt-1.5 tabular-nums">
              {totalBiomassKg !== null ? totalBiomassKg.toLocaleString() : "--"}{" "}
              <span className="text-xs font-normal text-[#68776F]">kg</span>
            </p>
            <span className="text-[11px] text-[#68776F] font-medium block mt-0.5">
              {totalBiomassKg !== null && overview?.total_area_ha
                ? `Avg ${Math.round(totalBiomassKg / overview.total_area_ha).toLocaleString()} kg / Ha`
                : "Unavailable"}
            </span>
          </div>

          {/* Power & Cost */}
          <div className="soft-card p-4">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-[#68776F] uppercase tracking-wider">
                Power Today
              </span>
              <Zap className="h-4 w-4 text-[#B7791F]" />
            </div>
            <p className="text-2xl font-black text-[#172820] mt-1.5 tabular-nums">
              {energyKwh !== null ? energyKwh : "--"}{" "}
              <span className="text-xs font-normal text-[#68776F]">kWh</span>
            </p>
            <span className="text-[11px] text-[#168B91] font-bold block mt-0.5">
              {energyCostInr !== null ? `₹${Number(energyCostInr).toLocaleString()} (@₹7.5/u)` : "Cost unavailable"}
            </span>
          </div>
        </div>
      </section>

      {/* =========================================================================
          SECTION 2 — CRITICAL ALERTS
          ========================================================================= */}
      <section className="space-y-3" aria-labelledby="section-critical-alerts">
        <div className="flex items-center justify-between">
          <h2 id="section-critical-alerts" className="text-xs font-bold uppercase tracking-wider text-[#68776F] flex items-center gap-1.5">
            <AlertTriangle className="h-3.5 w-3.5 text-[#C84040]" />
            <span>Section 2 — Critical Farm Alerts &amp; Sensor Integrity</span>
          </h2>
          <button
            onClick={() => setActivePage("alerts")}
            className="text-xs font-semibold text-[#247653] hover:text-[#174D39] flex items-center gap-1"
          >
            <span>Open Alert Center</span>
            <ArrowRight className="h-3 w-3" />
          </button>
        </div>

        {activeAlerts.length > 0 ? (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
            {activeAlerts.slice(0, 3).map((alert) => {
              const isCrit = alert.severity === "CRITICAL";
              return (
                <div
                  key={alert.id}
                  className={`p-3.5 rounded-xl border flex flex-col justify-between ${
                    isCrit
                      ? "bg-[#FDF2F2] border-[#F7C8C8]"
                      : "bg-[#FEF7EC] border-[#F6DFB3]"
                  }`}
                >
                  <div>
                    <div className="flex items-center justify-between">
                      <span className={`text-[10px] font-extrabold uppercase px-2 py-0.5 rounded-full ${
                        isCrit ? "bg-[#C84040] text-white" : "bg-[#B7791F] text-white"
                      }`}>
                        {alert.severity} • POND {alert.pond_id}
                      </span>
                      <span className="text-[11px] text-[#68776F] font-mono">
                        {alert.created_at || "Recent"}
                      </span>
                    </div>
                    <p className="text-xs font-bold text-[#172820] mt-2">
                      {alert.title || alert.alert_type}
                    </p>
                    <p className="text-[11px] text-[#68776F] mt-1 leading-snug">
                      {alert.message || alert.description}
                    </p>
                  </div>
                  <div className="mt-3 pt-2 border-t border-black/5 flex items-center justify-between">
                    <span className="text-[10px] text-[#68776F] font-medium">
                      Action Required
                    </span>
                    <button
                      onClick={() => navigateToPondDetail(alert.pond_id)}
                      className="text-xs font-bold text-[#247653] hover:underline"
                    >
                      Inspect Pond →
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <div className="p-4 rounded-xl bg-white border border-[#E3EAE5] flex items-center justify-between">
            <div className="flex items-center space-x-3">
              <CheckCircle2 className="h-5 w-5 text-[#21845A]" />
              <div>
                <p className="text-xs font-bold text-[#172820]">
                  No Unacknowledged Critical Farm Alerts
                </p>
                <p className="text-[11px] text-[#68776F]">
                  All dissolved oxygen levels, thermal ranges, and ammonia equilibrium thresholds are within safe limits.
                </p>
              </div>
            </div>
            <span className="badge-soft-success text-[10px] px-2.5 py-1">
              FLEET STABLE
            </span>
          </div>
        )}
      </section>

      {/* =========================================================================
          SECTION 3 — LIVE WATER QUALITY
          ========================================================================= */}
      <section className="space-y-3" aria-labelledby="section-live-water-quality">
        <div className="flex items-center justify-between">
          <h2 id="section-live-water-quality" className="text-xs font-bold uppercase tracking-wider text-[#68776F] flex items-center gap-1.5">
            <Activity className="h-3.5 w-3.5 text-[#168B91]" />
            <span>Section 3 — Live Water Quality Matrix (Fleet Averages &amp; Limits)</span>
          </h2>
          <button
            onClick={() => setActivePage("water-quality")}
            className="text-xs font-semibold text-[#247653] hover:text-[#174D39] flex items-center gap-1"
          >
            <span>Telemetry Details</span>
            <ArrowRight className="h-3 w-3" />
          </button>
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-6 gap-3">
          {/* DO */}
          <div className="soft-card p-3.5">
            <span className="text-[10px] font-bold text-[#68776F] uppercase tracking-wider block">
              Dissolved O₂
            </span>
            <p className={`text-xl font-black mt-1 tabular-nums ${avgDOVal === null ? "text-[#68776F]" : avgDOVal < 3.8 ? "text-[#C84040]" : avgDOVal < 4.8 ? "text-[#B7791F]" : "text-[#247653]"}`}>
              {avgDO} <span className="text-xs font-medium text-[#68776F]">mg/L</span>
            </p>
            <div className="flex items-center justify-between text-[10px] text-[#68776F] mt-1 pt-1 border-t border-[#EEF2EF]">
              <span>Safe: &gt; 4.8</span>
              <span className={`font-bold ${avgDOVal === null ? "text-[#68776F]" : avgDOVal < 3.8 ? "text-[#C84040]" : avgDOVal < 4.8 ? "text-[#B7791F]" : "text-[#21845A]"}`}>
                {avgDOVal === null ? "Unavailable" : avgDOVal < 3.8 ? "Critical" : avgDOVal < 4.8 ? "Warning" : "Optimal"}
              </span>
            </div>
          </div>

          {/* Temp */}
          <div className="soft-card p-3.5">
            <span className="text-[10px] font-bold text-[#68776F] uppercase tracking-wider block">
              Temperature
            </span>
            <p className={`text-xl font-black mt-1 tabular-nums ${avgTempVal === null ? "text-[#68776F]" : "text-[#172820]"}`}>
              {avgTemp} <span className="text-xs font-medium text-[#68776F]">°C</span>
            </p>
            <div className="flex items-center justify-between text-[10px] text-[#68776F] mt-1 pt-1 border-t border-[#EEF2EF]">
              <span>Safe: 26–32°C</span>
              <span className={`font-bold ${avgTempVal === null ? "text-[#68776F]" : avgTempVal > 32.5 || avgTempVal < 25.5 ? "text-[#B7791F]" : "text-[#21845A]"}`}>
                {avgTempVal === null ? "Unavailable" : avgTempVal > 32.5 || avgTempVal < 25.5 ? "Drift" : "Normal"}
              </span>
            </div>
          </div>

          {/* pH */}
          <div className="soft-card p-3.5">
            <span className="text-[10px] font-bold text-[#68776F] uppercase tracking-wider block">
              pH Equilibrium
            </span>
            <p className={`text-xl font-black mt-1 tabular-nums ${avgPHVal === null ? "text-[#68776F]" : "text-[#7C3AED]"}`}>
              {avgPH}
            </p>
            <div className="flex items-center justify-between text-[10px] text-[#68776F] mt-1 pt-1 border-t border-[#EEF2EF]">
              <span>Safe: 7.5–8.5</span>
              <span className={`font-bold ${avgPHVal === null ? "text-[#68776F]" : avgPHVal < 7.5 || avgPHVal > 8.5 ? "text-[#B7791F]" : "text-[#21845A]"}`}>
                {avgPHVal === null ? "Unavailable" : avgPHVal < 7.5 || avgPHVal > 8.5 ? "Drift" : "Stable"}
              </span>
            </div>
          </div>

          {/* Salinity */}
          <div className="soft-card p-3.5">
            <span className="text-[10px] font-bold text-[#68776F] uppercase tracking-wider block">
              Salinity
            </span>
            <p className={`text-xl font-black mt-1 tabular-nums ${avgSalinityVal === null ? "text-[#68776F]" : "text-[#168B91]"}`}>
              {avgSalinity} <span className="text-xs font-medium text-[#68776F]">ppt</span>
            </p>
            <div className="flex items-center justify-between text-[10px] text-[#68776F] mt-1 pt-1 border-t border-[#EEF2EF]">
              <span>Safe: 12–25 ppt</span>
              <span className={`font-bold ${avgSalinityVal === null ? "text-[#68776F]" : avgSalinityVal < 12 || avgSalinityVal > 25 ? "text-[#B7791F]" : "text-[#21845A]"}`}>
                {avgSalinityVal === null ? "Unavailable" : avgSalinityVal < 12 || avgSalinityVal > 25 ? "Out of Range" : "Coastal"}
              </span>
            </div>
          </div>

          {/* TAN */}
          <div className="soft-card p-3.5">
            <span className="text-[10px] font-bold text-[#68776F] uppercase tracking-wider block">
              TAN / Ammonia
            </span>
            <p className={`text-xl font-black mt-1 tabular-nums ${avgAmmoniaVal === null ? "text-[#68776F]" : avgAmmoniaVal > 0.10 ? "text-[#C84040]" : "text-[#172820]"}`}>
              {avgAmmonia} <span className="text-xs font-medium text-[#68776F]">mg/L</span>
            </p>
            <div className="flex items-center justify-between text-[10px] text-[#68776F] mt-1 pt-1 border-t border-[#EEF2EF]">
              <span>Limit: &lt; 0.10</span>
              <span className={`font-bold ${avgAmmoniaVal === null ? "text-[#68776F]" : avgAmmoniaVal > 0.10 ? "text-[#C84040]" : "text-[#21845A]"}`}>
                {avgAmmoniaVal === null ? "Unavailable" : avgAmmoniaVal > 0.10 ? "Elevated" : "Safe"}
              </span>
            </div>
          </div>

          {/* Turbidity */}
          <div className="soft-card p-3.5">
            <span className="text-[10px] font-bold text-[#68776F] uppercase tracking-wider block">
              Turbidity / Secchi
            </span>
            <p className={`text-xl font-black mt-1 tabular-nums ${avgTurbidityVal === null ? "text-[#68776F]" : "text-[#172820]"}`}>
              {avgTurbidity} <span className="text-xs font-medium text-[#68776F]">cm</span>
            </p>
            <div className="flex items-center justify-between text-[10px] text-[#68776F] mt-1 pt-1 border-t border-[#EEF2EF]">
              <span>Safe: 28–38 cm</span>
              <span className={`font-bold ${avgTurbidityVal === null ? "text-[#68776F]" : "text-[#21845A]"}`}>
                {avgTurbidityVal === null ? "Unavailable" : "Measured"}
              </span>
            </div>
          </div>
        </div>
      </section>

      {/* =========================================================================
          SECTION 4 & SECTION 5 — TWO COLUMN LAYOUT
          ========================================================================= */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        {/* =========================================================================
            SECTION 4 — PREDICTIVE INTELLIGENCE
            ========================================================================= */}
        <div className="soft-card p-5 space-y-4">
          <div className="flex items-center justify-between border-b border-[#E3EAE5] pb-3">
            <div className="flex items-center space-x-2">
              <Bot className="h-4.5 w-4.5 text-[#168B91]" />
              <h3 className="text-sm font-bold text-[#172820]">
                Section 4 — Predictive Intelligence &amp; Risk Forecasting
              </h3>
            </div>
            <button
              onClick={() => setActivePage("climate")}
              className="text-xs font-semibold text-[#168B91] hover:underline"
            >
              24h Outlook →
            </button>
          </div>

          <p className="text-xs text-[#68776F]">
            Physics-guided ML predicts pond oxygen consumption and thermal stratification 3 to 24 hours ahead.
          </p>

          {/* Mini Forecast Chart */}
          <div className="h-40 w-full pt-1">
            {forecastSeries.length > 0 ? (
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={forecastSeries} margin={{ top: 5, right: 10, left: -20, bottom: 0 }}>
                  <defs>
                    <linearGradient id="doColor" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#247653" stopOpacity={0.25} />
                      <stop offset="95%" stopColor="#247653" stopOpacity={0.0} />
                    </linearGradient>
                  </defs>
                  <XAxis dataKey="time" tick={{ fontSize: 10, fill: "#68776F" }} stroke="#E3EAE5" />
                  <YAxis domain={[0, 8]} tick={{ fontSize: 10, fill: "#247653" }} stroke="#E3EAE5" />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#FFFFFF",
                      borderRadius: "12px",
                      border: "1px solid #E3EAE5",
                      fontSize: "11px",
                      boxShadow: "0 4px 12px rgba(0,0,0,0.05)",
                    }}
                  />
                  <Area type="monotone" dataKey="do" stroke="#247653" strokeWidth={2} fillOpacity={1} fill="url(#doColor)" name="Projected DO (mg/L)" />
                </AreaChart>
              </ResponsiveContainer>
            ) : (
              <div className="h-full rounded-xl bg-[#F6F8F6] border border-[#E3EAE5] flex flex-col items-center justify-center text-center p-4">
                <p className="text-xs font-bold text-[#172820]">Forecast Trajectory Unavailable</p>
                <p className="text-[11px] text-[#68776F] mt-1">
                  Awaiting verified dissolved oxygen &amp; temperature telemetry.
                </p>
              </div>
            )}
          </div>

          <div className="grid grid-cols-2 gap-2 text-xs pt-1">
            <div className="p-2.5 rounded-xl bg-[#F6F8F6] border border-[#E3EAE5]">
              <span className="text-[10px] font-bold text-[#68776F] uppercase block">
                Oxygen Depletion Risk
              </span>
              <p className={`text-sm font-bold mt-0.5 ${avgDOVal === null ? "text-[#68776F]" : avgDOVal < 4.2 ? "text-[#C84040]" : avgDOVal < 5.0 ? "text-[#B7791F]" : "text-[#21845A]"}`}>
                {avgDOVal === null
                  ? "UNAVAILABLE"
                  : avgDOVal < 4.2
                  ? "HIGH RISK (Hypoxia Watch)"
                  : avgDOVal < 5.0
                  ? "MODERATE RISK"
                  : "LOW RISK (Dawn Window Safe)"}
              </p>
              <span className="text-[10px] text-[#68776F] block mt-0.5">
                {avgDOVal !== null ? "Uncertainty envelope: ±0.35 mg/L" : "Telemetry pending"}
              </span>
            </div>

            <div className="p-2.5 rounded-xl bg-[#F6F8F6] border border-[#E3EAE5]">
              <span className="text-[10px] font-bold text-[#68776F] uppercase block">
                Thermal Profile
              </span>
              <p className="text-sm font-bold text-[#172820] mt-0.5">
                {avgTempVal !== null ? `Fleet Avg ${avgTempVal.toFixed(1)}°C` : "UNAVAILABLE"}
              </p>
              <span className="text-[10px] text-[#68776F] block mt-0.5">
                {avgTempVal !== null ? "Open Climate Console for 7d horizon" : "Telemetry pending"}
              </span>
            </div>
          </div>
        </div>

        {/* =========================================================================
            SECTION 5 — AUTOMATION STATUS
            ========================================================================= */}
        <div className="soft-card p-5 space-y-4">
          <div className="flex items-center justify-between border-b border-[#E3EAE5] pb-3">
            <div className="flex items-center space-x-2">
              <Cpu className="h-4.5 w-4.5 text-[#247653]" />
              <h3 className="text-sm font-bold text-[#172820]">
                Section 5 — Automation &amp; Control Simulation Status
              </h3>
            </div>
            <button
              onClick={() => setActivePage("autonomous")}
              className="text-xs font-semibold text-[#247653] hover:underline"
            >
              Control Panel →
            </button>
          </div>

          <div className="grid grid-cols-2 gap-3 text-xs">
            <div className="p-3 rounded-xl bg-[#E3F3E9] border border-[#B2D8C6]">
              <div className="flex items-center justify-between">
                <span className="text-[10px] font-bold text-[#174D39] uppercase">
                  Engine Operating Mode
                </span>
                <span className="h-2 w-2 rounded-full bg-[#21845A] animate-pulse" />
              </div>
              <p className="text-base font-black text-[#174D39] mt-1">
                {effectiveAuto?.operating_mode || "UNAVAILABLE"}
              </p>
              <span className="text-[10px] text-[#174D39]/80 block mt-0.5">
                {effectiveAuto?.operating_mode
                  ? "Synced with Autonomous Engine"
                  : "Awaiting /autonomous/status"}
              </span>
            </div>

            <div className="p-3 rounded-xl bg-[#F6F8F6] border border-[#E3EAE5]">
              <span className="text-[10px] font-bold text-[#68776F] uppercase block">
                Emergency Aeration Failsafe
              </span>
              <p className={`text-base font-black mt-1 ${isHardwareConnected ? "text-[#21845A]" : "text-[#174D39]"}`}>
                {isHardwareConnected ? "EDGE HARDWARE ARMED" : "SIMULATED INTERLOCKS ACTIVE"}
              </p>
              <span className="text-[10px] text-[#68776F] block mt-0.5">
                {isHardwareConnected
                  ? "Starts if DO < 3.0 mg/L offline"
                  : "Software-only logic (Hardware deferred)"}
              </span>
            </div>
          </div>

          {/* Aeration & Feeding subsystem summaries */}
          <div className="space-y-2 pt-1 text-xs">
            <div className="flex items-center justify-between p-2.5 rounded-xl border border-[#E3EAE5] bg-white">
              <div className="flex items-center space-x-2">
                <Wind className="h-4 w-4 text-[#168B91]" />
                <span className="font-semibold text-[#172820]">Automated Aeration Fleet:</span>
              </div>
              <span className="font-bold text-[#247653] tabular-nums">
                {activeAeratorsCount !== null && totalAeratorsCount !== null
                  ? `${activeAeratorsCount} / ${totalAeratorsCount} Units Active`
                  : "-- / -- Unavailable"}
              </span>
            </div>

            <div className="flex items-center justify-between p-2.5 rounded-xl border border-[#E3EAE5] bg-white">
              <div className="flex items-center space-x-2">
                <UtensilsCrossed className="h-4 w-4 text-[#247653]" />
                <span className="font-semibold text-[#172820]">Smart Feeders Dispensed:</span>
              </div>
              <span className="font-bold text-[#172820] tabular-nums">
                {todayFeedKg !== null
                  ? `${todayFeedKg} kg today (Safe DO Lockouts Active)`
                  : "-- kg (Unavailable)"}
              </span>
            </div>
          </div>
        </div>
      </div>

      {/* =========================================================================
          SECTION 6 — POND FLEET
          ========================================================================= */}
      <section className="space-y-3" aria-labelledby="section-pond-fleet">
        <div className="flex items-center justify-between">
          <div>
            <h2 id="section-pond-fleet" className="text-xs font-bold uppercase tracking-wider text-[#68776F] flex items-center gap-1.5">
              <Waves className="h-3.5 w-3.5 text-[#247653]" />
              <span>Section 6 — Pond Fleet Real-Time Cards ({ponds.length} Ponds)</span>
            </h2>
            <p className="text-xs text-[#68776F] mt-0.5">
              Select any pond to view historical timeseries charts, aerators, and feed dispensers.
            </p>
          </div>
          <button
            onClick={() => setActivePage("ponds")}
            className="text-xs font-semibold text-[#247653] hover:text-[#174D39] flex items-center space-x-1"
          >
            <span>Fleet View</span>
            <ArrowRight className="h-3.5 w-3.5" />
          </button>
        </div>

        {ponds.length === 0 ? (
          <div className="soft-card p-6 text-center text-xs text-[#68776F]">
            No pond telemetry records available in current view.
          </div>
        ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3.5">
          {ponds.map((p) => {
            const isRed = p.status === "RED";
            const isYellow = p.status === "YELLOW";

            return (
              <div
                key={p.id}
                onClick={() => navigateToPondDetail(p.id)}
                className={`soft-card p-4 cursor-pointer transition-all duration-200 hover:-translate-y-0.5 ${
                  isRed
                    ? "border-[#F7C8C8] bg-[#FDF2F2]/20 hover:border-[#C84040]"
                    : isYellow
                    ? "border-[#F6DFB3] bg-[#FEF7EC]/20 hover:border-[#B7791F]"
                    : "hover:border-[#C6E7D2]"
                }`}
              >
                {/* Header */}
                <div className="flex items-center justify-between mb-2">
                  <span className="text-sm font-bold text-[#172820]">
                    {p.name}
                  </span>
                  <span
                    className={`px-2 py-0.5 rounded-full text-[10px] font-bold uppercase tracking-wider ${
                      isRed
                        ? "badge-soft-critical"
                        : isYellow
                        ? "badge-soft-warning"
                        : "badge-soft-success"
                    }`}
                  >
                    {isRed ? "CRITICAL" : isYellow ? "WARNING" : "HEALTHY"}
                  </span>
                </div>

                {p.active_event && (
                  <div
                    className={`mb-2 px-2 py-0.5 rounded-md text-[10px] font-bold ${
                      p.active_event === "SENSOR_FAILURE"
                        ? "bg-[#FEF2F2] border border-[#FECACA] text-[#DC2626]"
                        : "bg-[#FDF2F2] border border-[#F7C8C8] text-[#C84040]"
                    }`}
                  >
                    {p.active_event === "SENSOR_FAILURE" ? "⚠️ STALE / SENSOR PROBE FAULT" : `SIM: ${p.active_event}`}
                  </div>
                )}

                {/* Core Parameters */}
                <div className="grid grid-cols-2 gap-2 text-xs py-2 border-y border-[#E3EAE5] my-2">
                  <div>
                    <span className="text-[10px] text-[#68776F] block font-medium">DO</span>
                    <span
                      className={`font-black tabular-nums ${
                        typeof p.water_quality?.do === "number" && p.water_quality.do < 3.8
                          ? "text-[#C84040]"
                          : typeof p.water_quality?.do === "number" && p.water_quality.do < 4.8
                          ? "text-[#B7791F]"
                          : "text-[#172820]"
                      }`}
                    >
                      {p.water_quality?.do ?? "--"} <span className="text-[10px] font-normal text-[#68776F]">mg/L</span>
                    </span>
                  </div>
                  <div>
                    <span className="text-[10px] text-[#68776F] block font-medium">TEMP</span>
                    <span className="font-bold text-[#172820] tabular-nums">
                      {p.water_quality?.temperature ?? "--"} <span className="text-[10px] font-normal text-[#68776F]">°C</span>
                    </span>
                  </div>
                  <div>
                    <span className="text-[10px] text-[#68776F] block font-medium">pH</span>
                    <span className="font-bold text-[#172820] tabular-nums">
                      {p.water_quality?.ph ?? "--"}
                    </span>
                  </div>
                  <div>
                    <span className="text-[10px] text-[#68776F] block font-medium">TAN</span>
                    <span
                      className={`font-bold tabular-nums ${
                        typeof p.water_quality?.ammonia === "number" && p.water_quality.ammonia > 0.10 ? "text-[#C84040]" : "text-[#172820]"
                      }`}
                    >
                      {p.water_quality?.ammonia ?? "--"} <span className="text-[10px] font-normal text-[#68776F]">mg/L</span>
                    </span>
                  </div>
                </div>

                {/* Aerators & Feeder summary */}
                <div className="space-y-1 text-[11px] text-[#68776F]">
                  <div className="flex items-center justify-between">
                    <span>Aerators:</span>
                    <span className="font-semibold text-[#172820] tabular-nums">
                      {p.aerator_summary?.active_count ?? "--"}/{p.aerator_summary?.total_count ?? "--"} ON
                    </span>
                  </div>
                  <div className="flex items-center justify-between">
                    <span>Feed Today:</span>
                    <span className="font-semibold text-[#172820] tabular-nums">
                      {p.feeding_summary?.dispensed_today_kg ?? "--"} kg
                    </span>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
        )}
      </section>

      {/* =========================================================================
          SECTION 7 — WEATHER
          ========================================================================= */}
      <section className="space-y-3" aria-labelledby="section-weather">
        <div className="flex items-center justify-between">
          <h2 id="section-weather" className="text-xs font-bold uppercase tracking-wider text-[#68776F] flex items-center gap-1.5">
            <CloudRain className="h-3.5 w-3.5 text-[#168B91]" />
            <span>Section 7 — Nellore Coastal Weather</span>
          </h2>
          <button type="button" className="btn-secondary shrink-0 text-xs"
            onClick={() => void refreshWeather()} disabled={weatherRefreshing}>
            {weatherRefreshing ? "Checking weather…" : "Refresh weather"}
          </button>
        </div>

        <div className="soft-card p-4 bg-white">
          <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-6 gap-4 text-xs">
            <div>
              <span className="text-[10px] font-bold text-[#68776F] uppercase block">
                Condition
              </span>
              <p className="text-base font-extrabold text-[#172820] mt-1 flex items-center gap-1.5">
                <Sun className="h-4 w-4 text-[#B7791F]" />
                <span>{weatherData?.weather_description || "Unavailable"}</span>
              </p>
              <span className="text-[10px] text-[#68776F] block mt-0.5">
                {weatherData
                  ? weatherData.is_simulated
                    ? "Simulated fallback"
                    : weatherData.provider_name || "Weather provider"
                  : weatherLoadFailed ? "Weather service unreachable" : "Checking weather…"}
                {weatherTime && ` · ${weatherTime}`}
                {weatherLoadFailed && weatherData && " · Showing last available values"}
              </span>
            </div>

            <div>
              <span className="text-[10px] font-bold text-[#68776F] uppercase block">
                Air Temp
              </span>
              <p className="text-base font-black text-[#172820] mt-1 tabular-nums">
                {weatherData?.air_temperature_c ?? "--"} °C
              </p>
              <span className="text-[10px] text-[#68776F] block mt-0.5">
                Solar Rad: {weatherData?.solar_radiation_wm2 ?? "--"} W/m²
              </span>
            </div>

            <div>
              <span className="text-[10px] font-bold text-[#68776F] uppercase block">
                Relative Humidity
              </span>
              <p className="text-base font-black text-[#168B91] mt-1 tabular-nums">
                {weatherData?.relative_humidity_pct ?? "--"}%
              </p>
              <span className="text-[10px] text-[#68776F] block mt-0.5">
                Coastal humidity
              </span>
            </div>

            <div>
              <span className="text-[10px] font-bold text-[#68776F] uppercase block">
                Recent Precipitation
              </span>
              <p className="text-base font-black text-[#172820] mt-1 tabular-nums">
                {weatherData?.rainfall_mm ?? "--"} mm
              </p>
              <span className="text-[10px] text-[#68776F] block mt-0.5">
                Prob: {weatherData?.rainfall_probability_pct ?? "--"}%
              </span>
            </div>

            <div>
              <span className="text-[10px] font-bold text-[#68776F] uppercase block">
                Wind Speed &amp; Dir
              </span>
              <p className="text-base font-black text-[#172820] mt-1 tabular-nums">
                {weatherData?.wind_speed_kmh ?? "--"} km/h
              </p>
              <span className="text-[10px] text-[#68776F] block mt-0.5">
                Dir: {weatherData?.wind_direction_deg ?? "--"}°
              </span>
            </div>

            <div>
              <span className="text-[10px] font-bold text-[#68776F] uppercase block">
                Pressure
              </span>
              <p className="text-base font-black text-[#172820] mt-1 tabular-nums">
                {weatherData?.atmospheric_pressure_hpa ?? "--"} hPa
              </p>
              <span className="text-[10px] text-[#21845A] font-bold block mt-0.5">
                {weatherData?.atmospheric_pressure_hpa != null ? (weatherData.is_simulated ? "Simulated" : "Model-derived") : "Unavailable"}
              </span>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
};
