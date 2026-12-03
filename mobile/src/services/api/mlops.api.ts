import apiClient from './client';

export interface MLOpsOverviewResponse {
  status: string;
  farm_id: number;
  counts: {
    registered_datasets: number;
    managed_dataset_versions: number;
    eligible_datasets: number;
    active_training_jobs: number;
    completed_training_jobs: number;
    pending_feedback: number;
    pending_active_learning_candidates: number;
    experimental_models: number;
    approved_models: number;
  };
  models: Array<{
    model_id: string;
    model_name: string;
    domain: string;
    version: string;
    is_synthetic: boolean;
    lifecycle_status: string;
    deployment_status: string;
  }>;
  shadow_inference_enabled_by_default: boolean;
  automated_retraining_scheduling_enabled: boolean;
  governance_notice: string;
  timestamp: string;
}

export const mlopsApi = {
  async getOverview(farmId?: number): Promise<MLOpsOverviewResponse> {
    const qs = farmId != null ? `?farm_id=${farmId}` : '';
    const response = await apiClient.get<MLOpsOverviewResponse>(`/ai/mlops/overview${qs}`);
    return response.data;
  },

  async getTrainingJobs(limit: number = 20, farmId?: number): Promise<any> {
    const fqs = farmId != null ? `&farm_id=${farmId}` : '';
    const response = await apiClient.get(`/ai/mlops/training/jobs?limit=${limit}${fqs}`);
    return response.data;
  },

  async getPendingReviewCandidates(limit: number = 20, farmId?: number): Promise<any> {
    const fqs = farmId != null ? `&farm_id=${farmId}` : '';
    const response = await apiClient.get(
      `/ai/mlops/active-learning/candidates?review_status=PENDING&limit=${limit}${fqs}`
    );
    return response.data;
  },

  async getDatasets(limit: number = 20, farmId?: number): Promise<any> {
    const fqs = farmId != null ? `&farm_id=${farmId}` : '';
    const response = await apiClient.get(`/ai/mlops/datasets?limit=${limit}${fqs}`);
    return response.data;
  },

  async getGovernanceHistory(limit: number = 20, farmId?: number): Promise<any> {
    const fqs = farmId != null ? `&farm_id=${farmId}` : '';
    const response = await apiClient.get(`/ai/mlops/governance/history?limit=${limit}${fqs}`);
    return response.data;
  },
};
