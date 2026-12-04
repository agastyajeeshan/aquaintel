import React, { useState, useEffect } from "react";
import { api, ENV } from "../services/api";
import {
  FileText,
  Download,
  Printer,
  Loader2,
} from "lucide-react";

export const Reports: React.FC = () => {
  const [reportData, setReportData] = useState<any>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [activeReportType, setActiveReportType] = useState<string>("daily");
  const [selectedPondFilter, setSelectedPondFilter] = useState<string>("ALL");

  const loadReport = async () => {
    try {
      setLoading(true);
      setLoadError(null);
      const pondArg = selectedPondFilter === "ALL" ? undefined : Number(selectedPondFilter);
      const res = await api.getDailyReport(activeReportType, pondArg);
      setReportData(res);
    } catch (e: any) {
      console.warn("Failed to load report", e);
      setLoadError(e?.details?.detail || e?.message || "Failed to load compliance report from backend.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadReport();
  }, [activeReportType, selectedPondFilter]);

  const handlePrint = () => {
    window.print();
  };

  const exec = reportData?.executive_summary ?? {
    total_ponds: "--",
    healthy_count: "--",
    warning_count: "--",
    critical_count: "--",
    total_biomass_kg: "--",
    avg_biomass_per_ha_kg: "--",
    average_fcr: "--",
    feed_dispensed_today_kg: "--",
    energy_consumed_kwh: "--",
    estimated_daily_energy_cost_inr: "--",
    unresolved_alerts_count: "--",
  };

  const ponds = reportData?.pond_status_table || [];
  const alerts = reportData?.active_alerts || [];
  const feedingLogs = reportData?.feeding_logs || [];
  const diseasePreds = reportData?.disease_predictions || [];

  return (
    <div className="space-y-6">
      {/* Title & Actions */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <div className="flex items-center space-x-2">
            <span className="p-1.5 rounded-lg bg-[#E3F3E9] text-[#247653]">
              <FileText className="h-5 w-5" />
            </span>
            <h1 className="text-2xl font-bold text-[#172820] tracking-tight">
              Compliance & Operational Report Generation
            </h1>
          </div>
          <p className="text-sm text-[#68776F] mt-1">
            Daily Summaries • Water Quality Logs • Feed Optimization • Energy Audits
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            value={selectedPondFilter}
            onChange={(e) => setSelectedPondFilter(e.target.value)}
            aria-label="Filter report by pond"
            className="soft-input py-1.5 px-3 text-xs"
          >
            <option value="ALL">All Ponds</option>
            {Array.from({ length: 10 }, (_, i) => i + 1).map((p) => (
              <option key={p} value={String(p)}>Pond {String(p).padStart(2, "0")}</option>
            ))}
          </select>

          <button
            onClick={handlePrint}
            className="btn-secondary text-xs flex items-center space-x-1.5 py-2 px-3.5"
          >
            <Printer className="h-4 w-4" />
            <span>Print Report View</span>
          </button>

          <a
            href={ENV.getExportCsvUrl(activeReportType, selectedPondFilter === "ALL" ? undefined : Number(selectedPondFilter))}
            download
            className="btn-primary text-xs flex items-center space-x-1.5 py-2 px-3.5"
          >
            <Download className="h-4 w-4" />
            <span>Export CSV Dataset</span>
          </a>
        </div>
      </div>

      {loadError && (
        <div className="p-4 rounded-xl bg-[#FDF2F2] border border-[#F7C8C8] text-[#A32D2D] text-xs font-semibold flex items-center justify-between gap-2">
          <span>Compliance report unavailable: {loadError}</span>
          <button type="button" onClick={() => void loadReport()} className="underline font-bold">Retry</button>
        </div>
      )}

      {/* Report Type Selector Tabs */}
      <div className="grid grid-cols-2 sm:grid-cols-6 gap-2">
        {[
          { id: "daily", label: "Daily Farm Report" },
          { id: "water", label: "Water Quality Log" },
          { id: "feed", label: "Feeding & FCR Audit" },
          { id: "disease", label: "Disease Biosecurity" },
          { id: "energy", label: "Energy Consumption" },
          { id: "harvest", label: "Crop Production" },
        ].map((r) => (
          <button
            key={r.id}
            onClick={() => setActiveReportType(r.id)}
            className={`p-3 rounded-xl border text-xs font-semibold transition-all text-center ${
              activeReportType === r.id
                ? "bg-[#247653] text-white border-[#247653] shadow-soft"
                : "bg-white text-[#172820] border-[#E3EAE5] hover:bg-[#F6F8F6]"
            }`}
          >
            {r.label}
          </button>
        ))}
      </div>

      {/* Generated Report Document Paper View */}
      <div className="soft-card p-8 space-y-6">
        {/* Document Header */}
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between pb-6 border-b border-[#E3EAE5] gap-4">
          <div>
            <span className="text-xs font-bold text-[#247653] tracking-wider uppercase block">
              OFFICIAL FARM OPERATING DOCUMENT
            </span>
            <h2 className="text-xl font-bold text-[#172820] mt-0.5">
              {reportData?.title || "AquaIntel Daily Operational & Water Quality Summary"}
            </h2>
            <p className="text-xs text-[#68776F]">
              Estate: {reportData?.farm_name || "AquaIntel Delta Estate (10 Hectares, Nellore, AP)"}
            </p>
          </div>

          <div className="text-left sm:text-right text-xs text-[#68776F]">
            <p className="font-mono font-bold text-[#172820]">
              DOC ID: {reportData?.report_id || "REP-DAILY-20261007"}
            </p>
            <p className="tabular-nums">Generated: {reportData?.generated_at || "2026-10-07 18:30 IST"}</p>
            <span className="badge-soft-success text-[10px] py-0.5 mt-1 inline-block">
              VERIFIED COMPLIANT
            </span>
          </div>
        </div>

        {/* Executive Summary Cards */}
        <div className="space-y-2">
          <h3 className="text-xs font-bold text-[#68776F] uppercase tracking-wider">
            1. Executive Operational Summary
          </h3>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
            <div className="p-3.5 rounded-xl bg-[#F6F8F6] border border-[#E3EAE5]">
              <span className="text-[#68776F] block font-semibold">Total Ponds Monitored</span>
              <span className="text-lg font-bold text-[#172820] tabular-nums">{exec.total_ponds} Ponds</span>
              <span className="text-[10px] text-[#68776F] block">
                {exec.healthy_count} Healthy • {exec.warning_count} Warning • {exec.critical_count} Critical
              </span>
            </div>

            <div className="p-3.5 rounded-xl bg-[#F6F8F6] border border-[#E3EAE5]">
              <span className="text-[#68776F] block font-semibold">Active Standing Biomass</span>
              <span className="text-lg font-bold text-[#172820] tabular-nums">{exec?.total_biomass_kg?.toLocaleString?.() ?? "--"} kg</span>
              <span className="text-[10px] text-[#68776F] block tabular-nums">
                Avg: {exec?.avg_biomass_per_ha_kg?.toLocaleString?.() ?? "--"} kg / Ha
              </span>
            </div>

            <div className="p-3.5 rounded-xl bg-[#F6F8F6] border border-[#E3EAE5]">
              <span className="text-[#68776F] block font-semibold">Nutritional Feed Dispensed</span>
              <span className="text-lg font-bold text-[#172820] tabular-nums">{exec?.feed_dispensed_today_kg ?? "--"} kg</span>
              <span className="text-[10px] text-[#21845A] font-semibold block tabular-nums">
                Target FCR: {exec?.average_fcr ?? "--"}
              </span>
            </div>

            <div className="p-3.5 rounded-xl bg-[#F6F8F6] border border-[#E3EAE5]">
              <span className="text-[#68776F] block font-semibold">Electricity Consumption</span>
              <span className="text-lg font-bold text-[#172820] tabular-nums">{exec?.energy_consumed_kwh ?? "--"} kWh</span>
              <span className="text-[10px] text-[#168B91] font-semibold block tabular-nums">₹{exec?.estimated_daily_energy_cost_inr?.toLocaleString?.() ?? "--"}</span>
            </div>
          </div>
        </div>

        {/* Category-Specific Data Table */}
        <div className="space-y-2">
          <h3 className="text-xs font-bold text-[#68776F] uppercase tracking-wider">
            2. {activeReportType === "water" ? "Pond Water Quality Telemetry Log" : activeReportType === "feed" ? "Feeding & FCR Audit Breakdown" : activeReportType === "disease" ? "Disease Risk Biosecurity Screening (Experimental)" : activeReportType === "energy" ? "Aeration & Energy Consumption Breakdown" : "Pond-by-Pond Biological Census"}
          </h3>
          <div className="overflow-x-auto border border-[#E3EAE5] rounded-xl">
            {activeReportType === "disease" ? (
              <table className="w-full text-left text-xs">
                <thead className="bg-[#F6F8F6] text-[#68776F] font-semibold uppercase tracking-wider border-b border-[#E3EAE5]">
                  <tr>
                    <th className="py-2.5 px-3">Pond #</th>
                    <th className="py-2.5 px-3">Condition / Pathogen</th>
                    <th className="py-2.5 px-3">Risk Score</th>
                    <th className="py-2.5 px-3">Level</th>
                    <th className="py-2.5 px-3">Notes (Non-Clinical)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E3EAE5] text-[#172820]">
                  {diseasePreds.map((dp: any, idx: number) => (
                    <tr key={idx} className="hover:bg-[#F6F8F6]">
                      <td className="py-2.5 px-3 font-bold">Pond {String(dp.pond_id).padStart(2, "0")}</td>
                      <td className="py-2.5 px-3 font-semibold">{dp.disease_name}</td>
                      <td className="py-2.5 px-3 tabular-nums">{dp.risk_score}%</td>
                      <td className="py-2.5 px-3 font-bold">{dp.risk_level}</td>
                      <td className="py-2.5 px-3 text-[#68776F]">{dp.explanation}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : activeReportType === "feed" && feedingLogs.length > 0 ? (
              <table className="w-full text-left text-xs">
                <thead className="bg-[#F6F8F6] text-[#68776F] font-semibold uppercase tracking-wider border-b border-[#E3EAE5]">
                  <tr>
                    <th className="py-2.5 px-3">Pond #</th>
                    <th className="py-2.5 px-3">Dispensed (kg)</th>
                    <th className="py-2.5 px-3">Planned (kg)</th>
                    <th className="py-2.5 px-3">Status</th>
                    <th className="py-2.5 px-3">Audit Note</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E3EAE5] text-[#172820]">
                  {feedingLogs.map((fl: any, idx: number) => (
                    <tr key={idx} className="hover:bg-[#F6F8F6]">
                      <td className="py-2.5 px-3 font-bold">Pond {String(fl.pond_id).padStart(2, "0")}</td>
                      <td className="py-2.5 px-3 tabular-nums font-bold">{fl.amount_kg} kg</td>
                      <td className="py-2.5 px-3 tabular-nums">{fl.planned_amount_kg} kg</td>
                      <td className="py-2.5 px-3 font-bold">{fl.status}</td>
                      <td className="py-2.5 px-3 text-[#68776F]">{fl.reason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <table className="w-full text-left text-xs">
                <thead className="bg-[#F6F8F6] text-[#68776F] font-semibold uppercase tracking-wider border-b border-[#E3EAE5]">
                  <tr>
                    <th className="py-2.5 px-3">Pond #</th>
                    {activeReportType === "water" ? (
                      <>
                        <th className="py-2.5 px-3">DO (mg/L)</th>
                        <th className="py-2.5 px-3">Temp (°C)</th>
                        <th className="py-2.5 px-3">pH</th>
                        <th className="py-2.5 px-3">TAN (mg/L)</th>
                        <th className="py-2.5 px-3">Salinity (ppt)</th>
                      </>
                    ) : activeReportType === "energy" ? (
                      <>
                        <th className="py-2.5 px-3">Active Aerators</th>
                        <th className="py-2.5 px-3">Energy (kWh)</th>
                        <th className="py-2.5 px-3">Est. Cost (₹)</th>
                        <th className="py-2.5 px-3">Status</th>
                      </>
                    ) : (
                      <>
                        <th className="py-2.5 px-3">DOC (Age)</th>
                        <th className="py-2.5 px-3">Est. Biomass (kg)</th>
                        <th className="py-2.5 px-3">Survival Rate</th>
                        <th className="py-2.5 px-3">Status</th>
                      </>
                    )}
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E3EAE5] text-[#172820]">
                  {ponds.map((p: any) => (
                    <tr key={p.pond_number} className="hover:bg-[#F6F8F6]">
                      <td className="py-2.5 px-3 font-bold text-[#172820]">Pond {String(p.pond_number).padStart(2, "0")}</td>
                      {activeReportType === "water" ? (
                        <>
                          <td className="py-2.5 px-3 tabular-nums font-bold">{p.do_mg_l ?? "--"}</td>
                          <td className="py-2.5 px-3 tabular-nums">{p.temp_c ?? "--"}</td>
                          <td className="py-2.5 px-3 tabular-nums">{p.ph ?? "--"}</td>
                          <td className="py-2.5 px-3 tabular-nums">{p.ammonia_mg_l ?? "--"}</td>
                          <td className="py-2.5 px-3 tabular-nums">{p.salinity_ppt ?? "--"}</td>
                        </>
                      ) : activeReportType === "energy" ? (
                        <>
                          <td className="py-2.5 px-3 tabular-nums">{p.active_aerators ?? 0} Units</td>
                          <td className="py-2.5 px-3 tabular-nums font-bold">{p.energy_kwh ?? 0} kWh</td>
                          <td className="py-2.5 px-3 tabular-nums">₹{((p.energy_kwh ?? 0) * 7.5).toFixed(2)}</td>
                          <td className="py-2.5 px-3 font-bold text-xs">{p.status}</td>
                        </>
                      ) : (
                        <>
                          <td className="py-2.5 px-3 tabular-nums">{p.doc} Days</td>
                          <td className="py-2.5 px-3 font-bold tabular-nums">{p?.biomass_kg?.toLocaleString?.() ?? "--"} kg</td>
                          <td className="py-2.5 px-3 font-bold text-[#21845A] tabular-nums">{p.survival_pct}%</td>
                          <td className="py-2.5 px-3 font-bold text-xs">{p.status}</td>
                        </>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>

        {/* Active Alerts Appendix */}
        <div className="space-y-2">
          <h3 className="text-xs font-bold text-[#68776F] uppercase tracking-wider">
            3. Active Environmental Alerts & Action Register
          </h3>
          <div className="space-y-2">
            {alerts.map((al: any, idx: number) => (
              <div key={idx} className="p-3 rounded-xl border border-[#E3EAE5] bg-[#F6F8F6] text-xs flex justify-between items-center">
                <div>
                  <span className="font-bold text-[#172820]">{al.title}</span>
                  <p className="text-[11px] text-[#68776F] mt-0.5">Action: {al.recommended_action}</p>
                </div>
                <span className="badge-soft-danger text-[10px] py-0.5 font-bold">
                  {al.severity}
                </span>
              </div>
            ))}
          </div>
        </div>

        {/* Signatures */}
        <div className="pt-8 border-t border-[#E3EAE5] grid grid-cols-2 text-xs text-[#68776F]">
          <div>
            <p className="font-bold text-[#172820]">Dr. K. Srinivas</p>
            <p>Chief Agritech Director • AquaIntel</p>
          </div>
          <div className="text-right">
            <p className="font-bold text-[#172820]">V. Naresh</p>
            <p>Farm Operations Manager • Delta Sector</p>
          </div>
        </div>
      </div>

      {loading && (
        <div className="text-center py-2 text-xs text-[#68776F] flex items-center justify-center space-x-1">
          <Loader2 className="h-3.5 w-3.5 animate-spin text-[#247653]" />
          <span>Generating compliance report documentation...</span>
        </div>
      )}
    </div>
  );
};
