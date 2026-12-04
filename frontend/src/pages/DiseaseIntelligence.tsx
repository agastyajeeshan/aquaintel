import React, { useState, useEffect } from "react";
import { useApp } from "../context/AppContext";
import { api, ENV } from "../services/api";
import {
  Microscope,
  Info,
  CheckCircle,
  Database,
  RefreshCw,
  SlidersHorizontal,
  FlaskConical,
  Camera,
  Upload,
  ShieldAlert,
  Layers,
  AlertTriangle,
  Loader2,
} from "lucide-react";

type DiseaseIntelligenceMode = "MODE_C" | "MODE_A" | "MODE_B";

export const DiseaseIntelligence: React.FC = () => {
  const { ponds } = useApp();
  const [activeMode, setActiveMode] = useState<DiseaseIntelligenceMode>("MODE_C");
  const [risksData, setRisksData] = useState<any[]>([]);
  const [selectedPondId, setSelectedPondId] = useState<number>(8); // Pond 8 has elevated risk for demo
  const [loading, setLoading] = useState<boolean>(true);

  // Dataset & Model Provenance State
  const [datasetReport, setDatasetReport] = useState<any>(null);
  const [modelStatus, setModelStatus] = useState<any>(null);
  const [cvModelStatus, setCvModelStatus] = useState<any>(null);
  const [validatingDataset, setValidatingDataset] = useState<boolean>(false);
  const [showDataDetails, setShowDataDetails] = useState<boolean>(false);

  // Mode A / C Computer Vision Specimen & Upload State
  const [cvSamples, setCvSamples] = useState<any[]>([]);
  const [selectedSampleId, setSelectedSampleId] = useState<string>("");
  const [uploadedFile, setUploadedFile] = useState<File | null>(null);
  const [confidenceThreshold, setConfidenceThreshold] = useState<number>(0.6);

  // Mode B / C Sensor Source & Interactive Parameters
  const [usePondTelemetry, setUsePondTelemetry] = useState<boolean>(false);
  const [simDO, setSimDO] = useState<number>(3.4);
  const [simTemp, setSimTemp] = useState<number>(26.5);
  const [simPH, setSimPH] = useState<number>(8.0);
  const [simSalinity, setSimSalinity] = useState<number>(20.0);
  const [simAmmonia, setSimAmmonia] = useState<number>(0.12);
  const [simMortality, setSimMortality] = useState<number>(18);
  const [simFeedResp, setSimFeedResp] = useState<string>("REDUCED");
  const [simResult, setSimResult] = useState<any>(null);

  // Combined Mode A + B + C Output
  const [combinedResult, setCombinedResult] = useState<any>(null);
  const [evaluatingCombined, setEvaluatingCombined] = useState<boolean>(false);
  const [combinedError, setCombinedError] = useState<string | null>(null);

  const loadAllData = async () => {
    try {
      setLoading(true);
      const [risksRes, reportRes, modelRes, cvStatRes, cvSampRes] = await Promise.allSettled([
        api.getDiseaseRisks(),
        api.getAIDataQualityReport(),
        api.getAIModelStatus(),
        api.getCVDiseaseModelStatus(),
        api.getCVDiseaseSamples(),
      ]);

      if (risksRes.status === "fulfilled" && Array.isArray(risksRes.value)) {
        setRisksData(risksRes.value);
      }
      if (reportRes.status === "fulfilled") setDatasetReport(reportRes.value);
      if (modelRes.status === "fulfilled") setModelStatus(modelRes.value);
      if (cvStatRes.status === "fulfilled") setCvModelStatus(cvStatRes.value);
      if (cvSampRes.status === "fulfilled" && Array.isArray(cvSampRes.value)) {
        setCvSamples(cvSampRes.value);
        if (cvSampRes.value.length > 0 && !selectedSampleId) {
          setSelectedSampleId(cvSampRes.value[0].sample_id);
        }
      }
    } catch (e) {
      console.warn("Failed to load disease intelligence data", e);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAllData();
  }, []);

  const handleRunValidation = async () => {
    try {
      setValidatingDataset(true);
      const res = await api.validateAIDataset();
      if (res && res.report) {
        setDatasetReport(res.report);
      }
      const mRes = await api.getAIModelStatus();
      setModelStatus(mRes);
    } catch (e) {
      console.error("Validation error:", e);
    } finally {
      setValidatingDataset(false);
    }
  };

  const hasAuthToken = () =>
    typeof window !== "undefined" && Boolean(window.localStorage?.getItem(ENV.authTokenKey));

  const runCombinedIntelligence = async (
    overrideFile?: File | null,
    overrideSampleId?: string
  ) => {
    try {
      setEvaluatingCombined(true);
      setCombinedError(null);
      const fd = new FormData();
      const activeFile = overrideFile !== undefined ? overrideFile : uploadedFile;
      const activeSample = overrideSampleId !== undefined ? overrideSampleId : selectedSampleId;

      if (activeFile) {
        fd.append("file", activeFile);
      } else if (activeSample) {
        fd.append("sample_id", activeSample);
      }
      fd.append("confidence_threshold", confidenceThreshold.toString());
      fd.append("include_gradcam", "true");

      if (usePondTelemetry) {
        fd.append("pond_id", selectedPondId.toString());
        fd.append("simulation_mode", "false");
      } else {
        if (hasAuthToken()) {
          fd.append("pond_id", selectedPondId.toString());
        }
        fd.append("simulation_mode", "true");
        fd.append("do_mg_l", simDO.toString());
        fd.append("temperature_c", simTemp.toString());
        fd.append("ph", simPH.toString());
        fd.append("salinity_ppt", simSalinity.toString());
        fd.append("tan_mg_l", simAmmonia.toString());
        fd.append("mortality_count_24h", simMortality.toString());
        fd.append("feeding_response", simFeedResp);
      }

      const res = await api.evaluateCombinedDiseaseIntelligence(fd);
      setCombinedResult(res);
      if (res?.mode_b_environmental_disease_risk) {
        setSimResult(res.mode_b_environmental_disease_risk);
      }
    } catch (e: any) {
      setCombinedError(
        e?.details?.detail || "Unable to evaluate combined disease intelligence for the selected configuration."
      );
    } finally {
      setEvaluatingCombined(false);
    }
  };

  const runCustomEvaluation = async () => {
    try {
      const payload: Record<string, any> = {
        simulation_mode: !usePondTelemetry,
        temperature_c: simTemp,
        do_mg_l: simDO,
        ph: simPH,
        salinity_ppt: simSalinity,
        tan_mg_l: simAmmonia,
        mortality_count_24h: simMortality,
        feeding_response: simFeedResp,
      };
      if (usePondTelemetry || hasAuthToken()) {
        payload.pond_id = selectedPondId;
      }
      const res = await api.evaluateDiseaseRisk(payload);
      setSimResult(res);
    } catch (e) {
      console.warn("Failed custom evaluation", e);
    }
  };

  useEffect(() => {
    runCustomEvaluation();
    runCombinedIntelligence();
  }, [simDO, simTemp, simPH, simSalinity, simAmmonia, simMortality, simFeedResp, selectedPondId, usePondTelemetry, selectedSampleId, confidenceThreshold]);

  const selectedPondRisk = risksData.find((r) => r.pond_id === selectedPondId) || risksData[0];

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <div className="flex items-center space-x-2">
            <span className="p-1.5 rounded-lg bg-[#E3F3E9] text-[#247653]">
              <Microscope className="h-5 w-5" />
            </span>
            <h1 className="text-2xl font-bold text-[#172820] tracking-tight">
              Disease Risk Intelligence & Biosecurity
            </h1>
          </div>
          <p className="text-sm text-[#68776F] mt-1">
            Multi-Pathogen Predictive Risk Estimation & Environmental Vulnerability Assessment
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span className="badge-soft-warning">
            ⚠️ EXPERIMENTAL MODEL (SYNTHETIC)
          </span>
          <span className="badge-soft-info">
            WSSV • Vibriosis • EMS/AHPND • Black Gill
          </span>
        </div>
      </div>

      {/* Mandatory Scientific & Veterinary Notice */}
      <div className="p-4 rounded-xl bg-amber-50/70 border border-amber-200/80 text-amber-950 text-xs flex items-start space-x-3 shadow-soft">
        <Info className="h-5 w-5 text-amber-700 shrink-0 mt-0.5" />
        <div className="space-y-1">
          <p className="font-bold tracking-wide">
            VETERINARY GOVERNANCE & SCIENTIFIC SAFETY DISCLAIMER:
          </p>
          <p className="text-amber-900 leading-relaxed">
            AquaIntel provides mathematical disease <strong>vulnerability risk scoring</strong> based on ambient water-quality stressors (hypoxia, thermal shock, toxic ammonia) and behavioral feed response. Water parameters and computer vision alone <strong>cannot confirm pathogen infection</strong>. Models trained on synthetic baseline datasets are experimental and must not be used for chemical medication or culling decisions. Laboratory RT-qPCR assays and physical inspection by certified aquatic animal health professionals remain mandatory.
          </p>
        </div>
      </div>

      {/* Three-Mode Disease Intelligence Selector */}
      <div className="soft-card p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-xs font-bold text-[#68776F] uppercase tracking-wider">
            Select Disease Intelligence Operational Mode:
          </span>
          <div className="flex flex-wrap gap-1.5">
            {(cvModelStatus?.governance_classifications || [
              "RESEARCH_PROTOTYPE",
              "NON_CLINICAL",
              "TARGET_SPECIES_UNVALIDATED",
              "PRODUCTION_DEPLOYMENT_BLOCKED",
            ]).map((g: string) => (
              <span key={g} className="px-2 py-0.5 rounded-full bg-amber-100 text-amber-950 font-mono text-[10px] font-bold">
                {g}
              </span>
            ))}
          </div>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          <button
            onClick={() => setActiveMode("MODE_C")}
            className={`p-3 rounded-xl border text-left transition-all ${
              activeMode === "MODE_C"
                ? "bg-[#247653] text-white border-[#247653] shadow-soft"
                : "bg-[#F6F8F6] text-[#172820] border-[#E3EAE5] hover:bg-[#EFF4F0]"
            }`}
          >
            <div className="flex items-center space-x-2 text-xs font-bold">
              <Layers className="h-4 w-4" />
              <span>MODE C — Combined Intelligence</span>
            </div>
            <p className={`text-[11px] mt-1 ${activeMode === "MODE_C" ? "text-emerald-100" : "text-[#68776F]"}`}>
              Side-by-side Image CV + Sensor Risk with transparent rule-based safety advisory (no score fusion).
            </p>
          </button>

          <button
            onClick={() => setActiveMode("MODE_A")}
            className={`p-3 rounded-xl border text-left transition-all ${
              activeMode === "MODE_A"
                ? "bg-[#247653] text-white border-[#247653] shadow-soft"
                : "bg-[#F6F8F6] text-[#172820] border-[#E3EAE5] hover:bg-[#EFF4F0]"
            }`}
          >
            <div className="flex items-center space-x-2 text-xs font-bold">
              <Camera className="h-4 w-4" />
              <span>MODE A — Image Computer Vision</span>
            </div>
            <p className={`text-[11px] mt-1 ${activeMode === "MODE_A" ? "text-emerald-100" : "text-[#68776F]"}`}>
              Frozen Phase 4D.5.2 ResNet-18 (Test Acc 81.54%, Macro F1 0.7655) with Grad-CAM & abstention.
            </p>
          </button>

          <button
            onClick={() => setActiveMode("MODE_B")}
            className={`p-3 rounded-xl border text-left transition-all ${
              activeMode === "MODE_B"
                ? "bg-[#247653] text-white border-[#247653] shadow-soft"
                : "bg-[#F6F8F6] text-[#172820] border-[#E3EAE5] hover:bg-[#EFF4F0]"
            }`}
          >
            <div className="flex items-center space-x-2 text-xs font-bold">
              <Database className="h-4 w-4" />
              <span>MODE B — Environmental Risk ML</span>
            </div>
            <p className={`text-[11px] mt-1 ${activeMode === "MODE_B" ? "text-emerald-100" : "text-[#68776F]"}`}>
              Synthetic-data-trained tabular RF pipeline + live pond telemetry water-quality stressors.
            </p>
          </button>
        </div>
      </div>

      {/* MODE A / MODE C Integrated Image Computer Vision & Combined Rule-Based Advisory */}
      {(activeMode === "MODE_C" || activeMode === "MODE_A") && (
        <div className="soft-card p-6 space-y-5">
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 pb-3 border-b border-[#E3EAE5]">
            <div className="flex items-center space-x-3">
              <div className="p-2 rounded-xl bg-[#E3F3E9] text-[#247653]">
                <Camera className="h-5 w-5" />
              </div>
              <div>
                <h2 className="text-base font-bold text-[#172820]">
                  {activeMode === "MODE_C"
                    ? "Mode C: Side-by-Side Image Vision + Environmental Risk & Rule Advisory"
                    : "Mode A: Trained ResNet-18 Shrimp Specimen Classification"}
                </h2>
                <p className="text-xs text-[#68776F]">
                  Upload a shrimp photo or select a curated validation specimen; reconciles real CV inference with environmental telemetry.
                </p>
              </div>
            </div>

            <div className="flex items-center gap-2 shrink-0">
              {uploadedFile && (
                <button
                  type="button"
                  onClick={() => {
                    const fallbackId = cvSamples[0]?.sample_id || "";
                    setUploadedFile(null);
                    setSelectedSampleId(fallbackId);
                    void runCombinedIntelligence(null, fallbackId);
                  }}
                  className="btn-secondary text-xs py-2 px-3"
                >
                  Clear Photo
                </button>
              )}
              <label className="btn-primary text-xs flex items-center space-x-2 py-2 px-3.5 cursor-pointer">
                <Upload className="h-4 w-4" />
                <span>Upload Shrimp Photo</span>
                <input
                  type="file"
                  accept="image/*"
                  onChange={(e) => {
                    const f = e.target.files?.[0] || null;
                    if (f) {
                      setUploadedFile(f);
                      setSelectedSampleId("");
                      void runCombinedIntelligence(f, "");
                    }
                  }}
                  className="hidden"
                />
              </label>
            </div>
          </div>

          {/* Specimen Selector & Threshold */}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-bold text-[#68776F] uppercase">Validation Specimen:</span>
              {cvSamples.map((s) => {
                const isSel = selectedSampleId === s.sample_id && !uploadedFile;
                return (
                  <button
                    key={s.sample_id}
                    onClick={() => {
                      setUploadedFile(null);
                      setSelectedSampleId(s.sample_id);
                    }}
                    className={`px-2.5 py-1 rounded-lg text-[11px] font-semibold border transition-all ${
                      isSel
                        ? "bg-[#247653] text-white border-[#247653]"
                        : "bg-[#F6F8F6] text-[#172820] border-[#E3EAE5] hover:bg-[#EFF4F0]"
                    }`}
                  >
                    {s.sample_id} ({s.true_source_label.replace(/_/g, " ")})
                  </button>
                );
              })}
            </div>

            <div className="flex items-center space-x-2 text-xs">
              <span className="text-[#68776F] font-semibold">Abstain &lt;</span>
              <select
                value={confidenceThreshold}
                onChange={(e) => setConfidenceThreshold(parseFloat(e.target.value))}
                className="soft-input py-1 px-2 text-xs font-mono"
              >
                <option value={0.45}>0.45</option>
                <option value={0.6}>0.60</option>
                <option value={0.75}>0.75</option>
              </select>
            </div>
          </div>

          {combinedError && (
            <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-red-900 text-xs font-semibold">
              {combinedError}
            </div>
          )}

          {evaluatingCombined && !combinedResult ? (
            <div className="p-8 text-center text-xs text-[#68776F] flex items-center justify-center space-x-2">
              <Loader2 className="h-4 w-4 animate-spin text-[#247653]" />
              <span>Running real ResNet-18 vision inference and rule reconciliation...</span>
            </div>
          ) : combinedResult ? (
            <div className="space-y-4">
              <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
                {/* Visual Panel (Mode A) */}
                <div className="lg:col-span-6 p-4 rounded-xl bg-[#F6F8F6] border border-[#E3EAE5] space-y-3">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-bold text-[#172820]">
                      MODE A — Image-Based CV (ResNet-18 Safetensors)
                    </span>
                    <span className="text-[10px] font-mono text-[#68776F]">
                      {combinedResult.mode_a_computer_vision?.inference_latency_ms ?? "--"} ms
                    </span>
                  </div>

                  {combinedResult.mode_a_computer_vision ? (
                    <div className="space-y-3">
                      <div className="grid grid-cols-2 gap-3">
                        <div className="aspect-square rounded-lg overflow-hidden bg-[#11241C] border border-[#E3EAE5]">
                          {combinedResult.mode_a_computer_vision.input_preview_data_uri && (
                            <img
                              src={combinedResult.mode_a_computer_vision.input_preview_data_uri}
                              alt="Specimen Input"
                              className="w-full h-full object-contain"
                            />
                          )}
                        </div>
                        <div className="aspect-square rounded-lg overflow-hidden bg-[#11241C] border border-[#E3EAE5]">
                          {combinedResult.mode_a_computer_vision.gradcam_overlay_data_uri && (
                            <img
                              src={combinedResult.mode_a_computer_vision.gradcam_overlay_data_uri}
                              alt="Grad-CAM Attention"
                              className="w-full h-full object-contain"
                            />
                          )}
                        </div>
                      </div>

                      <div className="flex items-center justify-between p-2.5 rounded-lg bg-white border border-[#E3EAE5] text-xs">
                        <div>
                          <span className="text-[10px] text-[#68776F] block uppercase font-bold">
                            Experimental Visual Class
                          </span>
                          <span className="font-bold text-sm text-[#172820]">
                            {combinedResult.mode_a_computer_vision.abstained
                              ? "ABSTAINED / UNCERTAIN"
                              : combinedResult.mode_a_computer_vision.predicted_class}
                          </span>
                        </div>
                        <div className="text-right">
                          <span className="font-mono font-bold text-[#247653] text-base">
                            {combinedResult.mode_a_computer_vision.max_confidence != null
                              ? `${(combinedResult.mode_a_computer_vision.max_confidence * 100).toFixed(1)}%`
                              : "--"}
                          </span>
                          <span className="block text-[10px] font-mono text-[#68776F]">
                            {combinedResult.mode_a_computer_vision.uncertainty_status}
                          </span>
                        </div>
                      </div>

                      <div className="space-y-1 text-[11px]">
                        {Object.entries(combinedResult.mode_a_computer_vision.class_probabilities || {}).map(([clsName, prob]: any) => (
                          <div key={clsName} className="flex items-center">
                            <span className="w-36 font-mono text-[#68776F] truncate">{clsName}</span>
                            <div className="flex-1 h-1.5 bg-[#EFF4F0] rounded-full mx-2 overflow-hidden">
                              <div className="h-1.5 bg-[#247653] rounded-full" style={{ width: `${prob * 100}%` }} />
                            </div>
                            <span className="w-11 text-right font-mono font-bold text-[#172820]">
                              {(prob * 100).toFixed(1)}%
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  ) : (
                    <p className="text-xs text-[#68776F]">Select or upload a shrimp image to run ResNet-18 inference.</p>
                  )}
                </div>

                {/* Combined Mode C Advisory Panel */}
                <div className="lg:col-span-6 p-4 rounded-xl bg-[#F6F8F6] border border-[#E3EAE5] flex flex-col justify-between space-y-3">
                  <div className="space-y-3">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-bold text-[#172820]">
                        MODE C — Combined Rule-Based Advisory
                      </span>
                      <span className="px-2 py-0.5 rounded bg-slate-200 text-slate-800 font-mono text-[10px] font-bold">
                        NO PROBABILITY FUSION
                      </span>
                    </div>

                    <div
                      className={`p-3 rounded-xl border text-xs ${
                        combinedResult.mode_c_combined_advisory?.advisory_priority === "PRIORITY_ESCALATION"
                          ? "bg-red-50 border-red-200 text-red-950"
                          : combinedResult.mode_c_combined_advisory?.advisory_priority === "MITIGATE_STRESS_AND_SCOUT" ||
                            combinedResult.mode_c_combined_advisory?.advisory_priority === "INSPECT_AND_CONFIRM"
                          ? "bg-amber-50 border-amber-200 text-amber-950"
                          : "bg-emerald-50 border-emerald-200 text-emerald-950"
                      }`}
                    >
                      <span className="font-mono text-[10px] font-bold uppercase block">
                        State: {combinedResult.mode_c_combined_advisory?.combined_advisory_state}
                      </span>
                      <p className="font-bold text-sm mt-0.5">
                        {combinedResult.mode_c_combined_advisory?.headline}
                      </p>
                    </div>

                    {/* Safety Controls Verification */}
                    <div className="grid grid-cols-2 gap-2 text-[11px]">
                      <div className={`p-2 rounded-lg border ${combinedResult.mode_c_combined_advisory?.safety_controls?.actuator_lockout_active ? "bg-red-50 border-red-200 text-red-900 font-bold" : "bg-white border-[#E3EAE5] text-[#172820]"}`}>
                        <span className="block text-[10px] uppercase text-[#68776F]">Actuator Lockout (DO &lt; 4.5)</span>
                        {combinedResult.mode_c_combined_advisory?.safety_controls?.actuator_lockout_active ? "LOCKOUT ACTIVE" : "CLEAR"}
                      </div>
                      <div className={`p-2 rounded-lg border ${combinedResult.mode_c_combined_advisory?.safety_controls?.ai_feeding_stop_advisory ? "bg-red-50 border-red-200 text-red-900 font-bold" : "bg-white border-[#E3EAE5] text-[#172820]"}`}>
                        <span className="block text-[10px] uppercase text-[#68776F]">AI Feed Stop (DO &lt; 3.2)</span>
                        {combinedResult.mode_c_combined_advisory?.safety_controls?.ai_feeding_stop_advisory ? "STOP ADVISORY ACTIVE" : "CLEAR"}
                      </div>
                    </div>

                    {/* Triggered Rules */}
                    <div className="space-y-1">
                      <span className="text-[11px] font-bold text-[#172820] block">Triggered Rules:</span>
                      <ul className="space-y-1 text-[11px] text-[#68776F]">
                        {combinedResult.mode_c_combined_advisory?.triggered_rules?.map((r: string, i: number) => (
                          <li key={i} className="font-mono text-[10px] leading-snug bg-white px-2 py-1 rounded border border-[#E3EAE5]">
                            {r}
                          </li>
                        ))}
                      </ul>
                    </div>

                    {/* Recommendations */}
                    <div className="space-y-1">
                      <span className="text-[11px] font-bold text-[#172820] block">Recommended Actions (No Auto-Dosing):</span>
                      <ul className="space-y-1 text-[11px] text-[#172820]">
                        {combinedResult.mode_c_combined_advisory?.recommendations?.map((rec: string, i: number) => (
                          <li key={i} className="flex items-start space-x-1.5">
                            <CheckCircle className="h-3.5 w-3.5 text-[#247653] shrink-0 mt-0.5" />
                            <span>{rec}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  </div>

                  <div className="pt-2 border-t border-[#E3EAE5] text-[10px] text-[#68776F] flex items-center space-x-1.5">
                    <ShieldAlert className="h-3.5 w-3.5 text-amber-700 shrink-0" />
                    <span>Zero L. vannamei / RT-qPCR clinical validation; no automated actuator or chemical dispatch.</span>
                  </div>
                </div>
              </div>
            </div>
          ) : null}
        </div>
      )}

      {/* Dataset & Model Provenance Registry */}
      <div className="soft-card p-5 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 pb-3 border-b border-[#E3EAE5]">
          <div className="flex items-center space-x-3">
            <div className="p-2 rounded-xl bg-[#E3F3E9] text-[#247653]">
              <Database className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-[#172820]">
                Dataset & ML Pipeline Provenance Registry
              </h2>
              <p className="text-xs text-[#68776F]">
                Offline ZIP archive ingestion, schema validation audit, and training provenance
              </p>
            </div>
          </div>

          <div className="flex items-center space-x-2">
            <button
              onClick={handleRunValidation}
              disabled={validatingDataset}
              className="btn-primary text-xs flex items-center space-x-1.5 py-1.5 px-3"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${validatingDataset ? "animate-spin" : ""}`} />
              <span>{validatingDataset ? "Auditing Pipeline..." : "Run Validation Audit"}</span>
            </button>
            <button
              onClick={() => setShowDataDetails(!showDataDetails)}
              className="btn-secondary text-xs py-1.5 px-3"
            >
              {showDataDetails ? "Hide Class Matrix" : "View Class Matrix"}
            </button>
          </div>
        </div>

        {/* Provenance KPI Grid */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
          <div className="p-3 bg-[#F6F8F6] rounded-xl border border-[#E3EAE5]">
            <span className="text-[11px] font-bold text-[#68776F] uppercase tracking-wider block">
              Discovered Archive
            </span>
            <span
              className="text-xs font-mono font-semibold text-[#172820] truncate block mt-0.5"
              title={datasetReport?.zip_archive_path || "AquaIntel_Prawn_Disease_Dataset_Starter_Pack.zip"}
            >
              {datasetReport?.zip_archive_path ? datasetReport.zip_archive_path.split("/").pop() : "Starter Pack ZIP"}
            </span>
            <span className="text-[10px] text-[#247653] font-semibold block mt-1">
              Extracted: ai/data/disease/raw
            </span>
          </div>

          <div className="p-3 bg-[#F6F8F6] rounded-xl border border-[#E3EAE5]">
            <span className="text-[11px] font-bold text-[#68776F] uppercase tracking-wider block">
              Dataset Records
            </span>
            <span className="text-lg font-bold text-[#172820] tabular-nums block mt-0.5">
              {datasetReport?.total_rows_loaded || 1200} Rows
            </span>
            <span className="badge-soft-warning text-[10px] py-0.5 mt-0.5 inline-block">
              {datasetReport?.provenance?.synthetic_rows || 1200} Synthetic Demo / 0 Real
            </span>
          </div>

          <div className="p-3 bg-[#F6F8F6] rounded-xl border border-[#E3EAE5]">
            <span className="text-[11px] font-bold text-[#68776F] uppercase tracking-wider block">
              Active Pipeline Model
            </span>
            <span className="text-xs font-bold text-[#172820] block mt-0.5 truncate">
              {modelStatus?.model_name || "Balanced Random Forest"}
            </span>
            <span className="badge-soft-info text-[10px] py-0.5 mt-0.5 inline-block font-mono">
              v{modelStatus?.version || "1.0.0-synthetic"}
            </span>
          </div>

          <div className="p-3 bg-[#F6F8F6] rounded-xl border border-[#E3EAE5]">
            <span className="text-[11px] font-bold text-[#68776F] uppercase tracking-wider block">
              Clinical Status
            </span>
            <span className="text-xs font-bold text-[#C84040] block mt-0.5 truncate">
              NOT VALIDATED
            </span>
            <span className="text-[10px] text-[#68776F] block mt-1">
              Requires certified field PCR tags
            </span>
          </div>
        </div>

        {/* Expandable Class Distribution & Missing Data Table */}
        {showDataDetails && datasetReport && (
          <div className="pt-3 border-t border-[#E3EAE5] space-y-3">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div>
                <span className="text-xs font-bold text-[#172820] block mb-2">
                  Dataset Class Distribution (Target Labels)
                </span>
                <div className="space-y-1.5 text-xs">
                  {Object.entries(datasetReport.class_distribution || {}).map(([cls, count]: any) => (
                    <div
                      key={cls}
                      className="flex justify-between items-center py-1 px-2.5 rounded-lg bg-[#F6F8F6] border border-[#E3EAE5]"
                    >
                      <span className="font-mono font-semibold text-[#172820]">{cls}</span>
                      <span className="text-[#68776F] tabular-nums">
                        {count} rows ({((count / datasetReport.total_rows_loaded) * 100).toFixed(1)}%)
                      </span>
                    </div>
                  ))}
                </div>
              </div>

              <div>
                <span className="text-xs font-bold text-[#172820] block mb-2">
                  Data Quality & Imputation Audit
                </span>
                <div className="space-y-1.5 text-xs">
                  {Object.entries(datasetReport.missing_values_by_column || {}).map(([col, stats]: any) => (
                    <div
                      key={col}
                      className="flex justify-between items-center py-1 px-2.5 rounded-lg bg-[#F6F8F6] border border-[#E3EAE5]"
                    >
                      <span className="font-mono text-[#172820]">{col}</span>
                      <span className="text-amber-800 font-semibold tabular-nums">
                        {stats.missing_count} nulls ({stats.missing_pct}%) • Median Imputed
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Pond Selector */}
      <div className="flex items-center space-x-2 overflow-x-auto pb-1">
        <span className="text-xs font-bold text-[#68776F] uppercase tracking-wider shrink-0 mr-1">
          Select Pond:
        </span>
        {ponds.map((p) => {
          const isSelected = selectedPondId === p.id;
          return (
            <button
              key={p.id}
              onClick={() => setSelectedPondId(p.id)}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold shrink-0 transition-all ${
                isSelected
                  ? "bg-[#247653] text-white shadow-soft"
                  : "bg-white text-[#172820] border border-[#E3EAE5] hover:bg-[#EFF4F0]"
              }`}
            >
              {p.name} {p.status === "RED" && "⚠️"}
            </button>
          );
        })}
      </div>

      {/* Selected Pond Detailed Pathogen Breakdown */}
      {selectedPondRisk && (
        <div className="space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-1">
            <div className="flex items-center space-x-2">
              <h2 className="text-base font-bold text-[#172820]">
                Pathogen Risk Breakdown for {selectedPondRisk.pond_name} (DOC {selectedPondRisk.doc})
              </h2>
              {selectedPondRisk.data_provenance === "PERSISTED_OBSERVATIONS" ? (
                <span
                  className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                    selectedPondRisk.data_quality_status === "SUFFICIENT_DATA"
                      ? "badge-soft-success"
                      : selectedPondRisk.data_quality_status === "STALE_DATA"
                      ? "badge-soft-warning"
                      : "badge-soft-danger"
                  }`}
                >
                  {selectedPondRisk.data_quality_status}
                </span>
              ) : (
                <span className="badge-soft-warning text-[10px] py-0.5">
                  SIMULATED TELEMETRY
                </span>
              )}
            </div>
            <div className="flex flex-col sm:items-end text-xs text-[#68776F]">
              <span className="tabular-nums">
                DO {selectedPondRisk.live_metrics?.do?.toFixed ? selectedPondRisk.live_metrics.do.toFixed(2) : (selectedPondRisk.live_metrics?.do ?? "--")} mg/L • Temp {selectedPondRisk.live_metrics?.temperature?.toFixed ? selectedPondRisk.live_metrics.temperature.toFixed(1) : (selectedPondRisk.live_metrics?.temperature ?? "--")}°C • TAN {selectedPondRisk.live_metrics?.ammonia?.toFixed ? selectedPondRisk.live_metrics.ammonia.toFixed(2) : (selectedPondRisk.live_metrics?.ammonia ?? "--")} mg/L
                {selectedPondRisk.live_metrics?.estimated_nh3 != null && (
                  <span className="ml-1 text-[#247653] font-semibold">
                    • NH₃ {Number(selectedPondRisk.live_metrics.estimated_nh3).toFixed(4)} mg/L
                  </span>
                )}
              </span>
              {selectedPondRisk.latest_observation_timestamp && (
                <span className="text-[10px] text-[#68776F]">
                  Latest Observation: {new Date(selectedPondRisk.latest_observation_timestamp).toLocaleString()}
                </span>
              )}
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
            {(Array.isArray(selectedPondRisk.predictions) ? selectedPondRisk.predictions : []).map((pred: any, idx: number) => {
              const isUnknown = pred.risk_level === "UNKNOWN" || pred.is_assessed === false;
              const isHigh = pred.risk_level === "HIGH" || pred.risk_level === "CRITICAL";
              const isMed = pred.risk_level === "MEDIUM";

              return (
                <div
                  key={idx}
                  className={`soft-card p-5 flex flex-col justify-between transition-all ${
                    isUnknown
                      ? "border-slate-200 bg-slate-50/60"
                      : isHigh
                      ? "border-[#C84040]/40 ring-2 ring-red-100"
                      : isMed
                      ? "border-amber-300 ring-1 ring-amber-100"
                      : "border-[#E3EAE5]"
                  }`}
                >
                  <div className="space-y-3">
                    <div className="flex items-center justify-between">
                      <span className="text-sm font-bold text-[#172820]">
                        {pred.disease_name}
                      </span>
                      <span
                        className={`text-xs font-bold tabular-nums ${
                          isUnknown
                            ? "px-2 py-0.5 rounded-full bg-slate-200 text-slate-700 border border-slate-300"
                            : isHigh
                            ? "badge-soft-danger"
                            : isMed
                            ? "badge-soft-warning"
                            : "badge-soft-success"
                        }`}
                      >
                        {isUnknown ? "UNKNOWN (UNASSESSED)" : `${pred.risk_level} (${pred.risk_score}%)`}
                      </span>
                    </div>

                    <div className="flex items-center justify-between text-[11px] text-[#68776F]">
                      <span className="font-mono">Pathogen: {pred.pathogen}</span>
                      {pred.is_simulated ? (
                        <span className="badge-soft-warning text-[10px] py-0.5">
                          SIMULATED RISK
                        </span>
                      ) : pred.data_quality_status === "SUFFICIENT_DATA" ? (
                        <span className="badge-soft-success text-[10px] py-0.5">
                          GENUINE TELEMETRY
                        </span>
                      ) : pred.data_quality_status === "STALE_DATA" ? (
                        <span className="badge-soft-warning text-[10px] py-0.5">
                          STALE TELEMETRY
                        </span>
                      ) : (
                        <span className="badge-soft-danger text-[10px] py-0.5">
                          INSUFFICIENT DATA
                        </span>
                      )}
                    </div>

                    {/* Progress Bar */}
                    <div className="w-full bg-[#EFF4F0] rounded-full h-2 overflow-hidden">
                      {isUnknown ? (
                        <div className="h-2 rounded-full bg-slate-200 w-full" />
                      ) : (
                        <div
                          className={`h-2 rounded-full transition-all duration-500 ${
                            isHigh
                              ? "bg-[#C84040]"
                              : isMed
                              ? "bg-amber-500"
                              : "bg-[#21845A]"
                          }`}
                          style={{ width: `${pred.risk_score}%` }}
                        />
                      )}
                    </div>

                    {/* Sensor Diagnostics Callouts when Telemetry is Incomplete or Invalid */}
                    {isUnknown && pred.missing_parameters && pred.missing_parameters.length > 0 && (
                      <div className="p-2 rounded-lg bg-amber-50 border border-amber-200 text-amber-900 text-[11px] space-y-0.5">
                        <span className="font-bold block">Missing Required Sensors:</span>
                        <span>{pred.missing_parameters.join(", ")}</span>
                      </div>
                    )}
                    {isUnknown && pred.invalid_parameters && pred.invalid_parameters.length > 0 && (
                      <div className="p-2 rounded-lg bg-red-50 border border-red-200 text-red-900 text-[11px] space-y-0.5">
                        <span className="font-bold block">Invalid Sensor Readings:</span>
                        <span>{pred.invalid_parameters.join(", ")}</span>
                      </div>
                    )}

                    {/* Contributing Environmental Stressors */}
                    <div className="space-y-1.5 pt-2 border-t border-[#E3EAE5]">
                      <span className="text-[11px] font-bold uppercase tracking-wider text-[#68776F] block">
                        {isUnknown ? "Diagnostics & Reason" : "Contributing Stress Factors"}
                      </span>
                      <ul className="space-y-1 text-xs text-[#172820]">
                        {pred.explanations?.map((exp: string, eIdx: number) => (
                          <li key={eIdx} className="flex items-start space-x-1.5">
                            <span className={isUnknown ? "text-slate-400 font-bold" : "text-[#247653] font-bold"}>•</span>
                            <span className="text-[11px] leading-snug">{exp}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  </div>

                  {/* Recommendations */}
                  <div className="mt-4 pt-3 border-t border-[#E3EAE5] space-y-1 bg-[#F6F8F6] p-3 rounded-xl">
                    <span className="text-[10px] font-bold text-[#68776F] uppercase tracking-wider block">
                      Recommended Preventive Protocol
                    </span>
                    <ul className="text-xs text-[#172820] space-y-1">
                      {pred.recommendations?.map((rec: string, rIdx: number) => (
                        <li key={rIdx} className="text-[11px] leading-snug flex items-center space-x-1.5">
                          <CheckCircle className="h-3 w-3 text-[#21845A] shrink-0" />
                          <span>{rec}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Interactive Trained ML Model & Risk Engine Simulator */}
      <div className="soft-card p-6 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between pb-3 border-b border-[#E3EAE5] gap-2">
          <div className="flex items-center space-x-3">
            <div className="p-2 rounded-xl bg-[#E3F3E9] text-[#247653]">
              <SlidersHorizontal className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-[#172820]">
                Interactive ML Pipeline & Stressor Simulation
              </h2>
              <p className="text-xs text-[#68776F]">
                Simulate how real-time water quality stress parameters trigger the multi-pathogen ML pipeline
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={() => setUsePondTelemetry(!usePondTelemetry)}
              className={`px-2.5 py-1 rounded-lg text-[11px] font-bold border transition-all ${
                usePondTelemetry
                  ? "bg-[#247653] text-white border-[#247653]"
                  : "bg-[#F6F8F6] text-[#172820] border-[#E3EAE5]"
              }`}
            >
              {usePondTelemetry ? `USING POND #${selectedPondId} TELEMETRY` : "MANUAL / SIMULATED SENSORS"}
            </button>
            <span className="badge-soft-warning text-xs font-mono font-semibold">
              SYNTHETIC-DATA-TRAINED • EXPERIMENTAL
            </span>
            <span className="badge-soft-info text-xs font-mono font-semibold">
              {simResult?.evaluation_type || "MACHINE_LEARNING_PIPELINE"}
            </span>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-[#EEF2EF]">
          <span className="text-[11px] font-bold uppercase tracking-wider text-[#68776F]">
            Quick Environmental Presets:
          </span>
          <div className="flex flex-wrap gap-1.5">
            {[
              { label: "Optimal (DO 6.2 • 29.0°C)", doVal: 6.2, t: 29.0, ph: 8.0, sal: 20, amm: 0.03, mort: 0, feed: "NORMAL" },
              { label: "Severe Hypoxia (DO 2.8)", doVal: 2.8, t: 30.5, ph: 7.7, sal: 21, amm: 0.08, mort: 14, feed: "REDUCED" },
              { label: "Ammonia Surge (TAN 0.28)", doVal: 4.8, t: 31.0, ph: 8.5, sal: 18, amm: 0.28, mort: 22, feed: "ABNORMAL" },
              { label: "WSSV Thermal Stress (24.5°C)", doVal: 3.4, t: 24.5, ph: 7.9, sal: 16, amm: 0.14, mort: 26, feed: "REDUCED" },
            ].map((p) => (
              <button
                key={p.label}
                type="button"
                onClick={() => {
                  setUsePondTelemetry(false);
                  setSimDO(p.doVal);
                  setSimTemp(p.t);
                  setSimPH(p.ph);
                  setSimSalinity(p.sal);
                  setSimAmmonia(p.amm);
                  setSimMortality(p.mort);
                  setSimFeedResp(p.feed);
                }}
                className="px-2.5 py-1 rounded-lg text-[11px] font-semibold bg-[#F6F8F6] hover:bg-[#E3F3E9] border border-[#E3EAE5] text-[#172820] transition-colors"
              >
                {p.label}
              </button>
            ))}
          </div>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          {/* Controls */}
          <div className="space-y-4">
            {/* DO Slider */}
            <div>
              <div className="flex justify-between text-xs font-bold mb-1">
                <span className="text-[#172820]">Dissolved Oxygen (DO):</span>
                <span className="text-[#247653] font-mono tabular-nums">{simDO.toFixed(1)} mg/L</span>
              </div>
              <input
                type="range"
                min="2.0"
                max="8.0"
                step="0.1"
                value={simDO}
                disabled={usePondTelemetry}
                onChange={(e) => setSimDO(parseFloat(e.target.value))}
                className="w-full accent-[#247653]"
              />
              <span className="text-[10px] text-[#68776F]">
                &lt; 4.5 mg/L triggers actuator lockout; &lt; 3.2 mg/L triggers AI feed stop advisory
              </span>
            </div>

            {/* Temperature Slider */}
            <div>
              <div className="flex justify-between text-xs font-bold mb-1">
                <span className="text-[#172820]">Water Temperature:</span>
                <span className="text-[#168B91] font-mono tabular-nums">{simTemp.toFixed(1)} °C</span>
              </div>
              <input
                type="range"
                min="22.0"
                max="36.0"
                step="0.5"
                value={simTemp}
                disabled={usePondTelemetry}
                onChange={(e) => setSimTemp(parseFloat(e.target.value))}
                className="w-full accent-[#168B91]"
              />
              <span className="text-[10px] text-[#68776F]">&lt; 26.5°C triggers WSSV; &gt; 31.5°C accelerates Vibrio</span>
            </div>

            {/* pH and Salinity Sliders */}
            <div className="grid grid-cols-2 gap-3">
              <div>
                <div className="flex justify-between text-xs font-bold mb-1">
                  <span className="text-[#172820]">Pond pH:</span>
                  <span className="text-[#247653] font-mono tabular-nums">{simPH.toFixed(1)}</span>
                </div>
                <input
                  type="range"
                  min="6.8"
                  max="9.2"
                  step="0.1"
                  value={simPH}
                  disabled={usePondTelemetry}
                  onChange={(e) => setSimPH(parseFloat(e.target.value))}
                  className="w-full accent-[#247653]"
                />
              </div>
              <div>
                <div className="flex justify-between text-xs font-bold mb-1">
                  <span className="text-[#172820]">Salinity:</span>
                  <span className="text-[#168B91] font-mono tabular-nums">{simSalinity.toFixed(0)} ppt</span>
                </div>
                <input
                  type="range"
                  min="5"
                  max="35"
                  step="1"
                  value={simSalinity}
                  disabled={usePondTelemetry}
                  onChange={(e) => setSimSalinity(parseFloat(e.target.value))}
                  className="w-full accent-[#168B91]"
                />
              </div>
            </div>

            {/* Ammonia Slider */}
            <div>
              <div className="flex justify-between text-xs font-bold mb-1">
                <span className="text-[#172820]">Total Ammonia Nitrogen (TAN):</span>
                <span className="text-[#C84040] font-mono tabular-nums">{simAmmonia.toFixed(2)} mg/L</span>
              </div>
              <input
                type="range"
                min="0.01"
                max="0.40"
                step="0.01"
                value={simAmmonia}
                onChange={(e) => setSimAmmonia(parseFloat(e.target.value))}
                className="w-full accent-[#C84040]"
              />
              <div className="flex items-center justify-between text-[10px] mt-1 text-[#68776F]">
                <span>Sub-lethal toxicity threshold &gt; 0.10 mg/L</span>
                {simResult?.input_summary?.unionized_nh3_mg_l != null ? (
                  <span className="font-mono font-bold text-[#172820]">
                    Toxic NH3-N:{" "}
                    <span className={
                      simResult.input_summary.unionized_nh3_mg_l > 0.05
                        ? "text-[#C84040]"
                        : simResult.input_summary.unionized_nh3_mg_l > 0.025
                        ? "text-amber-600"
                        : "text-[#247653]"
                    }>
                      {simResult.input_summary.unionized_nh3_mg_l.toFixed(4)} mg/L
                    </span>
                  </span>
                ) : (
                  <span className="font-mono text-[9px] text-[#68776F] italic">
                    {simResult?.input_summary?.ammonia_speciation?.validation_error || "NH3 unavailable"}
                  </span>
                )}
              </div>
            </div>

            {/* Mortality Count Slider */}
            <div>
              <div className="flex justify-between text-xs font-bold mb-1">
                <span className="text-[#172820]">24h Observed Mortality Count:</span>
                <span className="text-[#C84040] font-mono tabular-nums">{simMortality} dead shrimp</span>
              </div>
              <input
                type="range"
                min="0"
                max="80"
                step="1"
                value={simMortality}
                onChange={(e) => setSimMortality(parseInt(e.target.value))}
                className="w-full accent-[#C84040]"
              />
            </div>

            {/* Feeding Response Selector */}
            <div>
              <label className="block text-xs font-bold text-[#172820] mb-1.5 uppercase tracking-wide">
                Observed Feeding Response
              </label>
              <div className="grid grid-cols-3 gap-2">
                {["NORMAL", "REDUCED", "ABNORMAL"].map((resp) => (
                  <button
                    key={resp}
                    onClick={() => setSimFeedResp(resp)}
                    className={`py-1.5 text-xs font-semibold rounded-lg border transition-all ${
                      simFeedResp === resp
                        ? "bg-[#247653] text-white border-[#247653] shadow-soft"
                        : "bg-[#F6F8F6] text-[#172820] border-[#E3EAE5] hover:bg-[#EFF4F0]"
                    }`}
                  >
                    {resp}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* Live Calculated Output */}
          {simResult && (
            <div className="bg-[#F6F8F6] rounded-xl p-5 border border-[#E3EAE5] flex flex-col justify-between space-y-4">
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <div>
                    <span className="text-xs font-bold text-[#68776F] uppercase tracking-wider block">
                      ML Predicted Condition
                    </span>
                    <h3 className="text-xl font-bold text-[#172820]">
                      {simResult.top_predicted_condition}
                    </h3>
                  </div>
                  <div className="text-right">
                    <span className="text-3xl font-extrabold text-[#172820] tabular-nums">
                      {simResult.risk_category === "UNKNOWN" || simResult.is_assessed === false ? "N/A" : `${simResult.confidence_score}%`}
                    </span>
                    <span className="text-xs text-[#68776F] block">
                      {simResult.risk_category === "UNKNOWN" || simResult.is_assessed === false ? "Assessment Status" : "Confidence Score"}
                    </span>
                  </div>
                </div>

                <div
                  className={`p-2 rounded-xl border text-center font-bold text-xs uppercase tracking-wider ${
                    simResult.risk_category === "UNKNOWN" || simResult.is_assessed === false
                      ? "bg-slate-200 text-slate-700 border-slate-300 block"
                      : simResult.risk_category === "HIGH" || simResult.risk_category === "CRITICAL"
                      ? "badge-soft-danger block"
                      : simResult.risk_category === "MEDIUM"
                      ? "badge-soft-warning block"
                      : "badge-soft-success block"
                  }`}
                >
                  {simResult.risk_category === "UNKNOWN" || simResult.is_assessed === false
                    ? "CLASSIFICATION: UNASSESSED (INSUFFICIENT TELEMETRY)"
                    : `CLASSIFICATION: ${simResult.risk_category} RISK LEVEL`}
                </div>

                {/* Pathogen Probability Distribution */}
                {simResult.pathogen_probability_distribution && (
                  <div className="space-y-1.5 pt-1">
                    <span className="text-[11px] font-bold text-[#172820] block">
                      Multi-Class Probability Distribution:
                    </span>
                    <div className="space-y-1">
                      {Object.entries(simResult.pathogen_probability_distribution).map(([pat, prob]: any) => (
                        <div key={pat} className="flex items-center text-xs">
                          <span className="w-28 text-[#68776F] font-mono text-[11px] truncate">{pat}:</span>
                          <div className="flex-1 bg-[#EFF4F0] rounded-full h-1.5 overflow-hidden mx-2">
                            <div
                              className="bg-[#247653] h-1.5 rounded-full"
                              style={{ width: `${prob * 100}%` }}
                            />
                          </div>
                          <span className="text-[11px] font-mono font-semibold text-[#172820] w-12 text-right tabular-nums">
                            {(prob * 100).toFixed(1)}%
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Contributing Stressors */}
                <div className="space-y-1 pt-2 border-t border-[#E3EAE5]">
                  <span className="text-[11px] font-bold text-[#172820] block">
                    Contributing Factors:
                  </span>
                  <ul className="space-y-1 text-xs text-[#68776F]">
                    {simResult.contributing_stressors?.map((st: string, idx: number) => (
                      <li key={idx} className="flex items-start space-x-1.5 text-[11px]">
                        <span className="text-[#247653] font-bold">•</span>
                        <span>{st}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              </div>

              <div className="pt-2 border-t border-[#E3EAE5] text-[10px] text-[#68776F] flex items-center justify-between">
                <span>Model: {simResult.model_id}</span>
                <span className="font-mono text-amber-700 font-semibold">{simResult.validation_status}</span>
              </div>
            </div>
          )}
        </div>
      </div>
      {/* Footer loading indicator */}
      {loading && (
        <div className="text-center py-2 text-xs text-[#68776F] flex items-center justify-center space-x-1">
          <FlaskConical className="h-3.5 w-3.5 animate-pulse text-[#247653]" />
          <span>Synchronizing pathogen registry...</span>
        </div>
      )}
    </div>
  );
};
