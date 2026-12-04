import React, { useState, useEffect } from "react";
import { api } from "../services/api";
import {
  Camera,
  Upload,
  Info,
  Crosshair,
  Loader2,
  ShieldAlert,
  Microscope,
  AlertTriangle,
  Cpu,
  CheckCircle2,
} from "lucide-react";

const CLASS_DISPLAY: Record<string, { label: string; color: string }> = {
  HEALTHY: { label: "HEALTHY", color: "bg-emerald-600" },
  WSSV: { label: "WSSV (White Spot)", color: "bg-red-600" },
  BLACK_GILL: { label: "BLACK GILL", color: "bg-amber-700" },
  YELLOW_HEAD_DISEASE: { label: "YELLOW HEAD (YHD)", color: "bg-yellow-600" },
  BLACK_GILL_AND_WSSV: { label: "BLACK GILL + WSSV", color: "bg-rose-800" },
};

export const ComputerVision: React.FC = () => {
  const [activeTab, setActiveTab] = useState<"pathology" | "checktray">("pathology");

  // Mode A: Real Phase 4D.5.2 ResNet-18 Disease Pathology State
  const [modelStatus, setModelStatus] = useState<any>(null);
  const [diseaseSamples, setDiseaseSamples] = useState<any[]>([]);
  const [activeSpecimenId, setActiveSpecimenId] = useState<string | null>(null);
  const [uploadedDiseaseFile, setUploadedDiseaseFile] = useState<File | null>(null);
  const [cvDiseaseResult, setCvDiseaseResult] = useState<any>(null);
  const [classifying, setClassifying] = useState<boolean>(false);
  const [cvError, setCvError] = useState<string | null>(null);
  const [confidenceThreshold, setConfidenceThreshold] = useState<number>(0.6);

  // Check-Tray OpenCV Preview State (Existing)
  const [samples, setSamples] = useState<any[]>([]);
  const [activeSample, setActiveSample] = useState<any>(null);
  const [analyzing, setAnalyzing] = useState<boolean>(false);
  const [analysisResult, setAnalysisResult] = useState<any>(null);
  const [uploadedFile, setUploadedFile] = useState<File | null>(null);

  useEffect(() => {
    const init = async () => {
      try {
        const [mStatus, dSamples, traySamples] = await Promise.allSettled([
          api.getCVDiseaseModelStatus(),
          api.getCVDiseaseSamples(),
          api.getCVSamples(),
        ]);

        if (mStatus.status === "fulfilled") {
          setModelStatus(mStatus.value);
        } else {
          setCvError("Unable to load Phase 4D.5.2 model status from backend.");
        }
        if (dSamples.status === "fulfilled" && Array.isArray(dSamples.value)) {
          setDiseaseSamples(dSamples.value);
          if (dSamples.value.length > 0) {
            const first = dSamples.value[0];
            await classifyValidationSample(first.sample_id, 0.6);
          }
        } else {
          setCvError("Curated validation specimens unavailable (check backend connection or session permissions).");
        }
        if (traySamples.status === "fulfilled" && Array.isArray(traySamples.value)) {
          setSamples(traySamples.value);
          if (traySamples.value.length > 0) {
            handleSelectSample(traySamples.value[0]);
          }
        }
      } catch (e) {
        console.warn("CV initialization warning", e);
      }
    };
    init();
  }, []);

  const classifyValidationSample = async (sampleId: string, threshold = confidenceThreshold) => {
    setActiveSpecimenId(sampleId);
    setUploadedDiseaseFile(null);
    setClassifying(true);
    setCvError(null);
    const fd = new FormData();
    fd.append("sample_id", sampleId);
    fd.append("confidence_threshold", threshold.toString());
    fd.append("include_gradcam", "true");
    try {
      const res = await api.classifyCVDisease(fd);
      setCvDiseaseResult(res);
    } catch (err: any) {
      setCvError(err?.details?.detail || "Classification failed");
    } finally {
      setClassifying(false);
    }
  };

  const handleDiseaseUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files[0]) {
      const file = e.target.files[0];
      setUploadedDiseaseFile(file);
      setActiveSpecimenId(null);
      setClassifying(true);
      setCvError(null);
      const fd = new FormData();
      fd.append("file", file);
      fd.append("confidence_threshold", confidenceThreshold.toString());
      fd.append("include_gradcam", "true");
      try {
        const res = await api.classifyCVDisease(fd);
        setCvDiseaseResult(res);
      } catch (err: any) {
        setCvError(err?.details?.detail || "Uploaded image classification failed");
      } finally {
        setClassifying(false);
      }
    }
  };

  const handleSelectSample = async (s: any) => {
    setActiveSample(s);
    setUploadedFile(null);
    setAnalyzing(true);
    try {
      const res = await api.analyzeCV();
      const metrics = s?.metrics;
      setAnalysisResult({
        ...res,
        shrimp_count: metrics?.shrimp_count ?? res?.shrimp_count ?? "--",
        uneaten_feed_pellets: metrics?.uneaten_pellets ?? res?.uneaten_feed_pellets ?? "--",
        activity_level: metrics?.activity ?? res?.activity_level ?? "UNKNOWN",
        dead_shrimp_count: metrics?.dead_count ?? res?.dead_shrimp_count ?? 0,
        tray_consumption_pct: metrics?.tray_consumption ? parseInt(metrics.tray_consumption, 10) : (res?.tray_consumption_pct ?? 0),
        observation_summary: s?.description ?? res?.observation_summary,
      });
    } catch (e) {
      console.warn("Analysis failed", e);
    } finally {
      setAnalyzing(false);
    }
  };

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files[0]) {
      const file = e.target.files[0];
      setUploadedFile(file);
      setAnalyzing(true);
      const formData = new FormData();
      formData.append("file", file);
      try {
        const res = await api.analyzeCV(formData);
        setAnalysisResult(res);
      } catch (err) {
        console.warn("Upload analysis error", err);
      } finally {
        setAnalyzing(false);
      }
    }
  };

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <div className="flex items-center space-x-2">
            <span className="p-1.5 rounded-lg bg-[#E3F3E9] text-[#247653]">
              <Camera className="h-5 w-5" />
            </span>
            <h1 className="text-2xl font-bold text-[#172820] tracking-tight">
              Computer Vision & Disease Pathology Inspection
            </h1>
          </div>
          <p className="text-sm text-[#68776F] mt-1">
            Phase 4D.5.2 Trained ResNet-18 Specimen Classifier & OpenCV Check-Tray Frame Heuristic Preview
          </p>
        </div>

        <div className="flex items-center gap-2">
          {activeTab === "pathology" ? (
            <>
              {uploadedDiseaseFile && (
                <button
                  type="button"
                  onClick={() => {
                    setUploadedDiseaseFile(null);
                    if (diseaseSamples.length > 0) {
                      void classifyValidationSample(diseaseSamples[0].sample_id);
                    } else {
                      setCvDiseaseResult(null);
                    }
                  }}
                  className="btn-secondary text-xs py-2 px-3"
                >
                  Clear Upload ({uploadedDiseaseFile.name.slice(0, 16)})
                </button>
              )}
              <label className="btn-primary text-xs flex items-center space-x-2 py-2 px-3.5 cursor-pointer">
                <Upload className="h-4 w-4" />
                <span>Upload Shrimp Specimen Image</span>
                <input
                  type="file"
                  accept="image/*"
                  onChange={handleDiseaseUpload}
                  className="hidden"
                />
              </label>
            </>
          ) : (
            <label className="btn-primary text-xs flex items-center space-x-2 py-2 px-3.5 cursor-pointer">
              <Upload className="h-4 w-4" />
              <span>Upload Check-Tray Frame</span>
              <input
                type="file"
                accept="image/*"
                onChange={handleFileUpload}
                className="hidden"
              />
            </label>
          )}
        </div>
      </div>

      {/* Mode Switcher */}
      <div className="flex flex-wrap gap-2 border-b border-[#E3EAE5] pb-3">
        <button
          onClick={() => setActiveTab("pathology")}
          className={`px-4 py-2 rounded-xl text-xs font-bold flex items-center space-x-2 transition-all ${
            activeTab === "pathology"
              ? "bg-[#247653] text-white shadow-soft"
              : "bg-white text-[#172820] border border-[#E3EAE5] hover:bg-[#EFF4F0]"
          }`}
        >
          <Microscope className="h-4 w-4" />
          <span>Mode A: Trained ResNet-18 Disease Pathology (5-Class)</span>
        </button>

        <button
          onClick={() => setActiveTab("checktray")}
          className={`px-4 py-2 rounded-xl text-xs font-bold flex items-center space-x-2 transition-all ${
            activeTab === "checktray"
              ? "bg-[#247653] text-white shadow-soft"
              : "bg-white text-[#172820] border border-[#E3EAE5] hover:bg-[#EFF4F0]"
          }`}
        >
          <Crosshair className="h-4 w-4" />
          <span>Check-Tray Optical Contour Preview (OpenCV)</span>
        </button>
      </div>

      {activeTab === "pathology" ? (
        <div className="space-y-6">
          {/* Governance & Model Benchmark Card */}
          <div className="p-4 rounded-xl bg-amber-50/80 border border-amber-200 text-amber-950 text-xs space-y-2.5 shadow-soft">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center space-x-2 font-bold">
                <ShieldAlert className="h-4 w-4 text-amber-700 shrink-0" />
                <span>EXPERIMENTAL RESEARCH PROTOTYPE — NON-CLINICAL / PRODUCTION BLOCKED</span>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {(modelStatus?.governance_classifications || [
                  "RESEARCH_PROTOTYPE",
                  "NON_CLINICAL",
                  "TARGET_SPECIES_UNVALIDATED",
                  "PRODUCTION_DEPLOYMENT_BLOCKED",
                ]).map((tag: string) => (
                  <span key={tag} className="px-2 py-0.5 rounded-full bg-amber-200/80 text-amber-950 font-mono text-[10px] font-bold">
                    {tag}
                  </span>
                ))}
              </div>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 pt-1 text-[11px]">
              <div className="bg-white/80 rounded-lg p-2.5 border border-amber-200/70">
                <span className="text-[#68776F] block font-semibold">Frozen Model Bundle</span>
                <span className="font-mono font-bold text-[#172820]">
                  {modelStatus?.architecture || "resnet18"} ({modelStatus?.model_version || "0.1.0-research"})
                </span>
              </div>
              <div className="bg-white/80 rounded-lg p-2.5 border border-amber-200/70">
                <span className="text-[#68776F] block font-semibold">Validation Benchmark (n=325)</span>
                <span className="font-mono font-bold text-[#247653]">
                  Acc {modelStatus?.validation_metrics?.accuracy != null ? `${(modelStatus.validation_metrics.accuracy * 100).toFixed(2)}%` : "82.15%"} • Macro F1 {modelStatus?.validation_metrics?.macro_f1 ?? "0.7712"}
                </span>
              </div>
              <div className="bg-white/80 rounded-lg p-2.5 border border-amber-200/70">
                <span className="text-[#68776F] block font-semibold">Independent Test (Evaluated Once)</span>
                <span className="font-mono font-bold text-[#168B91]">
                  Acc {modelStatus?.independent_test_metrics?.accuracy != null ? `${(modelStatus.independent_test_metrics.accuracy * 100).toFixed(2)}%` : "81.54%"} • Macro F1 {modelStatus?.independent_test_metrics?.macro_f1 ?? "0.7655"}
                </span>
              </div>
              <div className="bg-white/80 rounded-lg p-2.5 border border-amber-200/70">
                <span className="text-[#68776F] block font-semibold">Target Species / Lab Confirmation</span>
                <span className="font-mono font-bold text-[#C84040]">
                  0 L. vannamei • 0 PCR Labs
                </span>
              </div>
            </div>
          </div>

          {/* Curated Validation Specimens Selector */}
          <div className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-bold text-[#68776F] uppercase tracking-wider">
                Curated Genuine Validation Specimens (Click to Run Live ResNet-18 Inference):
              </span>
              <div className="flex items-center space-x-2 text-xs">
                <span className="text-[#68776F] font-semibold">Abstention Threshold:</span>
                <select
                  value={confidenceThreshold}
                  onChange={(e) => {
                    const t = parseFloat(e.target.value);
                    setConfidenceThreshold(t);
                    if (activeSpecimenId) classifyValidationSample(activeSpecimenId, t);
                  }}
                  className="soft-input py-1 px-2 text-xs font-mono"
                >
                  <option value={0.45}>0.45 (Permissive)</option>
                  <option value={0.6}>0.60 (Default Research)</option>
                  <option value={0.75}>0.75 (Strict Abstention)</option>
                </select>
              </div>
            </div>

            {diseaseSamples.length === 0 ? (
              <div className="p-4 rounded-xl bg-[#F6F8F6] border border-[#E3EAE5] text-xs text-[#68776F]">
                No validation specimens loaded. Upload a shrimp photo above or verify backend dataset availability.
              </div>
            ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
              {diseaseSamples.map((s) => {
                const isSelected = activeSpecimenId === s.sample_id && !uploadedDiseaseFile;
                return (
                  <button
                    key={s.sample_id}
                    onClick={() => classifyValidationSample(s.sample_id)}
                    className={`p-3 rounded-xl border text-left transition-all ${
                      isSelected
                        ? "bg-[#E3F3E9]/70 border-[#247653] ring-1 ring-[#247653] shadow-soft"
                        : "bg-white border-[#E3EAE5] hover:bg-[#F6F8F6]"
                    }`}
                  >
                    <div className="flex items-center justify-between text-[11px] font-bold mb-1">
                      <span className="font-mono text-[#172820]">{s.sample_id}</span>
                      <span className="text-[9px] px-1.5 py-0.5 rounded bg-[#EFF4F0] text-[#247653] font-mono">
                        VAL
                      </span>
                    </div>
                    <p className="text-xs font-bold text-[#247653] truncate">
                      {s.true_source_label.replace(/_/g, " ")}
                    </p>
                    <p className="text-[10px] text-[#68776F] truncate mt-0.5">
                      {s.source_dataset_id}
                    </p>
                  </button>
                );
              })}
            </div>
            )}
          </div>

          {cvError && (
            <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-red-900 text-xs font-semibold">
              {cvError}
            </div>
          )}

          {/* Main Classification & Grad-CAM Grid */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            {/* Left: Specimen Image & Grad-CAM Visual */}
            <div className="lg:col-span-7 soft-card p-5 space-y-4">
              <div className="flex items-center justify-between pb-3 border-b border-[#E3EAE5]">
                <div className="flex items-center space-x-2">
                  <Cpu className="h-4 w-4 text-[#247653]" />
                  <h2 className="text-sm font-bold text-[#172820]">
                    Preprocessed Input (224×224 Letterbox) & Grad-CAM Explainability
                  </h2>
                </div>
                {cvDiseaseResult?.inference_latency_ms != null && (
                  <span className="text-xs font-mono text-[#68776F] tabular-nums">
                    CPU Latency: {cvDiseaseResult.inference_latency_ms} ms
                  </span>
                )}
              </div>

              {classifying ? (
                <div className="h-72 flex flex-col items-center justify-center text-xs text-[#68776F] space-y-2">
                  <Loader2 className="h-6 w-6 animate-spin text-[#247653]" />
                  <span>Executing verified ResNet-18 safetensors inference & Grad-CAM...</span>
                </div>
              ) : cvDiseaseResult ? (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <div className="space-y-2">
                    <span className="text-[11px] font-bold text-[#68776F] block uppercase">
                      Model Input ({cvDiseaseResult.filename})
                    </span>
                    <div className="aspect-square rounded-xl overflow-hidden border border-[#E3EAE5] bg-[#11241C] flex items-center justify-center">
                      {cvDiseaseResult.input_preview_data_uri ? (
                        <img
                          src={cvDiseaseResult.input_preview_data_uri}
                          alt="Preprocessed shrimp specimen"
                          className="w-full h-full object-contain"
                        />
                      ) : (
                        <span className="text-xs text-slate-300 px-4 text-center">
                          {cvDiseaseResult.uncertainty_status}
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="text-[11px] font-bold text-[#68776F] uppercase">
                        Grad-CAM Saliency (Layer4)
                      </span>
                      {cvDiseaseResult.border_attention_fraction != null && (
                        <span
                          className={`text-[10px] font-mono font-bold px-1.5 py-0.5 rounded ${
                            cvDiseaseResult.border_attention_fraction >= 0.4
                              ? "bg-amber-100 text-amber-900"
                              : "bg-emerald-100 text-emerald-900"
                          }`}
                        >
                          BorderAttn: {cvDiseaseResult.border_attention_fraction.toFixed(2)}
                        </span>
                      )}
                    </div>
                    <div className="aspect-square rounded-xl overflow-hidden border border-[#E3EAE5] bg-[#11241C] flex items-center justify-center">
                      {cvDiseaseResult.gradcam_overlay_data_uri ? (
                        <img
                          src={cvDiseaseResult.gradcam_overlay_data_uri}
                          alt="Grad-CAM visual attention heatmap"
                          className="w-full h-full object-contain"
                        />
                      ) : (
                        <span className="text-xs text-slate-300 px-4 text-center">
                          Grad-CAM unavailable for abstained/unsupported input
                        </span>
                      )}
                    </div>
                  </div>
                </div>
              ) : null}

              {cvDiseaseResult?.border_attention_warning && (
                <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 text-xs flex items-start space-x-2">
                  <AlertTriangle className="h-4 w-4 text-amber-700 shrink-0 mt-0.5" />
                  <span>{cvDiseaseResult.border_attention_warning}</span>
                </div>
              )}

              {cvDiseaseResult?.source_sample_meta && (
                <div className="p-3 rounded-xl bg-[#F6F8F6] border border-[#E3EAE5] text-[11px] text-[#172820] flex flex-wrap justify-between gap-2">
                  <span>
                    <strong>Dataset Provenance:</strong> {cvDiseaseResult.source_sample_meta.source_dataset_id} ({cvDiseaseResult.source_sample_meta.species_normalized})
                  </span>
                  <span className="font-mono">
                    Source Label: <strong>{cvDiseaseResult.source_sample_meta.true_source_label}</strong>
                  </span>
                </div>
              )}
            </div>

            {/* Right: 5-Class Probabilities & Uncertainty */}
            <div className="lg:col-span-5 soft-card p-5 space-y-4">
              <h3 className="text-sm font-bold text-[#172820] pb-2 border-b border-[#E3EAE5]">
                ResNet-18 Experimental Prediction & Uncertainty
              </h3>

              {cvDiseaseResult ? (
                <div className="space-y-4">
                  <div className="p-4 rounded-xl bg-[#F6F8F6] border border-[#E3EAE5] space-y-2">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <span className="text-[11px] font-bold uppercase text-[#68776F] block">
                          Predicted Visual Category
                        </span>
                        <span className="text-xl font-extrabold text-[#172820]">
                          {cvDiseaseResult.abstained
                            ? "ABSTAINED / UNCERTAIN"
                            : cvDiseaseResult.predicted_class}
                        </span>
                      </div>
                      <div className="text-right">
                        <span className="text-2xl font-extrabold text-[#247653] tabular-nums">
                          {cvDiseaseResult.max_confidence != null
                            ? `${(cvDiseaseResult.max_confidence * 100).toFixed(1)}%`
                            : "--"}
                        </span>
                        <span className="text-[10px] text-[#68776F] block">
                          Uncalibrated Score
                        </span>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-2 pt-1 text-[11px]">
                      <span
                        className={`px-2 py-0.5 rounded-full font-bold ${
                          cvDiseaseResult.abstained
                            ? "badge-soft-warning"
                            : "badge-soft-success"
                        }`}
                      >
                        {cvDiseaseResult.uncertainty_status}
                      </span>
                      <span className="font-mono text-[#68776F]">
                        Entropy: {cvDiseaseResult.normalized_entropy ?? "--"}
                      </span>
                    </div>
                  </div>

                  {/* 5-Class Distribution Bars */}
                  <div className="space-y-2">
                    <span className="text-xs font-bold text-[#172820] block">
                      5-Class Softmax Scores (Uncalibrated):
                    </span>
                    {Object.keys(CLASS_DISPLAY).map((cls) => {
                      const score = cvDiseaseResult.class_probabilities?.[cls] ?? 0;
                      const meta = CLASS_DISPLAY[cls];
                      return (
                        <div key={cls} className="space-y-1">
                          <div className="flex justify-between text-[11px]">
                            <span className="font-mono font-semibold text-[#172820]">{meta.label}</span>
                            <span className="font-mono font-bold text-[#172820] tabular-nums">
                              {(score * 100).toFixed(1)}%
                            </span>
                          </div>
                          <div className="w-full h-2 bg-[#EFF4F0] rounded-full overflow-hidden">
                            <div
                              className={`h-2 rounded-full ${meta.color}`}
                              style={{ width: `${Math.min(100, score * 100)}%` }}
                            />
                          </div>
                        </div>
                      );
                    })}
                  </div>

                  {/* Limitations & Integrity */}
                  <div className="p-3.5 rounded-xl bg-[#EFF4F0] border border-[#E3EAE5] space-y-1.5 text-[11px]">
                    <div className="flex items-center space-x-1.5 font-bold text-[#247653]">
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      <span>Scientific Limitations & Verification Protocol</span>
                    </div>
                    <ul className="space-y-1 text-[#68776F] list-disc pl-4">
                      {(cvDiseaseResult.research_limitations || []).slice(0, 3).map((lim: string, i: number) => (
                        <li key={i}>{lim}</li>
                      ))}
                    </ul>
                    {cvDiseaseResult.weights_sha256 && (
                      <p className="font-mono text-[10px] text-[#68776F] pt-1">
                        Weights SHA-256: {cvDiseaseResult.weights_sha256.slice(0, 16)}...
                      </p>
                    )}
                  </div>
                </div>
              ) : null}
            </div>
          </div>
        </div>
      ) : (
        /* Existing OpenCV Check-Tray Preview Preserved Intact */
        <div className="space-y-6">
          <div className="p-4 rounded-xl bg-amber-50/70 border border-amber-200/80 text-amber-950 text-xs flex items-start space-x-3 shadow-soft">
            <Info className="h-5 w-5 text-amber-700 shrink-0 mt-0.5" />
            <div className="space-y-0.5">
              <p className="font-bold tracking-wide">CHECK-TRAY OPTICAL HEURISTIC DISCLAIMER:</p>
              <p className="text-amber-900 leading-relaxed">
                Check-tray analysis provides preliminary OpenCV contour heuristics only and is separate from the trained Phase 4D.5.2 ResNet-18 shrimp specimen classifier.
              </p>
            </div>
          </div>

          <div className="space-y-2">
            <span className="text-xs font-bold text-[#68776F] uppercase tracking-wider block">
              Select Check-Tray Sample Case:
            </span>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              {samples.map((s) => {
                const isSelected = activeSample?.id === s.id && !uploadedFile;
                return (
                  <button
                    key={s.id}
                    onClick={() => handleSelectSample(s)}
                    className={`p-3.5 rounded-xl border text-left transition-all ${isSelected
                        ? "bg-[#E3F3E9]/50 border-[#247653] ring-1 ring-[#247653] shadow-soft"
                        : "bg-white border-[#E3EAE5] hover:bg-[#F6F8F6]"
                      }`}
                  >
                    <div className="flex items-center justify-between text-xs font-bold mb-1">
                      <span className="text-[#172820]">{s.title}</span>
                      <span
                        className={`text-[10px] ${s.metrics?.activity === "LETHARGIC"
                            ? "badge-soft-danger"
                            : "badge-soft-success"
                          }`}
                      >
                        {s.metrics?.activity ?? "UNKNOWN"}
                      </span>
                    </div>
                    <p className="text-[11px] text-[#68776F] line-clamp-2">{s.description}</p>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            <div className="lg:col-span-7 soft-card p-5 space-y-4">
              <div className="flex items-center justify-between pb-3 border-b border-[#E3EAE5]">
                <div className="flex items-center space-x-2">
                  <Camera className="h-4 w-4 text-[#247653]" />
                  <h2 className="text-sm font-bold text-[#172820]">
                    Visual Inspection Viewport (Simulated Optical Feed)
                  </h2>
                </div>
                <span className="text-xs font-mono text-[#68776F] tabular-nums">
                  Resolution: 640 × 480 px
                </span>
              </div>

              <div className="relative aspect-[4/3] bg-gradient-to-b from-[#11241C] via-[#172820] to-[#0E1E17] rounded-xl overflow-hidden border border-[#247653]/30 flex items-center justify-center p-4 shadow-inner">
                <div className="absolute inset-4 rounded-full border-2 border-emerald-400/20 bg-[#168B91]/10 flex items-center justify-center">
                  <div className="w-48 h-48 rounded-full border border-dashed border-emerald-300/30" />
                </div>

                {analysisResult?.bounding_boxes?.slice(0, 20).map((b: any, bIdx: number) => {
                  const isPellet = b.status === "uneaten_feed";
                  return (
                    <div
                      key={bIdx}
                      className={`absolute border rounded flex items-start p-0.5 text-[8px] font-mono pointer-events-none transition-all ${isPellet
                          ? "border-amber-400 bg-amber-400/10 text-amber-200"
                          : "border-emerald-400 bg-emerald-400/10 text-emerald-200"
                        }`}
                      style={{
                        left: `${(b.x / 640) * 85 + 5}%`,
                        top: `${(b.y / 480) * 75 + 10}%`,
                        width: `${b.width * 0.9}px`,
                        height: `${b.height * 0.9}px`,
                      }}
                    >
                      <span className="bg-black/60 px-0.5 rounded scale-75 origin-top-left">
                        {b.confidence != null ? `${isPellet ? "Feed" : "Shrimp"} ${Math.round(b.confidence * 100)}%` : (b.label || "Contour ROI")}
                      </span>
                    </div>
                  );
                })}

                <div className="absolute top-3 left-3 bg-black/60 backdrop-blur-sm text-emerald-400 px-2.5 py-1 rounded text-[10px] font-mono flex items-center space-x-1.5 border border-emerald-500/30">
                  <Crosshair className="h-3 w-3 animate-spin" />
                  <span>OPENCV CONTOUR HEURISTIC: PREVIEW ONLY</span>
                </div>
              </div>
            </div>

            <div className="lg:col-span-5 space-y-4">
              <div className="soft-card p-5 space-y-4">
                <h3 className="text-sm font-bold text-[#172820] pb-2 border-b border-[#E3EAE5]">
                  Detected Optical Metrics
                </h3>
                {analyzing ? (
                  <div className="p-8 text-center text-xs text-[#68776F] flex flex-col items-center justify-center space-y-2">
                    <Loader2 className="h-5 w-5 animate-spin text-[#247653]" />
                    <span>Running computer vision contour detection...</span>
                  </div>
                ) : analysisResult ? (
                  <div className="space-y-4">
                    <div className="grid grid-cols-2 gap-3 text-xs">
                      <div className="p-3 rounded-xl bg-[#F6F8F6] border border-[#E3EAE5]">
                        <span className="text-[#68776F] block font-semibold">Active Shrimp Count</span>
                        <span className="text-xl font-bold text-[#172820] tabular-nums">
                          {analysisResult.shrimp_count ?? "--"}
                        </span>
                      </div>
                      <div className="p-3 rounded-xl bg-[#F6F8F6] border border-[#E3EAE5]">
                        <span className="text-[#68776F] block font-semibold">Activity Vigor</span>
                        <span className={`text-xl font-bold ${analysisResult.activity_level === "LETHARGIC" ? "text-[#C84040]" : "text-[#21845A]"}`}>
                          {analysisResult.activity_level}
                        </span>
                      </div>
                      <div className="p-3 rounded-xl bg-[#F6F8F6] border border-[#E3EAE5]">
                        <span className="text-[#68776F] block font-semibold">Residual Feed Pellets</span>
                        <span className="text-xl font-bold text-[#172820] tabular-nums">
                          {analysisResult.uneaten_feed_pellets ?? "--"}
                        </span>
                      </div>
                      <div className="p-3 rounded-xl bg-[#F6F8F6] border border-[#E3EAE5]">
                        <span className="text-[#68776F] block font-semibold">Tray Clearance Rate</span>
                        <span className="text-xl font-bold text-[#247653] tabular-nums">
                          {analysisResult.tray_consumption_pct != null ? `${analysisResult.tray_consumption_pct}%` : "--"}
                        </span>
                      </div>
                    </div>
                    <div className="p-3.5 rounded-xl border border-[#E3EAE5] bg-[#EFF4F0] text-xs text-[#172820] space-y-1">
                      <span className="font-bold block text-[#247653]">Observation Summary:</span>
                      <p className="text-[11px] text-[#68776F] leading-relaxed">
                        {analysisResult.observation_summary}
                      </p>
                    </div>
                  </div>
                ) : null}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
