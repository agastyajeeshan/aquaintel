import React, { useEffect, useState } from "react";
import { useApp } from "../context/AppContext";
import { api } from "../services/api";
import {
  Cpu,
  Database,
  GitBranch,
  ShieldCheck,
  AlertTriangle,
  RefreshCw,
  CheckCircle2,
  XCircle,
  Activity,
  Scale,
  Clock,
  Layers,
} from "lucide-react";

type TabId = "overview" | "datasets" | "feedback" | "training" | "comparison" | "governance";

export const MLOpsStudio: React.FC = () => {
  const { currentUser, isDemoMode } = useApp();
  const [activeTab, setActiveTab] = useState<TabId>("overview");
  const [loading, setLoading] = useState<boolean>(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [actionMsg, setActionMsg] = useState<string | null>(null);

  const [overview, setOverview] = useState<any>(null);
  const [datasets, setDatasets] = useState<any[]>([]);
  const [feedbackList, setFeedbackList] = useState<any[]>([]);
  const [alCandidates, setAlCandidates] = useState<any[]>([]);
  const [trainingJobs, setTrainingJobs] = useState<any[]>([]);
  const [evaluations, setEvaluations] = useState<any[]>([]);
  const [comparison, setComparison] = useState<any>(null);
  const [governanceHistory, setGovernanceHistory] = useState<any>({ approvals: [], promotions: [] });

  const effectiveFarmId: number | undefined = (currentUser as any)?.farm_id ?? undefined;
  const isPlatformAdmin =
    !isDemoMode &&
    (currentUser?.role === "PLATFORM_ADMIN" ||
      (currentUser?.role === "ADMIN" && Boolean(currentUser?.is_platform_admin)));
  const isAdmin = isPlatformAdmin;
  const isManagerOrAdmin =
    (currentUser?.role === "PLATFORM_ADMIN" ||
      currentUser?.role === "ADMIN" ||
      currentUser?.role === "FARM_MANAGER") &&
    !isDemoMode;

  const loadAll = async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const [ovRes, dsRes, fbRes, alRes, tjRes, evRes, govRes] = await Promise.allSettled([
        api.getMLOpsOverview(effectiveFarmId),
        api.listMLOpsDatasets(undefined, effectiveFarmId),
        api.listMLOpsFeedback(effectiveFarmId),
        api.listActiveLearningCandidates(effectiveFarmId),
        api.listTrainingJobs(effectiveFarmId),
        api.listMLOpsEvaluations(effectiveFarmId),
        isDemoMode
          ? Promise.resolve({ approvals: [], promotions: [] })
          : api.getGovernanceHistory(effectiveFarmId, "tenant"),
      ]);

      if (ovRes.status === "fulfilled") setOverview(ovRes.value);
      if (dsRes.status === "fulfilled") setDatasets(dsRes.value?.datasets || []);
      if (fbRes.status === "fulfilled") setFeedbackList(fbRes.value?.feedback || []);
      if (alRes.status === "fulfilled") setAlCandidates(alRes.value?.candidates || []);
      if (tjRes.status === "fulfilled") setTrainingJobs(tjRes.value?.jobs || []);
      if (evRes.status === "fulfilled") setEvaluations(evRes.value?.evaluations || []);
      if (govRes.status === "fulfilled") setGovernanceHistory(govRes.value || { approvals: [], promotions: [] });

      if (ovRes.status === "rejected") {
        setErrorMsg("MLOps telemetry unavailable for current session (authentication or role permission required).");
      }
    } catch (err: any) {
      setErrorMsg(err?.message || "Failed to load MLOps telemetry.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, [isDemoMode, effectiveFarmId, currentUser?.role]);

  const handleValidateDataset = async (versionId: string) => {
    setActionMsg(null);
    try {
      const res = await api.validateMLOpsDataset(versionId, false);
      setActionMsg(`Validated dataset ${versionId}: ${res.valid_samples}/${res.total_samples} valid samples.`);
      loadAll();
    } catch (e: any) {
      setErrorMsg(e?.message || "Dataset validation failed.");
    }
  };

  const handleCancelJob = async (jobId: string) => {
    setActionMsg(null);
    try {
      const res = await api.cancelTrainingJob(jobId, effectiveFarmId);
      setActionMsg(`Training job ${res.job_id} updated: ${res.status}.`);
      loadAll();
    } catch (e: any) {
      setErrorMsg(e?.message || "Failed to cancel training job.");
    }
  };

  const handleCompareEvaluation = async (ev: any) => {
    setActionMsg(null);
    try {
      const res = await api.compareChampionChallenger({
        domain: ev.domain,
        challenger_evaluation_id: ev.evaluation_id,
      });
      setComparison(res);
      setActiveTab("comparison");
    } catch (e: any) {
      setErrorMsg(e?.message || "Champion-challenger comparison failed.");
    }
  };

  const handleRollback = async (domain: string) => {
    setActionMsg(null);
    try {
      const res = await api.rollbackModel({
        domain,
        environment: "TEST_ISOLATED",
        reason: "Admin initiated isolated test rollback from MLOps Studio.",
      });
      setActionMsg(`Rollback recorded (${res.promotion_id}): restored ${res.target_model_id}:${res.target_model_version}.`);
      loadAll();
    } catch (e: any) {
      setErrorMsg(e?.message || "Rollback failed or not authorized.");
    }
  };

  const counts = overview?.counts || {};
  const models: any[] = overview?.models || [];

  const renderProvenanceBadge = (isSynthetic: boolean, prov?: string) => {
    if (isSynthetic) {
      return (
        <span className="inline-flex items-center px-2 py-0.5 rounded text-[11px] font-semibold bg-amber-100 text-amber-800 border border-amber-200">
          SYNTHETIC / EXPERIMENTAL
        </span>
      );
    }
    return (
      <span className="inline-flex items-center px-2 py-0.5 rounded text-[11px] font-semibold bg-emerald-100 text-emerald-800 border border-emerald-200">
        {prov || "REAL / LITERATURE"}
      </span>
    );
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="bg-white rounded-2xl border border-[#E3EAE5] p-5 flex flex-col md:flex-row md:items-center md:justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5">
            <div className="h-10 w-10 rounded-xl bg-[#E3F3E9] text-[#247653] flex items-center justify-center">
              <Cpu className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-xl font-bold text-[#172820]">Continuous Learning &amp; MLOps Governance</h1>
              <p className="text-xs text-[#68776F]">
                Governed Dataset Versioning, Verified Feedback, Active Learning, Retraining &amp; Champion-Challenger
              </p>
            </div>
          </div>
        </div>
        <div className="flex items-center gap-3">
          {isDemoMode && (
            <span className="px-3 py-1.5 rounded-lg bg-amber-50 border border-amber-200 text-xs font-semibold text-amber-800">
              DEMO SANDBOX (Read-Only • Commercial Mutations Blocked)
            </span>
          )}
          <button
            onClick={loadAll}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#247653] text-white text-xs font-semibold hover:bg-[#1b5a3f] transition-colors disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      {/* Safety Governance Banner */}
      <div className="bg-[#F2F7F4] border border-[#CFE2D6] rounded-xl p-4 flex items-start gap-3">
        <ShieldCheck className="h-5 w-5 text-[#247653] shrink-0 mt-0.5" />
        <div className="text-xs text-[#2B4337] space-y-1">
          <p className="font-semibold">
            Strict Advisory &amp; Governance Boundary (Zero Auto-Deployment • Zero Actuator Control)
          </p>
          <p>
            Automated retraining produces evaluated candidates only. Platform <strong>ADMIN</strong> review is mandatory
            before promotion, synthetic models remain quarantined, and hardware actuator safety interlocks (4.5 mg/L DO feeder
            lockout) operate independently of ML models.
          </p>
        </div>
      </div>

      {errorMsg && (
        <div className="bg-red-50 border border-red-200 rounded-xl p-3.5 text-xs text-red-800 flex items-center gap-2">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}
      {actionMsg && (
        <div className="bg-emerald-50 border border-emerald-200 rounded-xl p-3.5 text-xs text-emerald-800 flex items-center gap-2">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{actionMsg}</span>
        </div>
      )}

      {/* Navigation Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-[#E3EAE5] pb-2">
        {[
          { id: "overview", label: "Overview", icon: Layers },
          { id: "datasets", label: "Dataset Management", icon: Database },
          { id: "feedback", label: "Feedback & Active Learning", icon: Activity },
          { id: "training", label: "Training Jobs", icon: GitBranch },
          { id: "comparison", label: "Champion-Challenger", icon: Scale },
          { id: "governance", label: "Model Governance", icon: ShieldCheck },
        ].map((tab) => {
          const Icon = tab.icon;
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id as TabId)}
              className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-semibold transition-colors ${
                active
                  ? "bg-[#247653] text-white"
                  : "bg-white text-[#4A5A52] border border-[#E3EAE5] hover:bg-[#F6F8F6]"
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              {tab.label}
            </button>
          );
        })}
      </div>

      {/* TAB 1: OVERVIEW */}
      {activeTab === "overview" && (
        <div className="space-y-5">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            {[
              { label: "Registered Datasets", value: counts.registered_datasets ?? "—" },
              { label: "Eligible Real Datasets", value: counts.eligible_datasets ?? "—" },
              { label: "Active Training Jobs", value: counts.active_training_jobs ?? "—" },
              { label: "Pending Feedback", value: counts.pending_feedback ?? "—" },
              { label: "Pending AL Candidates", value: counts.pending_active_learning_candidates ?? "—" },
              { label: "Experimental Models", value: counts.experimental_models ?? "—" },
              { label: "Approved Models", value: counts.approved_models ?? "—" },
              { label: "Completed Jobs", value: counts.completed_training_jobs ?? "—" },
            ].map((kpi) => (
              <div key={kpi.label} className="bg-white rounded-xl border border-[#E3EAE5] p-4">
                <p className="text-[11px] font-semibold uppercase tracking-wider text-[#68776F]">{kpi.label}</p>
                <p className="text-2xl font-bold text-[#172820] mt-1">{kpi.value}</p>
              </div>
            ))}
          </div>

          <div className="bg-white rounded-2xl border border-[#E3EAE5] p-5">
            <h2 className="text-sm font-bold text-[#172820] mb-3">Registered AI Models &amp; Current Versions</h2>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[#E3EAE5] text-[#68776F]">
                    <th className="py-2 pr-4">Model ID</th>
                    <th className="py-2 pr-4">Domain</th>
                    <th className="py-2 pr-4">Version</th>
                    <th className="py-2 pr-4">Provenance</th>
                    <th className="py-2 pr-4">Lifecycle</th>
                    <th className="py-2">Deployment</th>
                  </tr>
                </thead>
                <tbody>
                  {models.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="py-6 text-center text-[#68776F]">
                        No model metadata available for current session.
                      </td>
                    </tr>
                  ) : (
                    models.map((m) => (
                      <tr key={`${m.model_id}-${m.version}-${m.farm_id ?? "global"}`} className="border-b border-[#F0F4F1] last:border-0">
                        <td className="py-2.5 pr-4 font-mono font-semibold text-[#172820]">{m.model_id}</td>
                        <td className="py-2.5 pr-4">{m.domain}</td>
                        <td className="py-2.5 pr-4 font-mono">{m.version}</td>
                        <td className="py-2.5 pr-4">{renderProvenanceBadge(Boolean(m.is_synthetic))}</td>
                        <td className="py-2.5 pr-4 font-semibold">{m.lifecycle_status}</td>
                        <td className="py-2.5">{m.deployment_status}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* TAB 2: DATASET MANAGEMENT */}
      {activeTab === "datasets" && (
        <div className="bg-white rounded-2xl border border-[#E3EAE5] p-5">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-sm font-bold text-[#172820]">Immutable Managed Dataset Versions</h2>
            <span className="text-[11px] text-[#68776F]">
              Original datasets preserved immutably; cleaned datasets stored as child versions.
            </span>
          </div>
          {datasets.length === 0 ? (
            <p className="text-xs text-[#68776F] py-6 text-center">
              No managed tenant dataset versions ingested yet. Real field farm/PCR datasets remain pending external ingestion.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[#E3EAE5] text-[#68776F]">
                    <th className="py-2 pr-3">Dataset Name</th>
                    <th className="py-2 pr-3">Version</th>
                    <th className="py-2 pr-3">Source</th>
                    <th className="py-2 pr-3">Samples</th>
                    <th className="py-2 pr-3">Quality</th>
                    <th className="py-2 pr-3">Provenance</th>
                    <th className="py-2 pr-3">Approval</th>
                    <th className="py-2">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {datasets.map((d) => (
                    <tr key={d.version_id} className="border-b border-[#F0F4F1] last:border-0">
                      <td className="py-2.5 pr-3 font-semibold">{d.dataset_name}</td>
                      <td className="py-2.5 pr-3 font-mono">{d.version}</td>
                      <td className="py-2.5 pr-3">{d.source}</td>
                      <td className="py-2.5 pr-3">{d.sample_count}</td>
                      <td className="py-2.5 pr-3">{d.data_quality_status}</td>
                      <td className="py-2.5 pr-3">{renderProvenanceBadge(Boolean(d.is_synthetic), d.provenance_classification)}</td>
                      <td className="py-2.5 pr-3 font-semibold">{d.approval_status}</td>
                      <td className="py-2.5">
                        {isManagerOrAdmin ? (
                          <button
                            onClick={() => handleValidateDataset(d.version_id)}
                            className="px-2.5 py-1 rounded-lg bg-[#E3F3E9] text-[#247653] font-semibold hover:bg-[#cde8d8]"
                          >
                            Validate
                          </button>
                        ) : (
                          <span className="text-[#68776F]">Read-Only</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* TAB 3: FEEDBACK & ACTIVE LEARNING */}
      {activeTab === "feedback" && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
          <div className="bg-white rounded-2xl border border-[#E3EAE5] p-5">
            <h2 className="text-sm font-bold text-[#172820] mb-3">Active Learning Review Queue</h2>
            {alCandidates.length === 0 ? (
              <p className="text-xs text-[#68776F] py-6 text-center">No active learning candidates currently queued.</p>
            ) : (
              <div className="space-y-3">
                {alCandidates.map((c) => (
                  <div key={c.candidate_id} className="p-3 rounded-xl border border-[#E3EAE5] bg-[#FAFCFB] text-xs space-y-1">
                    <div className="flex justify-between font-semibold">
                      <span>{c.candidate_id} ({c.domain})</span>
                      <span className="text-[#247653]">Priority {c.review_priority}/100</span>
                    </div>
                    <p className="text-[#4A5A52]">{c.selection_reason}</p>
                    <div className="flex flex-wrap gap-2 pt-1 text-[11px]">
                      <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700">{c.selection_strategy}</span>
                      <span className="px-2 py-0.5 rounded bg-amber-50 text-amber-800 border border-amber-200">
                        {c.uncertainty_classification}
                      </span>
                      <span className="px-2 py-0.5 rounded bg-emerald-50 text-emerald-800">{c.review_status}</span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="bg-white rounded-2xl border border-[#E3EAE5] p-5">
            <h2 className="text-sm font-bold text-[#172820] mb-3">Verified Ground-Truth Feedback Records</h2>
            {feedbackList.length === 0 ? (
              <p className="text-xs text-[#68776F] py-6 text-center">No verified feedback submissions yet.</p>
            ) : (
              <div className="space-y-3">
                {feedbackList.map((f) => (
                  <div key={f.feedback_id} className="p-3 rounded-xl border border-[#E3EAE5] text-xs space-y-1">
                    <div className="flex justify-between font-semibold">
                      <span>{f.feedback_id} • {f.feedback_type}</span>
                      <span>{f.verification_status}</span>
                    </div>
                    <p className="text-[#68776F]">
                      Method: {f.verification_method} • Provenance: {f.provenance} • Eligible: {f.training_eligible ? "YES" : "NO"}
                    </p>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 4: TRAINING JOBS */}
      {activeTab === "training" && (
        <div className="bg-white rounded-2xl border border-[#E3EAE5] p-5">
          <h2 className="text-sm font-bold text-[#172820] mb-3">Durable Retraining Jobs &amp; HPO Execution</h2>
          {trainingJobs.length === 0 ? (
            <p className="text-xs text-[#68776F] py-6 text-center">No training jobs recorded for this farm.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[#E3EAE5] text-[#68776F]">
                    <th className="py-2 pr-3">Job ID</th>
                    <th className="py-2 pr-3">Domain</th>
                    <th className="py-2 pr-3">Dataset Version</th>
                    <th className="py-2 pr-3">State</th>
                    <th className="py-2 pr-3">Progress</th>
                    <th className="py-2 pr-3">Runtime</th>
                    <th className="py-2 pr-3">Candidate</th>
                    <th className="py-2">Control</th>
                  </tr>
                </thead>
                <tbody>
                  {trainingJobs.map((j) => (
                    <tr key={j.job_id} className="border-b border-[#F0F4F1] last:border-0">
                      <td className="py-2.5 pr-3 font-mono font-semibold">{j.job_id}</td>
                      <td className="py-2.5 pr-3">{j.domain}</td>
                      <td className="py-2.5 pr-3 font-mono">{j.dataset_version_id}</td>
                      <td className="py-2.5 pr-3 font-semibold">{j.status}</td>
                      <td className="py-2.5 pr-3">{j.progress_pct != null ? `${j.progress_pct}%` : "N/A"}</td>
                      <td className="py-2.5 pr-3">{j.runtime_seconds != null ? `${j.runtime_seconds}s` : "—"}</td>
                      <td className="py-2.5 pr-3 font-mono">{j.candidate_model_id || "—"}</td>
                      <td className="py-2.5">
                        {isManagerOrAdmin && ["QUEUED", "VALIDATING_DATA", "PREPARING_FEATURES", "TRAINING"].includes(j.status) ? (
                          <button
                            onClick={() => handleCancelJob(j.job_id)}
                            className="px-2.5 py-1 rounded-lg bg-red-50 text-red-700 font-semibold hover:bg-red-100"
                          >
                            Cancel
                          </button>
                        ) : (
                          <span className="text-[#68776F]">{j.status === "CANCELLED" ? "Cancelled" : (j.failure_category || "Recorded")}</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* TAB 5: CHAMPION-CHALLENGER COMPARISON */}
      {activeTab === "comparison" && (
        <div className="space-y-5">
          <div className="bg-white rounded-2xl border border-[#E3EAE5] p-5">
            <h2 className="text-sm font-bold text-[#172820] mb-3">Independent Candidate Evaluations</h2>
            {evaluations.length === 0 ? (
              <p className="text-xs text-[#68776F] py-6 text-center">No independent candidate evaluation records yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-[#E3EAE5] text-[#68776F]">
                      <th className="py-2 pr-3">Evaluation ID</th>
                      <th className="py-2 pr-3">Model</th>
                      <th className="py-2 pr-3">Dataset</th>
                      <th className="py-2 pr-3">Samples</th>
                      <th className="py-2 pr-3">Calibration</th>
                      <th className="py-2">Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {evaluations.map((ev) => (
                      <tr key={ev.evaluation_id} className="border-b border-[#F0F4F1] last:border-0">
                        <td className="py-2.5 pr-3 font-mono font-semibold">{ev.evaluation_id}</td>
                        <td className="py-2.5 pr-3">{ev.model_id} ({ev.model_version})</td>
                        <td className="py-2.5 pr-3 font-mono">{ev.dataset_version_id}</td>
                        <td className="py-2.5 pr-3">{ev.sample_count}</td>
                        <td className="py-2.5 pr-3">{ev.calibration_status}</td>
                        <td className="py-2.5">
                          {isManagerOrAdmin && (
                            <button
                              onClick={() => handleCompareEvaluation(ev)}
                              className="px-2.5 py-1 rounded-lg bg-[#E3F3E9] text-[#247653] font-semibold"
                            >
                              Compare vs Champion
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {comparison && (
            <div className="bg-white rounded-2xl border border-[#E3EAE5] p-5 space-y-2 text-xs">
              <div className="flex justify-between items-center">
                <h3 className="text-sm font-bold text-[#172820]">Champion-Challenger Comparison Verdict</h3>
                <span className="px-2.5 py-1 rounded-lg bg-slate-100 font-bold">{comparison.verdict}</span>
              </div>
              <p className="text-[#4A5A52]">{comparison.rationale}</p>
              <p className="text-[#68776F]">Dataset: {comparison.evaluation_dataset_version_id} • Auto-Promoted: NO</p>
            </div>
          )}
        </div>
      )}

      {/* TAB 6: MODEL GOVERNANCE & PROMOTION */}
      {activeTab === "governance" && (
        <div className="space-y-5">
          <div className="bg-white rounded-2xl border border-[#E3EAE5] p-5">
            <div className="flex items-center justify-between mb-3">
              <h2 className="text-sm font-bold text-[#172820]">Approval &amp; Isolated Promotion / Rollback History</h2>
              {isAdmin && (
                <button
                  onClick={() => handleRollback("WATER_QUALITY")}
                  className="px-3 py-1.5 rounded-lg bg-amber-100 text-amber-900 text-xs font-semibold hover:bg-amber-200"
                >
                  Rollback Isolated WQ Model
                </button>
              )}
            </div>
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 text-xs">
              <div className="p-3 rounded-xl border border-[#E3EAE5]">
                <h3 className="font-bold mb-2">Approval Decisions</h3>
                {(governanceHistory.approvals || []).length === 0 ? (
                  <p className="text-[#68776F]">No governance approval records yet.</p>
                ) : (
                  governanceHistory.approvals.map((a: any) => (
                    <div key={a.approval_id} className="py-1.5 border-b border-[#F0F4F1] last:border-0">
                      <span className="font-semibold">{a.model_id}:{a.model_version}</span> — {a.decision} ({a.decided_by || a.requested_by})
                    </div>
                  ))
                )}
              </div>
              <div className="p-3 rounded-xl border border-[#E3EAE5]">
                <h3 className="font-bold mb-2">Isolated Environment Promotions &amp; Rollbacks</h3>
                {(governanceHistory.promotions || []).length === 0 ? (
                  <p className="text-[#68776F]">No promotion or rollback events recorded yet.</p>
                ) : (
                  governanceHistory.promotions.map((p: any) => (
                    <div key={p.promotion_id} className="py-1.5 border-b border-[#F0F4F1] last:border-0">
                      <span className="font-semibold">{p.action}</span> [{p.environment}] → {p.target_model_id}:{p.target_model_version}
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
