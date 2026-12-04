import React, { useState, useEffect } from "react";
import { api } from "../services/api";
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
} from "recharts";
import {
  Calendar,
  BarChart3,
  Loader2,
  Cpu,
  Activity,
  ShieldAlert,
  CheckCircle,
  AlertTriangle,
  RefreshCw,
  Sliders,
  Database,
  TrendingDown,
} from "lucide-react";

export const Analytics: React.FC = () => {
  const [activeTab, setActiveTab] = useState<"farm" | "ai_monitoring">("farm");
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  // AI Monitoring State
  const [monitoringSummary, setMonitoringSummary] = useState<any>(null);
  const [performanceData, setPerformanceData] = useState<any>(null);
  const [driftData, setDriftData] = useState<any>(null);
  const [alertsData, setAlertsData] = useState<any[]>([]);
  const [recentPredictions, setRecentPredictions] = useState<any[]>([]);
  const [matchingLoading, setMatchingLoading] = useState<boolean>(false);
  const [selectedHorizonVar, setSelectedHorizonVar] = useState<string>("do");

  useEffect(() => {
    loadAnalytics();
  }, []);

  useEffect(() => {
    if (activeTab === "ai_monitoring") {
      loadAIMonitoring();
    }
  }, [activeTab, selectedHorizonVar]);

  const loadAnalytics = async () => {
    try {
      setLoading(true);
      setLoadError(null);
      const res = await api.getAnalytics();
      setData(res);
    } catch (e: any) {
      console.warn("Failed to load analytics", e);
      setLoadError(e?.details?.detail || e?.message || "Failed to load farm analytics from backend.");
    } finally {
      setLoading(false);
    }
  };

  const loadAIMonitoring = async () => {
    try {
      setLoading(true);
      const [summaryRes, perfRes, driftRes, alertsRes, predsRes] = await Promise.allSettled([
        api.getAIMonitoringSummary(),
        api.getAIMonitoringPerformance("WATER_QUALITY", selectedHorizonVar),
        api.getAIMonitoringDrift("AQUAINTEL-PHYS-WQ-V2.0"),
        api.getAIMonitoringAlerts(),
        api.getAIPredictions({ limit: 10 }),
      ]);

      if (summaryRes.status === "fulfilled") setMonitoringSummary(summaryRes.value);
      if (perfRes.status === "fulfilled") setPerformanceData(perfRes.value);
      if (driftRes.status === "fulfilled") setDriftData(driftRes.value);
      if (alertsRes.status === "fulfilled") setAlertsData(alertsRes.value?.alerts || []);
      if (predsRes.status === "fulfilled") setRecentPredictions(predsRes.value?.predictions || []);
    } catch (e) {
      console.warn("Failed to load AI monitoring data", e);
    } finally {
      setLoading(false);
    }
  };

  const handleTriggerMatching = async () => {
    try {
      setMatchingLoading(true);
      await api.matchAIObservations(30);
      await loadAIMonitoring();
    } catch (e) {
      console.warn("Observation matching failed", e);
    } finally {
      setMatchingLoading(false);
    }
  };

  const prod = data?.production || {};
  const feed = data?.feed || {};
  const energy = data?.energy || {};
  const prodTrend = data?.production_trend || [];
  const energyTrend = data?.energy_trend || [];
  const pondTable = data?.pond_performance || [];

  return (
    <div className="space-y-6">
      {/* View Switcher Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <div className="flex items-center space-x-2">
            <span className="p-1.5 rounded-lg bg-[#E3F3E9] text-[#247653]">
              {activeTab === "farm" ? <BarChart3 className="h-5 w-5" /> : <Cpu className="h-5 w-5" />}
            </span>
            <h1 className="text-2xl font-bold text-[#172820] tracking-tight">
              {activeTab === "farm" ? "Farm Performance & Multi-Cycle Analytics" : "AI Prediction Lifecycle & Model Monitoring"}
            </h1>
          </div>
          <p className="text-sm text-[#68776F] mt-1">
            {activeTab === "farm"
              ? "Production Trends • Feed Conversion Ratio (FCR) • Energy Consumption Optimization"
              : "Traceable Prediction Provenance • Horizon Error Tracking • Population Stability Index (PSI) Drift"}
          </p>
        </div>

        {/* Tab Toggle Buttons */}
        <div className="flex items-center space-x-2 bg-white p-1 rounded-xl border border-[#E3EAE5] shadow-soft">
          <button
            onClick={() => setActiveTab("farm")}
            className={`px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-all ${
              activeTab === "farm"
                ? "bg-[#247653] text-white shadow-sm"
                : "text-[#68776F] hover:text-[#172820]"
            }`}
          >
            Farm Analytics
          </button>
          <button
            onClick={() => setActiveTab("ai_monitoring")}
            className={`px-3.5 py-1.5 rounded-lg text-xs font-semibold flex items-center space-x-1.5 transition-all ${
              activeTab === "ai_monitoring"
                ? "bg-[#247653] text-white shadow-sm"
                : "text-[#68776F] hover:text-[#172820]"
            }`}
          >
            <Activity className="h-3.5 w-3.5" />
            <span>AI Monitoring & Drift</span>
          </button>
        </div>
      </div>

      {loadError && activeTab === "farm" && (
        <div className="p-4 rounded-xl bg-[#FDF2F2] border border-[#F7C8C8] text-[#A32D2D] text-xs font-semibold flex items-center justify-between gap-2">
          <span>Analytics unavailable: {loadError}</span>
          <button type="button" onClick={() => void loadAnalytics()} className="underline font-bold">Retry</button>
        </div>
      )}

      {/* ===================================================================== */}
      {/* TAB 1: FARM OPERATIONS ANALYTICS                                      */}
      {/* ===================================================================== */}
      {activeTab === "farm" && (
        <>
          {/* KPI Cards Grid */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <div className="card-soft p-4">
              <span className="text-xs text-[#68776F] font-semibold">Standing Biomass / Est. Harvest</span>
              <div className="text-2xl font-bold text-[#172820] mt-1 tabular-nums">
                {prod.total_biomass_kg != null ? `${Number(prod.total_biomass_kg).toLocaleString()} kg` : "--"}
              </div>
              <span className="text-[10px] text-[#247653] font-bold mt-1 inline-block">
                {prod.projected_harvest_kg != null ? `Est. Harvest: ${Number(prod.projected_harvest_kg).toLocaleString()} kg` : "Awaiting data"}
              </span>
            </div>
            <div className="card-soft p-4">
              <span className="text-xs text-[#68776F] font-semibold">Farm-Wide Target FCR</span>
              <div className="text-2xl font-bold text-[#172820] mt-1 tabular-nums">
                {feed.average_fcr ?? "--"}
              </div>
              <span className="text-[10px] text-[#247653] font-bold mt-1 inline-block">
                {feed.industry_avg_fcr != null ? `vs ${feed.industry_avg_fcr} Industry Avg` : "Unavailable"}
              </span>
            </div>
            <div className="card-soft p-4">
              <span className="text-xs text-[#68776F] font-semibold">Avg Survival Rate</span>
              <div className="text-2xl font-bold text-[#172820] mt-1 tabular-nums">
                {prod.avg_survival_rate_pct != null ? `${prod.avg_survival_rate_pct}%` : "--"}
              </div>
              <span className="text-[10px] text-[#247653] font-bold mt-1 inline-block">
                {prod.avg_growth_rate_g_week != null ? `Est. Growth ${prod.avg_growth_rate_g_week} g/wk` : "Unavailable"}
              </span>
            </div>
            <div className="card-soft p-4">
              <span className="text-xs text-[#68776F] font-semibold">Monthly Grid + Solar Energy</span>
              <div className="text-2xl font-bold text-[#172820] mt-1 tabular-nums">
                {energy.total_kwh_month != null ? `${Number(energy.total_kwh_month).toLocaleString()} kWh` : "--"}
              </div>
              <span className="text-[10px] text-[#247653] font-bold mt-1 inline-block">
                {energy.energy_saved_pct != null ? `-${energy.energy_saved_pct}% AI Optimization` : "Unavailable"}
              </span>
            </div>
          </div>

          {/* Charts Row */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <div className="card-soft p-5">
              <h3 className="text-base font-bold text-[#172820] mb-4">Weekly Production Trend (Biomass vs Feed kg)</h3>
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={prodTrend}>
                    <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#E3EAE5" />
                    <XAxis dataKey="day" tick={{ fill: "#68776F", fontSize: 11 }} />
                    <YAxis tick={{ fill: "#68776F", fontSize: 11 }} />
                    <Tooltip contentStyle={{ borderRadius: "8px", border: "1px solid #E3EAE5" }} />
                    <Legend />
                    <Bar dataKey="biomass" name="Biomass (kg)" fill="#247653" radius={[4, 4, 0, 0]} />
                    <Bar dataKey="feed_consumed" name="Feed (kg)" fill="#81B29A" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="card-soft p-5">
              <h3 className="text-base font-bold text-[#172820] mb-4">Energy Consumption Mix (kWh)</h3>
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={energyTrend}>
                    <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#E3EAE5" />
                    <XAxis dataKey="day" tick={{ fill: "#68776F", fontSize: 11 }} />
                    <YAxis tick={{ fill: "#68776F", fontSize: 11 }} />
                    <Tooltip contentStyle={{ borderRadius: "8px", border: "1px solid #E3EAE5" }} />
                    <Legend />
                    <Bar dataKey="grid_kwh" name="Grid (kWh)" fill="#3D5A80" radius={[4, 4, 0, 0]} />
                    <Bar dataKey="solar_kwh" name="Solar (kWh)" fill="#247653" radius={[4, 4, 0, 0]} />
                    <Bar dataKey="dg_kwh" name="DG Backup (kWh)" fill="#E07A5F" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>

          {/* Pond Performance Table */}
          <div className="card-soft overflow-hidden">
            <div className="p-4 border-b border-[#E3EAE5] flex justify-between items-center">
              <h3 className="text-base font-bold text-[#172820]">Cycle-to-Date Pond Performance Breakdown</h3>
              <span className="text-xs text-[#68776F] font-semibold">{pondTable.length} Ponds Monitored</span>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm text-[#172820]">
                <thead className="bg-[#F8FAF9] text-[#68776F] text-xs font-semibold border-b border-[#E3EAE5]">
                  <tr>
                    <th className="py-3 px-4">Pond</th>
                    <th className="py-3 px-4">Cycle DOC</th>
                    <th className="py-3 px-4">Biomass (kg)</th>
                    <th className="py-3 px-4">FCR</th>
                    <th className="py-3 px-4">Survival %</th>
                    <th className="py-3 px-4">Growth Rate</th>
                    <th className="py-3 px-4">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E3EAE5]">
                  {pondTable.map((p: any) => (
                    <tr key={p.pond_number ?? p.name} className="hover:bg-[#F3F7F5]">
                      <td className="py-3.5 px-4 font-bold">{p.name || `Pond ${String(p.pond_number).padStart(2, "0")}`}</td>
                      <td className="py-3.5 px-4 tabular-nums">{p.doc} d</td>
                      <td className="py-3.5 px-4 tabular-nums">{p.biomass_kg?.toLocaleString()}</td>
                      <td className="py-3.5 px-4 font-semibold tabular-nums">{p.fcr}</td>
                      <td className="py-3.5 px-4 tabular-nums">{p.survival_pct}%</td>
                      <td className="py-3.5 px-4 font-semibold tabular-nums">{p.growth_rate_g_week} g/wk</td>
                      <td className="py-3.5 px-4">
                        <span
                          className={`text-[10px] font-bold ${
                            p.status === "RED"
                              ? "badge-soft-danger"
                              : p.status === "YELLOW"
                              ? "badge-soft-warning"
                              : "badge-soft-success"
                          }`}
                        >
                          {p.status}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}

      {/* ===================================================================== */}
      {/* TAB 2: AI PREDICTION PERSISTENCE & MODEL MONITORING (PHASE 4D.3)      */}
      {/* ===================================================================== */}
      {activeTab === "ai_monitoring" && (
        <div className="space-y-6">
          {/* Advisory Safety Governance Banner */}
          <div className="bg-[#FFF8E7] border border-[#F3DEB0] rounded-xl p-4 flex items-start space-x-3 text-xs text-[#8A5800]">
            <ShieldAlert className="h-5 w-5 text-[#B87A00] flex-shrink-0 mt-0.5" />
            <div>
              <span className="font-bold uppercase tracking-wider block text-[11px] text-[#6E4600] mb-0.5">
                Phase 4D.3 AI Model Governance & Actuator Interlock Notice
              </span>
              All predictions, multi-horizon forecast curves, and drift detection alerts are strictly advisory.
              Motor energization for aerators and auto-feeders is governed by authoritative Phase 4C safety gates
              (e.g. 4.5 mg/L DO feeding lockout). Automated model deployment, approval, or retirement is strictly prohibited.
              Real observations are strictly isolated from synthetic/simulated telemetry.
            </div>
          </div>

          {/* Quick Metrics Bar */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
            <div className="card-soft p-4">
              <span className="text-xs text-[#68776F] font-semibold">Total Persisted Predictions</span>
              <div className="text-2xl font-bold text-[#172820] mt-1 tabular-nums">
                {monitoringSummary?.total_predictions || 0}
              </div>
              <div className="text-[10px] text-[#68776F] mt-1 flex space-x-2">
                <span>Real: <strong className="text-[#247653]">{monitoringSummary?.real_predictions || 0}</strong></span>
                <span>Sim: <strong className="text-[#68776F]">{monitoringSummary?.simulated_predictions || 0}</strong></span>
              </div>
            </div>

            <div className="card-soft p-4">
              <span className="text-xs text-[#68776F] font-semibold">Matched Ground-Truth</span>
              <div className="text-2xl font-bold text-[#247653] mt-1 tabular-nums">
                {monitoringSummary?.total_matched_observations || 0}
              </div>
              <span className="text-[10px] text-[#68776F] mt-1 block">Validated sensor telemetry</span>
            </div>

            <div className="card-soft p-4">
              <span className="text-xs text-[#68776F] font-semibold">Active Drift Alerts</span>
              <div className="text-2xl font-bold text-[#D9534F] mt-1 tabular-nums">
                {monitoringSummary?.active_drift_alerts_count || 0}
              </div>
              <span className="text-[10px] text-[#D9534F] font-bold mt-1 block">
                {monitoringSummary?.active_drift_alerts_count ? "Advisory Action Recommended" : "Distributions Stable"}
              </span>
            </div>

            <div className="card-soft p-4 flex flex-col justify-between">
              <div>
                <span className="text-xs text-[#68776F] font-semibold">Telemetry Matching Engine</span>
                <span className="text-[10px] text-[#68776F] block mt-1">±30m Ground-Truth Window</span>
              </div>
              <button
                onClick={handleTriggerMatching}
                disabled={matchingLoading}
                className="mt-2 w-full py-1.5 px-3 bg-[#247653] text-white text-xs font-semibold rounded-lg hover:bg-[#1D6043] transition-all flex items-center justify-center space-x-1.5 disabled:opacity-50"
              >
                {matchingLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
                <span>Match Observations</span>
              </button>
            </div>
          </div>

          {/* Model Performance Across Horizons */}
          <div className="card-soft p-5">
            <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 mb-4">
              <div>
                <h3 className="text-base font-bold text-[#172820] flex items-center space-x-2">
                  <TrendingDown className="h-4 w-4 text-[#247653]" />
                  <span>Forecast Error Degradation Across Horizons (MAE & RMSE)</span>
                </h3>
                <p className="text-xs text-[#68776F] mt-0.5">
                  Empirical evaluation of prediction degradation from 3-hour to 168-hour (7-day) forecast horizons.
                </p>
              </div>

              {/* Variable Filter */}
              <div className="flex items-center space-x-2">
                <span className="text-xs text-[#68776F] font-semibold">Metric:</span>
                <select
                  value={selectedHorizonVar}
                  onChange={(e) => setSelectedHorizonVar(e.target.value)}
                  className="text-xs border border-[#E3EAE5] rounded-lg px-2.5 py-1 text-[#172820] bg-white font-medium focus:outline-none focus:border-[#247653]"
                >
                  <option value="do">Dissolved Oxygen (DO, mg/L)</option>
                  <option value="temperature">Water Temperature (°C)</option>
                  <option value="ph">pH (units)</option>
                  <option value="salinity">Salinity (ppt)</option>
                </select>
              </div>
            </div>

            {/* Horizon Metrics Grid */}
            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
              {[3, 6, 12, 24, 72, 168].map((h) => {
                const hKey = `${h}h`;
                const hData = performanceData?.horizons?.[hKey] || {};
                const isEvaluated = hData.status === "EVALUATED";
                const mae = isEvaluated ? hData.mae : "--";
                const rmse = isEvaluated ? hData.rmse : "--";
                const skill = hData.persistence_baseline?.skill_score;

                return (
                  <div key={hKey} className="border border-[#E3EAE5] rounded-xl p-3 bg-[#F8FAF9]">
                    <div className="flex justify-between items-center mb-1.5">
                      <span className="text-xs font-bold text-[#172820]">{hKey.toUpperCase()} Horizon</span>
                      <span className={`text-[9px] font-bold px-1.5 py-0.5 rounded ${
                        isEvaluated ? "bg-[#E3F3E9] text-[#247653]" : "bg-[#F0F2F1] text-[#68776F]"
                      }`}>
                        {isEvaluated ? `n=${hData.sample_count}` : "Pending"}
                      </span>
                    </div>

                    <div className="space-y-1 text-xs">
                      <div className="flex justify-between">
                        <span className="text-[#68776F]">MAE:</span>
                        <strong className="text-[#172820] font-mono">{mae}</strong>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-[#68776F]">RMSE:</span>
                        <strong className="text-[#172820] font-mono">{rmse}</strong>
                      </div>
                      <div className="flex justify-between pt-1 border-t border-[#E3EAE5] text-[11px]">
                        <span className="text-[#68776F]">Skill:</span>
                        <span className={`font-semibold ${skill && skill > 0 ? "text-[#247653]" : "text-[#68776F]"}`}>
                          {skill !== null && skill !== undefined ? `${(skill * 100).toFixed(1)}%` : "--"}
                        </span>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
            <div className="text-[11px] text-[#68776F] mt-3">
              * Skill Score compares model error against naive persistence baseline (y_pred = y_t0). Positive values indicate skill superiority over naive persistence.
            </div>
          </div>

          {/* Active Drift Alerts & Population Stability Index (PSI) */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            {/* Drift Detection Logs */}
            <div className="card-soft p-5">
              <h3 className="text-base font-bold text-[#172820] mb-1 flex items-center space-x-2">
                <Sliders className="h-4 w-4 text-[#247653]" />
                <span>Data & Feature Drift Monitoring (PSI / KS)</span>
              </h3>
              <p className="text-xs text-[#68776F] mb-4">
                Screens incoming sensor features for distribution shifts vs 14-day reference baseline.
              </p>

              {driftData?.drift_logs && driftData.drift_logs.length > 0 ? (
                <div className="space-y-2.5">
                  {driftData.drift_logs.slice(0, 5).map((log: any, idx: number) => (
                    <div key={idx} className="border border-[#E3EAE5] rounded-xl p-3 bg-white flex items-center justify-between">
                      <div>
                        <div className="flex items-center space-x-2">
                          <span className="text-xs font-bold text-[#172820] uppercase">{log.feature_name || "Telemetry"}</span>
                          <span className="text-[10px] text-[#68776F] font-mono">({log.metric_name})</span>
                        </div>
                        <div className="text-[11px] text-[#68776F] mt-0.5">
                          Score: <strong className="text-[#172820]">{log.drift_score?.toFixed(4)}</strong>
                          {log.p_value !== null && log.p_value !== undefined && (
                            <span className="ml-2 font-mono text-[10px]">(p = {log.p_value.toFixed(4)})</span>
                          )}
                        </div>
                      </div>

                      <span className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                        log.alert_level === "CRITICAL"
                          ? "bg-[#FDE8E8] text-[#D9534F]"
                          : log.alert_level === "WARNING"
                          ? "bg-[#FFF4E5] text-[#B87A00]"
                          : "bg-[#E3F3E9] text-[#247653]"
                      }`}>
                        {log.alert_level}
                      </span>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="text-center py-8 text-xs text-[#68776F] bg-[#F8FAF9] rounded-xl border border-dashed border-[#E3EAE5]">
                  <CheckCircle className="h-6 w-6 text-[#247653] mx-auto mb-1" />
                  <span>Telemetry feature distributions stable. No drift detected.</span>
                </div>
              )}
            </div>

            {/* Model Registry Governance Status */}
            <div className="card-soft p-5">
              <h3 className="text-base font-bold text-[#172820] mb-1 flex items-center space-x-2">
                <Database className="h-4 w-4 text-[#247653]" />
                <span>Model Registry Governance & Deployment States</span>
              </h3>
              <p className="text-xs text-[#68776F] mb-4">
                Enforces ModelRegistry.can_deploy_production() gates. Synthetic models remain restricted.
              </p>

              <div className="space-y-3">
                {(monitoringSummary?.models || []).slice(0, 4).map((m: any) => (
                  <div key={m.model_id} className="border border-[#E3EAE5] rounded-xl p-3 bg-white">
                    <div className="flex items-center justify-between mb-1">
                      <span className="text-xs font-bold text-[#172820] font-mono">{m.model_id}</span>
                      <div className="flex items-center space-x-1.5">
                        {m.is_synthetic && (
                          <span className="text-[9px] font-bold bg-[#F0F2F1] text-[#68776F] px-1.5 py-0.5 rounded">
                            SYNTHETIC DEMO
                          </span>
                        )}
                        <span className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                          m.lifecycle_status === "APPROVED"
                            ? "bg-[#E3F3E9] text-[#247653]"
                            : m.lifecycle_status === "DEPLOYED"
                            ? "bg-[#E0F2FE] text-[#0369A1]"
                            : "bg-[#F3F4F6] text-[#4B5563]"
                        }`}>
                          {m.lifecycle_status}
                        </span>
                      </div>
                    </div>

                    <div className="text-[11px] text-[#68776F] grid grid-cols-2 gap-1 mt-1">
                      <div>Domain: <strong className="text-[#172820]">{m.domain}</strong></div>
                      <div>Version: <strong className="text-[#172820]">{m.version}</strong></div>
                      <div>Algorithm: <span className="text-[#172820]">{m.algorithm}</span></div>
                      <div>Deployment: <span className="text-[#172820]">{m.deployment_status}</span></div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>

          {/* Recent Persisted Predictions Audit Table */}
          <div className="card-soft overflow-hidden">
            <div className="p-4 border-b border-[#E3EAE5] flex justify-between items-center">
              <div>
                <h3 className="text-base font-bold text-[#172820]">Recent Traceable Prediction Records</h3>
                <p className="text-xs text-[#68776F]">Full audit trail across Water Quality, Disease, Feeding, and Growth</p>
              </div>
              <span className="text-xs font-semibold text-[#68776F]">Showing latest 10 records</span>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm text-[#172820]">
                <thead className="bg-[#F8FAF9] text-[#68776F] text-xs font-semibold border-b border-[#E3EAE5]">
                  <tr>
                    <th className="py-3 px-4">Prediction ID</th>
                    <th className="py-3 px-4">Domain</th>
                    <th className="py-3 px-4">Model & Version</th>
                    <th className="py-3 px-4">Target Horizon</th>
                    <th className="py-3 px-4">Data Quality</th>
                    <th className="py-3 px-4">Provenance</th>
                    <th className="py-3 px-4">Safety Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E3EAE5]">
                  {recentPredictions.length > 0 ? (
                    recentPredictions.map((pred: any) => (
                      <tr key={pred.prediction_id} className="hover:bg-[#F3F7F5] text-xs">
                        <td className="py-3 px-4 font-mono font-bold text-[#247653]">{pred.prediction_id}</td>
                        <td className="py-3 px-4 font-semibold">{pred.domain}</td>
                        <td className="py-3 px-4 text-[#68776F] font-mono">{pred.model_version}</td>
                        <td className="py-3 px-4 tabular-nums">
                          {pred.forecast_horizon_hours ? `${pred.forecast_horizon_hours}h` : "N/A"}
                        </td>
                        <td className="py-3 px-4">
                          <span className={`text-[10px] font-bold px-1.5 py-0.5 rounded ${
                            pred.data_quality_status === "SUFFICIENT_DATA"
                              ? "bg-[#E3F3E9] text-[#247653]"
                              : "bg-[#FFF4E5] text-[#B87A00]"
                          }`}>
                            {pred.data_quality_status}
                          </span>
                        </td>
                        <td className="py-3 px-4">
                          <span className={`text-[10px] font-bold px-1.5 py-0.5 rounded ${
                            pred.is_simulated
                              ? "bg-[#F3F4F6] text-[#68776F]"
                              : "bg-[#E0F2FE] text-[#0369A1]"
                          }`}>
                            {pred.is_simulated ? "SIMULATED" : "REAL TELEMETRY"}
                          </span>
                        </td>
                        <td className="py-3 px-4 font-mono text-[10px] text-[#68776F]">
                          {pred.safety_interlock_status}
                        </td>
                      </tr>
                    ))
                  ) : (
                    <tr>
                      <td colSpan={7} className="py-6 text-center text-xs text-[#68776F]">
                        No prediction records found. Run forecasts or disease assessments to populate audit trail.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {loading && (
        <div className="text-center py-2 text-xs text-[#68776F] flex items-center justify-center space-x-1">
          <Loader2 className="h-3.5 w-3.5 animate-spin text-[#247653]" />
          <span>Synchronizing analytics and model monitoring telemetry...</span>
        </div>
      )}
    </div>
  );
};
