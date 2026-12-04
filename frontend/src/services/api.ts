import ENV from "../config/env";

export { ENV };

export class ApiError extends Error {
  public status: number;
  public statusText: string;
  public endpoint: string;
  public details?: any;

  constructor(status: number, statusText: string, endpoint: string, details?: any) {
    super(`API Error ${status} (${statusText}) at ${endpoint}`);
    this.name = "ApiError";
    this.status = status;
    this.statusText = statusText;
    this.endpoint = endpoint;
    this.details = details;
  }
}

export async function fetchJson(endpoint: string, options: RequestInit = {}) {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), ENV.timeoutMs);

  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string>),
  };

  // Inject Bearer token if present
  if (typeof window !== "undefined" && window.localStorage) {
    const token = localStorage.getItem(ENV.authTokenKey);
    if (token && !headers["Authorization"]) {
      headers["Authorization"] = `Bearer ${token}`;
    }
  }

  try {
    const res = await fetch(`${ENV.getApiBaseUrl()}${endpoint}`, {
      ...options,
      headers,
      signal: options.signal || controller.signal,
    });

    clearTimeout(timeoutId);

    if (!res.ok) {
      let errDetails = null;
      try {
        errDetails = await res.json();
      } catch {
        // Body was not JSON
      }
      throw new ApiError(res.status, res.statusText, endpoint, errDetails);
    }

    return await res.json();
  } catch (err: any) {
    clearTimeout(timeoutId);
    if (err.name === "AbortError") {
      throw new ApiError(408, `Request Timeout (${ENV.timeoutMs}ms)`, endpoint);
    }
    console.warn(`Fetch error for ${endpoint}:`, err);
    throw err;
  }
}

export const api = {
  // Farm
  getFarmOverview: () => fetchJson("/farms/overview"),
  
  // Ponds
  getPonds: () => fetchJson("/ponds"),
  getPondDetail: (id: number, timeRange: string = "24h") =>
    fetchJson(`/ponds/${id}?time_range=${timeRange}`),
  
  // Feeding
  getFeedingStatus: () => fetchJson("/feeding/status"),
  calculateFeeding: (params: Record<string, any>) =>
    fetchJson(`/feeding/calculate?${new URLSearchParams(params).toString()}`, { method: "POST" }),
  controlFeeder: (id: number, action: string, amount_kg?: number, schedule_time?: string) =>
    fetchJson(`/feeding/${id}/control`, {
      method: "POST",
      body: JSON.stringify({ action, amount_kg, schedule_time }),
    }),
  
  // Aeration
  getAerationStatus: () => fetchJson("/aeration/status"),
  controlAerator: (id: number, action: string) =>
    fetchJson(`/aeration/${id}/control`, {
      method: "POST",
      body: JSON.stringify({ action }),
    }),
  
  // Disease
  getDiseaseRisks: (pond_id?: number) =>
    fetchJson(`/disease/risks${pond_id ? `?pond_id=${pond_id}` : ""}`),
  
  // AI & Dataset Intelligence
  getAIModelStatus: () => fetchJson("/ai/models/status"),
  getAIDataQualityReport: () => fetchJson("/ai/data/quality-report"),
  validateAIDataset: () => fetchJson("/ai/data/validate", { method: "POST" }),
  evaluateDiseaseRisk: (data: any) =>
    fetchJson("/ai/disease-risk/evaluate", {
      method: "POST",
      body: JSON.stringify(data),
    }),

  // Phase 4D.3 AI Prediction Persistence & Model Monitoring
  getAIPredictions: (params?: { domain?: string; pond_id?: number; horizon_hours?: number; is_simulated?: boolean; limit?: number }) => {
    const q = new URLSearchParams();
    if (params?.domain) q.append("domain", params.domain);
    if (params?.pond_id !== undefined) q.append("pond_id", params.pond_id.toString());
    if (params?.horizon_hours !== undefined) q.append("horizon_hours", params.horizon_hours.toString());
    if (params?.is_simulated !== undefined) q.append("is_simulated", params.is_simulated.toString());
    if (params?.limit !== undefined) q.append("limit", params.limit.toString());
    const qs = q.toString();
    return fetchJson(`/ai/predictions${qs ? `?${qs}` : ""}`);
  },
  getAIMonitoringSummary: () => fetchJson("/ai/monitoring/summary"),
  getAIMonitoringPerformance: (domain: string = "WATER_QUALITY", variable: string = "do") =>
    fetchJson(`/ai/monitoring/performance?domain=${domain}&variable_name=${variable}`),
  getAIMonitoringDrift: (modelId: string = "AQUAINTEL-PHYS-WQ-V2.0") =>
    fetchJson(`/ai/monitoring/drift?model_id=${modelId}`),
  getAIMonitoringAlerts: () => fetchJson("/ai/monitoring/alerts"),
  matchAIObservations: (toleranceMinutes: number = 30) =>
    fetchJson("/ai/monitoring/match-observations", {
      method: "POST",
      body: JSON.stringify({ tolerance_minutes: toleranceMinutes }),
    }),
  
  // Auth & Security
  login: (username: string, password: string) =>
    fetchJson("/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  register: (payload: { username: string; email: string; password: string; full_name?: string; role?: string }) =>
    fetchJson("/auth/register", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  requestPasswordReset: (email: string) =>
    fetchJson("/auth/password-reset/request", {
      method: "POST",
      body: JSON.stringify({ email }),
    }),
  getCurrentUserProfile: () => fetchJson("/auth/me"),
  logout: () => fetchJson("/auth/logout", { method: "POST" }),

  // Computer Vision & Integrated Disease Classification
  getCVSamples: () => fetchJson("/cv/samples"),
  analyzeCV: async (formData?: FormData) => {
    const headers: Record<string, string> = {};
    if (typeof window !== "undefined" && window.localStorage) {
      const token = localStorage.getItem(ENV.authTokenKey);
      if (token) headers["Authorization"] = `Bearer ${token}`;
    }
    const res = await fetch(`${ENV.getApiBaseUrl()}/cv/analyze`, {
      method: "POST",
      headers,
      body: formData || new FormData(),
    });
    if (!res.ok) {
      let errDetails = null;
      try {
        errDetails = await res.json();
      } catch {
        // non-JSON
      }
      throw new ApiError(res.status, res.statusText, "/cv/analyze", errDetails);
    }
    return await res.json();
  },
  getCVDiseaseModelStatus: () => fetchJson("/cv/disease-model-status"),
  getCVDiseaseSamples: () => fetchJson("/cv/disease-samples"),
  classifyCVDisease: async (formData: FormData) => {
    const headers: Record<string, string> = {};
    if (typeof window !== "undefined" && window.localStorage) {
      const token = localStorage.getItem(ENV.authTokenKey);
      if (token) headers["Authorization"] = `Bearer ${token}`;
    }
    const res = await fetch(`${ENV.getApiBaseUrl()}/cv/disease-classify`, {
      method: "POST",
      headers,
      body: formData,
    });
    if (!res.ok) {
      let errDetails = null;
      try {
        errDetails = await res.json();
      } catch {
        // non-JSON
      }
      throw new ApiError(res.status, res.statusText, "/cv/disease-classify", errDetails);
    }
    return await res.json();
  },
  evaluateCombinedDiseaseIntelligence: async (formData: FormData) => {
    const headers: Record<string, string> = {};
    if (typeof window !== "undefined" && window.localStorage) {
      const token = localStorage.getItem(ENV.authTokenKey);
      if (token) headers["Authorization"] = `Bearer ${token}`;
    }
    const res = await fetch(`${ENV.getApiBaseUrl()}/disease/combined-intelligence`, {
      method: "POST",
      headers,
      body: formData,
    });
    if (!res.ok) {
      let errDetails = null;
      try {
        errDetails = await res.json();
      } catch {
        // non-JSON
      }
      throw new ApiError(res.status, res.statusText, "/disease/combined-intelligence", errDetails);
    }
    return await res.json();
  },

  // Devices
  getDevices: () => fetchJson("/devices"),
  addDevice: (deviceId: string, deviceType: string, pondId?: number) => {
    const params = new URLSearchParams({ device_id: deviceId, device_type: deviceType });
    if (pondId !== undefined && pondId !== null) params.append("pond_id", pondId.toString());
    return fetchJson(`/devices?${params.toString()}`, { method: "POST" });
  },
  
  // Alerts
  getAlerts: (status?: string, severity?: string) => {
    const params = new URLSearchParams();
    if (status) params.append("status", status);
    if (severity) params.append("severity", severity);
    return fetchJson(`/alerts?${params.toString()}`);
  },
  acknowledgeAlert: (id: number) => fetchJson(`/alerts/${id}/acknowledge`, { method: "POST" }),
  resolveAlert: (id: number) => fetchJson(`/alerts/${id}/resolve`, { method: "POST" }),
  ignoreAlert: (id: number) => fetchJson(`/alerts/${id}/ignore`, { method: "POST" }),

  // Analytics
  getAnalytics: () => fetchJson("/analytics"),

  // ROI / Commercial
  getROI: () => fetchJson("/roi"),
  calculateROI: (data: any) =>
    fetchJson("/roi/calculate", {
      method: "POST",
      body: JSON.stringify(data),
    }),

  // Reports
  getDailyReport: (reportType: string = "daily", pondId?: number) => {
    const params = new URLSearchParams({ report_type: reportType });
    if (pondId !== undefined && pondId !== null) params.set("pond_id", String(pondId));
    return fetchJson(`/reports/daily?${params.toString()}`);
  },
  
  // Settings
  getSettings: () => fetchJson("/settings"),
  updateSettings: (settings: any) =>
    fetchJson("/settings", {
      method: "PUT",
      body: JSON.stringify(settings),
    }),
  getUsers: () => fetchJson("/settings/users"),

  // Simulator
  getSimulatorStatus: () => fetchJson("/simulator/status"),
  injectEvent: (pond_id: number, event_type: string) =>
    fetchJson("/simulator/inject", {
      method: "POST",
      body: JSON.stringify({ pond_id, event_type }),
    }),
  resetSimulatorEvents: () => fetchJson("/simulator/reset", { method: "POST" }),
  toggleOffline: (offline: boolean) =>
    fetchJson("/simulator/offline", {
      method: "POST",
      body: JSON.stringify({ offline }),
    }),

  // Dynamic Climate Adaptation & Forecasting
  getWeatherCurrent: () => fetchJson("/climate/weather/current"),
  getWeatherForecast: (horizons: number = 72) => fetchJson(`/climate/weather/forecast?horizons_hours=${horizons}`),
  getClimateFleetAnalysis: () => fetchJson("/climate/analysis"),
  getPondClimateAnalysis: (pondId: number) => fetchJson(`/climate/ponds/${pondId}/analysis`),
  getPondMultiHorizonForecast: (pondId: number) => fetchJson(`/climate/ponds/${pondId}/forecast`),
  getPondClimateRecommendations: (pondId: number) => fetchJson(`/climate/ponds/${pondId}/recommendations`),
  approveClimateRecommendation: (pondId: number, action_type: string, notes?: string) =>
    fetchJson(`/climate/ponds/${pondId}/approve`, {
      method: "POST",
      body: JSON.stringify({ action_type, notes }),
    }),
  getClimateModelPerformance: () => fetchJson("/climate/models/performance"),
  simulateClimateScenario: (scenario: string, custom_parameters?: any) =>
    fetchJson("/climate/simulate", {
      method: "POST",
      body: JSON.stringify({ scenario, custom_parameters }),
    }),

  // Fully Autonomous Intelligent Farm Management Engine
  getAutonomousStatus: () => fetchJson("/autonomous/status"),
  setAutonomousMode: (mode: string, operator_name?: string, reason?: string) =>
    fetchJson("/autonomous/mode", {
      method: "POST",
      body: JSON.stringify({ mode, operator_name, reason }),
    }),
  getAutonomousDecisions: (pond_id?: number, limit: number = 50) =>
    fetchJson(`/autonomous/decisions?limit=${limit}${pond_id ? `&pond_id=${pond_id}` : ""}`),
  getAutonomousActions: (pond_id?: number, limit: number = 50) =>
    fetchJson(`/autonomous/actions?limit=${limit}${pond_id ? `&pond_id=${pond_id}` : ""}`),
  triggerAutonomousEvaluate: (pond_id?: number) =>
    fetchJson("/autonomous/evaluate", {
      method: "POST",
      body: JSON.stringify({ pond_id }),
    }),
  manualAutonomousOverride: (action: string, pond_id?: number, operator_name?: string) =>
    fetchJson("/autonomous/override", {
      method: "POST",
      body: JSON.stringify({ action, pond_id, operator_name }),
    }),
  getAutonomousSafetyConfig: () => fetchJson("/autonomous/safety-config"),
  updateAutonomousSafetyConfig: (config: any) =>
    fetchJson("/autonomous/safety-config", {
      method: "PUT",
      body: JSON.stringify(config),
    }),
  getAutonomousNotifications: (pond_id?: number, limit: number = 50) =>
    fetchJson(`/autonomous/notifications?limit=${limit}${pond_id ? `&pond_id=${pond_id}` : ""}`),
  simulateAutonomousScenario: (scenario: string, pond_id: number = 4) =>
    fetchJson("/autonomous/simulate-scenario", {
      method: "POST",
      body: JSON.stringify({ scenario, pond_id }),
    }),
  verifyAutonomousAction: (action_id: string) =>
    fetchJson(`/autonomous/verify-action/${action_id}`, {
      method: "POST",
    }),

  // Edge-Cloud Hybrid Architecture & Remote Farm Monitoring
  getCloudHybridStatus: () => fetchJson("/cloud/status"),
  getCloudGateways: () => fetchJson("/cloud/gateways"),
  sendEdgeHeartbeat: (gatewayId?: string) =>
    fetchJson(`/cloud/heartbeat?gateway_id=${gatewayId || "GW-NELLORE-DELTA-01"}`, {
      method: "POST",
    }),
  issueRemoteCommand: (data: any) =>
    fetchJson("/cloud/remote-command", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  getRemoteCommands: (pondId?: number) =>
    fetchJson(`/cloud/remote-commands${pondId ? `?pond_id=${pondId}` : ""}`),
  triggerCloudFlushSync: () =>
    fetchJson("/cloud/flush-sync", {
      method: "POST",
    }),
  getCloudSyncBatches: () => fetchJson("/cloud/sync-batches"),
  simulateNetworkCondition: (data: any) =>
    fetchJson("/cloud/simulate-network", {
      method: "POST",
      body: JSON.stringify(data),
    }),

  // Phase 4D.4 / 4D.4.2 Continuous Learning, Active Learning & MLOps Governance
  getMLOpsOverview: (farmId?: number) =>
    fetchJson(`/ai/mlops/overview${farmId != null ? `?farm_id=${farmId}` : ""}`),
  listMLOpsDatasets: (domain?: string, farmId?: number) => {
    const params = new URLSearchParams();
    if (domain) params.set("domain", domain);
    if (farmId != null) params.set("farm_id", String(farmId));
    const qs = params.toString();
    return fetchJson(`/ai/mlops/datasets${qs ? `?${qs}` : ""}`);
  },
  ingestMLOpsDataset: (payload: any) =>
    fetchJson("/ai/mlops/datasets/ingest", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  validateMLOpsDataset: (versionId: string, createCleanVersion: boolean = false) =>
    fetchJson(`/ai/mlops/datasets/${encodeURIComponent(versionId)}/validate`, {
      method: "POST",
      body: JSON.stringify({ create_clean_version: createCleanVersion }),
    }),
  listMLOpsFeedback: (farmId?: number) =>
    fetchJson(`/ai/mlops/feedback${farmId != null ? `?farm_id=${farmId}` : ""}`),
  verifyMLOpsFeedback: (feedbackId: string, notes?: string, farmId?: number) =>
    fetchJson(`/ai/mlops/feedback/${encodeURIComponent(feedbackId)}/verify${farmId != null ? `?farm_id=${farmId}` : ""}`, {
      method: "POST",
      body: JSON.stringify({ notes }),
    }),
  rejectMLOpsFeedback: (feedbackId: string, notes?: string, farmId?: number) =>
    fetchJson(`/ai/mlops/feedback/${encodeURIComponent(feedbackId)}/reject${farmId != null ? `?farm_id=${farmId}` : ""}`, {
      method: "POST",
      body: JSON.stringify({ notes }),
    }),
  listActiveLearningCandidates: (farmId?: number) =>
    fetchJson(`/ai/mlops/active-learning/candidates${farmId != null ? `?farm_id=${farmId}` : ""}`),
  selectActiveLearningCandidates: (payload: any) =>
    fetchJson("/ai/mlops/active-learning/select", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  reviewActiveLearningCandidate: (candidateId: string, payload: any, farmId?: number) =>
    fetchJson(`/ai/mlops/active-learning/candidates/${encodeURIComponent(candidateId)}/review${farmId != null ? `?farm_id=${farmId}` : ""}`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listTrainingJobs: (farmId?: number) =>
    fetchJson(`/ai/mlops/training/jobs${farmId != null ? `?farm_id=${farmId}` : ""}`),
  submitTrainingJob: (payload: any) =>
    fetchJson("/ai/mlops/training/jobs", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  cancelTrainingJob: (jobId: string, farmId?: number) =>
    fetchJson(`/ai/mlops/training/jobs/${encodeURIComponent(jobId)}/cancel${farmId != null ? `?farm_id=${farmId}` : ""}`, {
      method: "POST",
    }),
  listMLOpsEvaluations: (farmId?: number) =>
    fetchJson(`/ai/mlops/evaluations${farmId != null ? `?farm_id=${farmId}` : ""}`),
  compareChampionChallenger: (payload: any) =>
    fetchJson("/ai/mlops/evaluations/compare", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getGovernanceHistory: (farmId?: number, scope: "tenant" | "global" = "tenant") => {
    const params = new URLSearchParams({ scope });
    if (farmId != null) params.set("farm_id", String(farmId));
    return fetchJson(`/ai/mlops/governance/history?${params.toString()}`);
  },
  decideModelApproval: (modelId: string, payload: any) =>
    fetchJson(`/ai/mlops/governance/models/${encodeURIComponent(modelId)}/decide`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  promoteModel: (payload: any) =>
    fetchJson("/ai/mlops/governance/promote", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  rollbackModel: (payload: any) =>
    fetchJson("/ai/mlops/governance/rollback", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};

