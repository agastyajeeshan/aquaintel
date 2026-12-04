import React, { useState } from "react";
import { useApp } from "../context/AppContext";
import { ENV } from "../services/api";
import {
  Activity,
  Droplets,
  Thermometer,
  ShieldCheck,
  AlertTriangle,
  ArrowUpDown,
  Download,
  Info,
} from "lucide-react";

export const WaterQuality: React.FC = () => {
  const { ponds, navigateToPondDetail, operatingState, dataSource, apiError, refreshData } = useApp();
  const [selectedParam, setSelectedParam] = useState<string>("all");

  const thresholds = [
    { param: "Dissolved Oxygen (DO)", optimal: "5.0 – 7.5 mg/L", safeMin: "4.0 mg/L", critical: "< 3.5 mg/L", impact: "Hypoxia, shrimp asphyxiation, immune collapse" },
    { param: "Water Temperature", optimal: "28.0 – 31.0 °C", safeMin: "26.0 °C", critical: "< 24°C or > 34°C", impact: "Cold thermal shock or metabolic overheating" },
    { param: "pH Level", optimal: "7.8 – 8.3", safeMin: "7.5", critical: "< 7.2 or > 8.8", impact: "Acidosis, exoskeleton softening, alkaline stress" },
    { param: "Unionized Ammonia (TAN)", optimal: "0.00 – 0.05 mg/L", safeMin: "0.08 mg/L", critical: "> 0.12 mg/L", impact: "Gill gill lamellae burning, mortality" },
    { param: "Salinity", optimal: "16.0 – 24.0 ppt", safeMin: "10.0 ppt", critical: "< 8 or > 32 ppt", impact: "Osmotic disruption and molting failure" },
    { param: "Turbidity (Secchi Disk)", optimal: "30.0 – 40.0 cm", safeMin: "25.0 cm", critical: "< 20 or > 50 cm", impact: "Phytoplankton crash or excessive bloom" },
  ];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 pb-2 border-b border-[#E3EAE5]">
        <div>
          <h1 className="text-2xl font-extrabold text-[#172820] tracking-tight">
            Water Quality Intelligence &amp; Telemetry Matrix
          </h1>
          <p className="text-xs text-[#68776F] font-medium mt-1">
            10-Pond Multi-Parameter Sensor Grid • Continuous RS485 Submerged Optical Probes
          </p>
        </div>

        <a
          href={ENV.getExportCsvUrl()}
          download
          className="btn-secondary text-xs"
        >
          <Download className="h-4 w-4 text-[#168B91]" />
          <span>Export Telemetry CSV</span>
        </a>
      </div>

      {apiError && (
        <div className="p-4 rounded-xl bg-[#FDF2F2] border border-[#F7C8C8] text-[#A32D2D] text-xs font-semibold flex items-center justify-between gap-2">
          <span>Water quality telemetry unavailable: {apiError}</span>
          <button type="button" onClick={() => void refreshData()} className="underline font-bold">Retry</button>
        </div>
      )}

      {/* 10-Pond Telemetry Comparison Table */}
      <div className="soft-card overflow-hidden">
        <div className="px-6 py-4 border-b border-[#E3EAE5] flex items-center justify-between">
          <div>
            <h2 className="text-sm font-extrabold text-[#172820]">
              Fleet Real-Time Telemetry Matrix
            </h2>
            <p className="text-xs text-[#68776F] flex items-center gap-1.5 mt-0.5">
              <span>Source: <strong className="text-[#172820]">{dataSource}</strong></span>
              <span>•</span>
              <span>State: <strong className={operatingState === "LIVE" ? "text-[#247653]" : "text-[#7C3AED]"}>{operatingState}</strong></span>
            </p>
          </div>
          <span className={`text-xs px-2.5 py-0.5 rounded-full font-bold ${
            operatingState === "LIVE"
              ? "badge-soft-success"
              : operatingState === "DEMO"
              ? "bg-[#F5F3FF] text-[#6D28D9] border border-[#DDD6FE]"
              : "badge-soft-warning"
          }`}>
            {operatingState} ({ponds.length} Ponds)
          </span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-[#EFF4F0] text-[#68776F] font-bold uppercase tracking-wider border-b border-[#E3EAE5]">
              <tr>
                <th className="py-3 px-4">Pond</th>
                <th className="py-3 px-4">Status</th>
                <th className="py-3 px-4">DO (mg/L)</th>
                <th className="py-3 px-4">Temp (°C)</th>
                <th className="py-3 px-4">pH</th>
                <th className="py-3 px-4">Ammonia (mg/L)</th>
                <th className="py-3 px-4">Salinity (ppt)</th>
                <th className="py-3 px-4">Secchi (cm)</th>
                <th className="py-3 px-4 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#EEF2EF] text-[#172820] font-medium">
              {ponds.length === 0 ? (
                <tr>
                  <td colSpan={9} className="py-8 text-center text-xs text-[#68776F]">
                    {apiError ? "Backend telemetry connection unavailable." : "No pond telemetry records loaded."}
                  </td>
                </tr>
              ) : ponds.map((p) => {
                const wq = p?.water_quality;
                const doVal = wq?.do;
                const ammVal = wq?.ammonia;
                const isCritDO = typeof doVal === "number" && doVal < 3.8;
                const isWarnDO = typeof doVal === "number" && doVal < 4.8;
                const isHighAmm = typeof ammVal === "number" && ammVal > 0.10;

                return (
                  <tr
                    key={p.id}
                    className="hover:bg-[#F6F8F6] transition-colors cursor-pointer"
                    onClick={() => navigateToPondDetail(p.id)}
                  >
                    <td className="py-3.5 px-4 font-bold text-[#172820]">
                      {p.name}
                    </td>
                    <td className="py-3.5 px-4">
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-bold uppercase ${
                          p.status === "RED"
                            ? "badge-soft-critical"
                            : p.status === "YELLOW"
                            ? "badge-soft-warning"
                            : "badge-soft-success"
                        }`}
                      >
                        {p.status}
                      </span>
                    </td>
                    <td className="py-3.5 px-4 tabular-nums">
                      <span
                        className={`font-black ${
                          isCritDO ? "text-[#C84040]" : isWarnDO ? "text-[#B7791F]" : "text-[#172820]"
                        }`}
                      >
                        {doVal ?? "--"}
                      </span>
                    </td>
                    <td className="py-3.5 px-4 font-bold text-[#172820] tabular-nums">
                      {wq?.temperature ?? "--"}
                    </td>
                    <td className="py-3.5 px-4 font-bold text-[#172820] tabular-nums">
                      {wq?.ph ?? "--"}
                    </td>
                    <td className="py-3.5 px-4 tabular-nums">
                      <span className={`font-bold ${isHighAmm ? "text-[#C84040]" : "text-[#172820]"}`}>
                        {ammVal ?? "--"}
                      </span>
                    </td>
                    <td className="py-3.5 px-4 font-bold text-[#172820] tabular-nums">
                      {wq?.salinity ?? "--"}
                    </td>
                    <td className="py-3.5 px-4 font-bold text-[#172820] tabular-nums">
                      {wq?.turbidity ?? "--"}
                    </td>
                    <td className="py-3.5 px-4 text-right">
                      <span className="text-[#247653] font-bold hover:underline">
                        Details &rarr;
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {/* Biological Threshold Reference Matrix */}
      <div className="soft-card p-6 space-y-4">
        <div className="flex items-center space-x-2.5 pb-2 border-b border-[#E3EAE5]">
          <Info className="h-4.5 w-4.5 text-[#168B91]" />
          <div>
            <h3 className="text-sm font-extrabold text-[#172820]">
              Commercial Litopenaeus vannamei Biological Safety Standards
            </h3>
            <p className="text-xs text-[#68776F]">
              Scientific aquaculture thresholds for semi-intensive brackish water culture
            </p>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {thresholds.map((t, idx) => (
            <div key={idx} className="p-4 rounded-xl border border-[#E3EAE5] bg-[#F6F8F6] space-y-1.5 text-xs">
              <span className="font-bold text-[#172820] block text-sm">
                {t.param}
              </span>
              <div className="flex justify-between text-[#68776F]">
                <span>Optimal Range:</span>
                <span className="font-bold text-[#21845A]">{t.optimal}</span>
              </div>
              <div className="flex justify-between text-[#68776F]">
                <span>Safe Floor/Ceiling:</span>
                <span className="font-bold text-[#B7791F]">{t.safeMin}</span>
              </div>
              <div className="flex justify-between text-[#68776F]">
                <span>Critical Trigger:</span>
                <span className="font-bold text-[#C84040]">{t.critical}</span>
              </div>
              <p className="text-[11px] text-[#68776F] pt-1.5 border-t border-[#E3EAE5]/70">
                Risk: {t.impact}
              </p>
            </div>
          ))}
        </div>
      </div>
    </div>
  );

};
