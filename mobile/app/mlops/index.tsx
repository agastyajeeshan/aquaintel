import React, { useEffect, useState } from 'react';
import {
  View,
  Text,
  StyleSheet,
  ScrollView,
  RefreshControl,
  TouchableOpacity,
} from 'react-native';
import { useRouter } from 'expo-router';
import { mlopsApi, MLOpsOverviewResponse } from '../../src/services/api/mlops.api';
import { useFarmStore } from '../../src/store/farmStore';
import { theme } from '../../src/theme';
import { AppHeader } from '../../src/components/common/AppHeader';
import { LoadingState } from '../../src/components/common/FeedbackStates';
import {
  Cpu,
  ShieldCheck,
  AlertTriangle,
  Database,
  Activity,
  GitBranch,
  ArrowLeft,
} from 'lucide-react-native';

export default function MLOpsStatusScreen() {
  const router = useRouter();
  const { operatingMode, overview: farmOverview } = useFarmStore();
  const activeFarmId = operatingMode === 'LIVE' ? farmOverview?.farm_id : undefined;

  const [overview, setOverview] = useState<MLOpsOverviewResponse | null>(null);
  const [jobs, setJobs] = useState<any[]>([]);
  const [candidates, setCandidates] = useState<any[]>([]);
  const [datasets, setDatasets] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [authError, setAuthError] = useState<string | null>(null);
  const [generalError, setGeneralError] = useState<string | null>(null);

  const loadMLOpsState = async () => {
    setAuthError(null);
    setGeneralError(null);
    try {
      const [ov, tj, al, ds] = await Promise.all([
        mlopsApi.getOverview(activeFarmId),
        mlopsApi.getTrainingJobs(10, activeFarmId),
        mlopsApi.getPendingReviewCandidates(10, activeFarmId),
        mlopsApi.getDatasets(10, activeFarmId),
      ]);
      setOverview(ov);
      setJobs(tj?.jobs || []);
      setCandidates(al?.candidates || []);
      setDatasets(ds?.datasets || []);
    } catch (err: any) {
      if (err?.status === 401 || err?.status === 403) {
        setAuthError(
          err?.status === 401
            ? 'Authentication required (401): Please sign in to inspect farm MLOps telemetry.'
            : 'Access restricted (403): Your current role or demo session cannot view commercial MLOps details.'
        );
      } else {
        setGeneralError(err?.message || 'Unable to fetch MLOps governance status.');
      }
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  };

  useEffect(() => {
    loadMLOpsState();
  }, []);

  const onRefresh = () => {
    setRefreshing(true);
    loadMLOpsState();
  };

  const datasetsWithWarnings = datasets.filter(
    (d) => d.data_quality_status !== 'PASSED' || d.is_synthetic
  );

  return (
    <View style={styles.container}>
      <AppHeader
        title="Model Governance & MLOps"
        subtitle="Retraining, Active Learning & Quality"
        provenance={operatingMode}
        onRefresh={onRefresh}
        isRefreshing={refreshing}
      />

      {loading && !overview && !authError ? (
        <LoadingState message="Loading model governance & training telemetry..." />
      ) : (
        <ScrollView
          contentContainerStyle={styles.scrollContent}
          refreshControl={
            <RefreshControl
              refreshing={refreshing}
              onRefresh={onRefresh}
              tintColor={theme.colors.primary}
            />
          }
        >
          <TouchableOpacity style={styles.backRow} onPress={() => router.back()}>
            <ArrowLeft size={16} color={theme.colors.primary} />
            <Text style={styles.backText}>Back to AI Intelligence</Text>
          </TouchableOpacity>

          {authError && (
            <View style={styles.errorBox}>
              <AlertTriangle size={18} color="#991B1B" />
              <Text style={styles.errorText}>{authError}</Text>
            </View>
          )}

          {generalError && !authError && (
            <View style={styles.errorBox}>
              <AlertTriangle size={18} color="#991B1B" />
              <Text style={styles.errorText}>{generalError}</Text>
            </View>
          )}

          {overview && (
            <>
              {/* Governance Policy Notice */}
              <View style={styles.policyCard}>
                <View style={styles.cardTitleRow}>
                  <ShieldCheck size={16} color={theme.colors.primary} />
                  <Text style={styles.policyTitle}>Model Governance Status</Text>
                </View>
                <Text style={styles.policyText}>{overview.governance_notice}</Text>
                <View style={styles.kpiRow}>
                  <View style={styles.kpiCell}>
                    <Text style={styles.kpiVal}>{overview.counts.active_training_jobs}</Text>
                    <Text style={styles.kpiLbl}>Active Jobs</Text>
                  </View>
                  <View style={styles.kpiCell}>
                    <Text style={styles.kpiVal}>
                      {overview.counts.pending_active_learning_candidates}
                    </Text>
                    <Text style={styles.kpiLbl}>Pending Reviews</Text>
                  </View>
                  <View style={styles.kpiCell}>
                    <Text style={styles.kpiVal}>{overview.counts.approved_models}</Text>
                    <Text style={styles.kpiLbl}>Approved Models</Text>
                  </View>
                </View>
              </View>

              {/* Model Versions */}
              <View style={styles.sectionCard}>
                <View style={styles.cardTitleRow}>
                  <Cpu size={16} color={theme.colors.secondary} />
                  <Text style={styles.sectionTitle}>Model Versions &amp; Provenance</Text>
                </View>
                {overview.models.map((m) => (
                  <View key={`${m.model_id}-${m.version}`} style={styles.itemRow}>
                    <View style={{ flex: 1 }}>
                      <Text style={styles.itemTitle}>{m.model_id}</Text>
                      <Text style={styles.itemSub}>
                        {m.domain} • v{m.version} • {m.is_synthetic ? 'SYNTHETIC DEMO' : 'ADVISORY MODEL'}
                      </Text>
                    </View>
                    <View style={styles.statusPill}>
                      <Text style={styles.statusPillText}>{m.lifecycle_status}</Text>
                    </View>
                  </View>
                ))}
              </View>

              {/* Training Job Status */}
              <View style={styles.sectionCard}>
                <View style={styles.cardTitleRow}>
                  <GitBranch size={16} color={theme.colors.primary} />
                  <Text style={styles.sectionTitle}>Training Job Status</Text>
                </View>
                {jobs.length === 0 ? (
                  <Text style={styles.emptyText}>No retraining jobs recorded on this farm.</Text>
                ) : (
                  jobs.map((j) => (
                    <View key={j.job_id} style={styles.itemRow}>
                      <View style={{ flex: 1 }}>
                        <Text style={styles.itemTitle}>{j.job_id}</Text>
                        <Text style={styles.itemSub}>
                          {j.domain} • {j.progress_pct != null ? `${j.progress_pct}%` : 'Progress N/A'}
                        </Text>
                      </View>
                      <View style={styles.statusPill}>
                        <Text style={styles.statusPillText}>{j.status}</Text>
                      </View>
                    </View>
                  ))
                )}
              </View>

              {/* Pending Observation Reviews (Active Learning) */}
              <View style={styles.sectionCard}>
                <View style={styles.cardTitleRow}>
                  <Activity size={16} color={theme.colors.secondary} />
                  <Text style={styles.sectionTitle}>Pending Active Learning Reviews</Text>
                </View>
                {candidates.length === 0 ? (
                  <Text style={styles.emptyText}>No pending active learning observations.</Text>
                ) : (
                  candidates.map((c) => (
                    <View key={c.candidate_id} style={styles.itemRow}>
                      <View style={{ flex: 1 }}>
                        <Text style={styles.itemTitle}>
                          {c.candidate_id} ({c.domain})
                        </Text>
                        <Text style={styles.itemSub}>
                          {c.selection_strategy} • {c.uncertainty_classification}
                        </Text>
                      </View>
                      <View style={styles.statusPill}>
                        <Text style={styles.statusPillText}>P{c.review_priority}</Text>
                      </View>
                    </View>
                  ))
                )}
              </View>

              {/* Data Quality Warnings */}
              <View style={styles.sectionCard}>
                <View style={styles.cardTitleRow}>
                  <Database size={16} color="#B45309" />
                  <Text style={styles.sectionTitle}>Data Quality &amp; Provenance Notices</Text>
                </View>
                {datasetsWithWarnings.length === 0 ? (
                  <Text style={styles.emptyText}>No managed farm dataset quality warnings detected.</Text>
                ) : (
                  datasetsWithWarnings.map((d) => (
                    <View key={d.version_id} style={styles.itemRow}>
                      <View style={{ flex: 1 }}>
                        <Text style={styles.itemTitle}>{d.dataset_name}</Text>
                        <Text style={styles.itemSub}>
                          v{d.version} • Quality: {d.data_quality_status} • {d.is_synthetic ? 'SYNTHETIC' : d.provenance_classification}
                        </Text>
                      </View>
                    </View>
                  ))
                )}
              </View>
            </>
          )}
        </ScrollView>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: theme.colors.background },
  scrollContent: { padding: theme.spacing.lg, paddingBottom: theme.spacing.xxxl },
  backRow: { flexDirection: 'row', alignItems: 'center', gap: 6, marginBottom: 12 },
  backText: { color: theme.colors.primary, fontSize: 13, fontWeight: '700' },
  errorBox: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    backgroundColor: '#FEF2F2',
    borderColor: '#FECACA',
    borderWidth: 1,
    borderRadius: theme.borderRadius.md,
    padding: 12,
    marginBottom: 14,
  },
  errorText: { flex: 1, color: '#991B1B', fontSize: 12, fontWeight: '600' },
  policyCard: {
    backgroundColor: '#F2F7F4',
    borderColor: '#CFE2D6',
    borderWidth: 1,
    borderRadius: theme.borderRadius.lg,
    padding: theme.spacing.md,
    marginBottom: theme.spacing.md,
  },
  cardTitleRow: { flexDirection: 'row', alignItems: 'center', gap: 6, marginBottom: 8 },
  policyTitle: { fontSize: 13, fontWeight: '700', color: '#172820' },
  policyText: { fontSize: 11, color: '#2B4337', lineHeight: 16, marginBottom: 10 },
  kpiRow: { flexDirection: 'row', justifyContent: 'space-between', gap: 8 },
  kpiCell: {
    flex: 1,
    backgroundColor: '#FFFFFF',
    padding: 10,
    borderRadius: theme.borderRadius.md,
    alignItems: 'center',
  },
  kpiVal: { fontSize: 18, fontWeight: '800', color: '#172820' },
  kpiLbl: { fontSize: 10, color: theme.colors.textSecondary, marginTop: 2 },
  sectionCard: {
    backgroundColor: theme.colors.surface,
    borderColor: theme.colors.border,
    borderWidth: 1,
    borderRadius: theme.borderRadius.lg,
    padding: theme.spacing.md,
    marginBottom: theme.spacing.md,
  },
  sectionTitle: { fontSize: 13, fontWeight: '700', color: theme.colors.textPrimary },
  itemRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingVertical: 8,
    borderBottomWidth: 1,
    borderBottomColor: '#F0F4F1',
  },
  itemTitle: { fontSize: 12, fontWeight: '700', color: theme.colors.textPrimary },
  itemSub: { fontSize: 11, color: theme.colors.textSecondary, marginTop: 2 },
  statusPill: {
    backgroundColor: '#E3F3E9',
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderRadius: 6,
  },
  statusPillText: { fontSize: 10, fontWeight: '700', color: '#174D39' },
  emptyText: { fontSize: 12, color: theme.colors.textSecondary, paddingVertical: 8 },
});
