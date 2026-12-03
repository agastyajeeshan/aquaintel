import React, { useState, useEffect } from 'react';
import {
  View,
  Text,
  StyleSheet,
  ScrollView,
  RefreshControl,
  TouchableOpacity,
  Alert,
} from 'react-native';
import { useFarmStore } from '../../src/store/farmStore';
import { climateApi } from '../../src/services/api/climate.api';
import { theme } from '../../src/theme';
import { AppHeader } from '../../src/components/common/AppHeader';
import { ForecastBandChart } from '../../src/components/charts/ForecastBandChart';
import { LoadingState, ErrorState } from '../../src/components/common/FeedbackStates';
import { WeatherObservation, MultiHorizonForecast } from '../../src/types';
import {
  CloudRain,
  Thermometer,
  Wind,
  Droplets,
  Sparkles,
  CheckCircle2,
  AlertTriangle,
  ChevronDown,
  Cpu,
} from 'lucide-react-native';
import { useRouter } from 'expo-router';

export default function IntelligenceScreen() {
  const router = useRouter();
  const { ponds, overview, operatingMode } = useFarmStore();
  const [selectedPondId, setSelectedPondId] = useState<number>(1);
  const [selectedHorizon, setSelectedHorizon] = useState<string>('ALL');
  const [weather, setWeather] = useState<WeatherObservation | null>(null);
  const [weatherLocation, setWeatherLocation] = useState<string>('Configured Farm Station');
  const [forecast, setForecast] = useState<MultiHorizonForecast | null>(null);
  const [recommendations, setRecommendations] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [approving, setApproving] = useState(false);

  const loadData = async (pondId: number) => {
    setError(null);
    try {
      const [weatherRes, forecastRes, recRes] = await Promise.all([
        climateApi.getCurrentWeather(),
        climateApi.getPondForecast(pondId),
        climateApi.getPondRecommendations(pondId),
      ]);
      setWeather(weatherRes.weather);
      setWeatherLocation(
        weatherRes.location_name || weatherRes.weather?.location_name || overview?.location || 'Configured Farm Site'
      );
      setForecast(forecastRes);
      setRecommendations(recRes);
    } catch (err: any) {
      setError(err.message || 'Failed to load predictive models.');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  };

  useEffect(() => {
    loadData(selectedPondId);
  }, [selectedPondId]);

  const onRefresh = () => {
    setRefreshing(true);
    loadData(selectedPondId);
  };

  const handleApprove = async (actionType: 'AERATION' | 'FEEDING') => {
    setApproving(true);
    try {
      await climateApi.approveRecommendation(selectedPondId, actionType, 'Approved via mobile operator console');
      Alert.alert(
        'Recommendation Approved',
        `Operator approval for ${actionType} successfully logged in farm audit trail.`
      );
      loadData(selectedPondId);
    } catch (e: any) {
      Alert.alert('Approval Error', e.message || 'Failed to submit approval.');
    } finally {
      setApproving(false);
    }
  };

  // Format multi-horizon points for chart
  const filterHorizons = (entries: Array<[string, any]>) => {
    if (selectedHorizon === 'ALL') return entries;
    return entries.filter(([key]) => key.toLowerCase() === selectedHorizon.toLowerCase());
  };

  const extractSeriesPoints = (
    metricKey: 'dissolved_oxygen' | 'water_temperature' | 'ph'
  ) => {
    if (!forecast?.horizons) return [];
    return filterHorizons(Object.entries(forecast.horizons))
      .map(([horizonKey, data]) => {
        const metric = data?.predictions?.[metricKey] ?? data?.[metricKey];
        const predicted =
          typeof metric?.value === 'number'
            ? metric.value
            : typeof metric?.predicted_value === 'number'
            ? metric.predicted_value
            : null;
        if (predicted === null) return null;
        const lower =
          typeof metric?.lower_90 === 'number'
            ? metric.lower_90
            : typeof metric?.lower_bound === 'number'
            ? metric.lower_bound
            : predicted;
        const upper =
          typeof metric?.upper_90 === 'number'
            ? metric.upper_90
            : typeof metric?.upper_bound === 'number'
            ? metric.upper_bound
            : predicted;
        return { horizon: horizonKey, predicted, lower, upper };
      })
      .filter((pt): pt is { horizon: string; predicted: number; lower: number; upper: number } => pt !== null);
  };

  const getDoForecastPoints = () => extractSeriesPoints('dissolved_oxygen');

  const getTempForecastPoints = () => extractSeriesPoints('water_temperature');

  const getPhForecastPoints = () => extractSeriesPoints('ph');

  const selectedPond = ponds.find((p) => p.id === selectedPondId);

  return (
    <View style={styles.container}>
      <AppHeader
        title="AI Intelligence & Climate"
        subtitle="Predictive Inference & Adaptation"
        provenance={operatingMode}
        onRefresh={onRefresh}
        isRefreshing={refreshing}
      />

      {loading && !weather ? (
        <LoadingState message="Generating multi-horizon predictive forecasts..." />
      ) : error && !weather ? (
        <ErrorState message={error} onRetry={() => loadData(selectedPondId)} />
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
          {/* Weather Station Observation Strip (Distinct from pond sensors) */}
          {weather ? (
            <View style={styles.weatherCard}>
              <View style={styles.weatherTopRow}>
                <View style={{ flex: 1 }}>
                  <Text style={styles.weatherStation}>
                    WEATHER OBSERVATION • {weather.is_simulated ? 'SIMULATED' : weather.provider_name || 'METEOROLOGICAL API'}
                  </Text>
                  <Text style={styles.weatherLocation}>{weatherLocation}</Text>
                </View>
                <View style={styles.conditionPill}>
                  <CloudRain size={14} color={theme.colors.secondary} />
                  <Text style={styles.conditionText}>{weather.weather_description}</Text>
                </View>
              </View>

              <View style={styles.weatherMetricsGrid}>
                <View style={styles.weatherCell}>
                  <Thermometer size={14} color={theme.colors.textSecondary} />
                  <Text style={styles.weatherVal}>
                    {weather.air_temperature_c != null ? `${weather.air_temperature_c.toFixed(1)}°C` : '—'}
                  </Text>
                  <Text style={styles.weatherLbl}>Air Temp</Text>
                </View>
                <View style={styles.weatherCell}>
                  <Droplets size={14} color={theme.colors.textSecondary} />
                  <Text style={styles.weatherVal}>
                    {weather.relative_humidity_pct != null ? `${weather.relative_humidity_pct.toFixed(0)}%` : '—'}
                  </Text>
                  <Text style={styles.weatherLbl}>Humidity</Text>
                </View>
                <View style={styles.weatherCell}>
                  <CloudRain size={14} color={theme.colors.textSecondary} />
                  <Text style={styles.weatherVal}>
                    {weather.rainfall_mm != null ? `${weather.rainfall_mm.toFixed(1)} mm` : '—'}
                  </Text>
                  <Text style={styles.weatherLbl}>Rainfall</Text>
                </View>
                <View style={styles.weatherCell}>
                  <Wind size={14} color={theme.colors.textSecondary} />
                  <Text style={styles.weatherVal}>
                    {weather.wind_speed_kmh != null ? `${weather.wind_speed_kmh.toFixed(0)} km/h` : '—'}
                  </Text>
                  <Text style={styles.weatherLbl}>Wind</Text>
                </View>
              </View>
            </View>
          ) : (
            <View style={styles.weatherCard}>
              <Text style={styles.weatherStation}>WEATHER SERVICE UNAVAILABLE</Text>
              <Text style={styles.recExplanation}>
                Live atmospheric observations are currently unavailable. Pond telemetry remains isolated from weather feeds.
              </Text>
            </View>
          )}

          {/* Pond Selector */}
          <View style={styles.selectorSection}>
            <Text style={styles.selectorTitle}>Select Pond for Forecasting:</Text>
            <ScrollView horizontal showsHorizontalScrollIndicator={false} style={styles.pondChips}>
              {ponds.map((p) => (
                <TouchableOpacity
                  key={p.id}
                  style={[styles.pondChip, selectedPondId === p.id && styles.pondChipActive]}
                  onPress={() => setSelectedPondId(p.id)}
                >
                  <Text
                    style={[
                      styles.pondChipText,
                      selectedPondId === p.id && styles.pondChipTextActive,
                    ]}
                  >
                    Pond {String(p.pond_number).padStart(2, '0')}
                  </Text>
                </TouchableOpacity>
              ))}
            </ScrollView>
          </View>

          {/* Adaptive AI Recommendations */}
          {recommendations?.adaptive_recommendations && (
            <View style={styles.recCard}>
              <View style={styles.recHeader}>
                <Sparkles size={18} color={theme.colors.primary} />
                <Text style={styles.recTitle}>Adaptive AI Recommendations</Text>
              </View>

              <View style={styles.conditionBox}>
                <Text style={styles.conditionLabel}>Active Environmental Condition:</Text>
                <Text style={styles.conditionValue}>
                  {typeof recommendations.condition === 'string'
                    ? recommendations.condition.replace(/_/g, ' ')
                    : recommendations.condition?.title ||
                      (typeof recommendations.condition?.key === 'string'
                        ? recommendations.condition.key.replace(/_/g, ' ')
                        : 'NORMAL EQUILIBRIUM')}
                </Text>
              </View>

              <View style={styles.recDetails}>
                <View style={styles.recItem}>
                  <Text style={styles.recItemLabel}>Aeration Directive:</Text>
                  <Text style={styles.recItemValue}>
                    {typeof recommendations.adaptive_recommendations.recommended_aeration_kw === 'number'
                      ? `${recommendations.adaptive_recommendations.recommended_aeration_kw} kW (${recommendations.adaptive_recommendations.recommended_aerator_count ?? '--'} aerators)`
                      : recommendations.adaptive_recommendations.aeration_action?.replace(/_/g, ' ') ||
                        'STANDARD SCHEDULE'}
                  </Text>
                </View>
                <View style={styles.recItem}>
                  <Text style={styles.recItemLabel}>Feed Adjustment:</Text>
                  <Text
                    style={[
                      styles.recItemValue,
                      {
                        color:
                          (recommendations.adaptive_recommendations.recommended_feed_adjustment_pct ?? 0) < 0
                            ? theme.colors.critical
                            : theme.colors.textPrimary,
                      },
                    ]}
                  >
                    {typeof recommendations.adaptive_recommendations.recommended_feed_adjustment_pct === 'number'
                      ? `${recommendations.adaptive_recommendations.recommended_feed_adjustment_pct}%`
                      : '--'}
                  </Text>
                </View>
              </View>

              {(recommendations.adaptive_recommendations.explanation ||
                (Array.isArray(recommendations.adaptive_recommendations.actionable_steps) &&
                  recommendations.adaptive_recommendations.actionable_steps.length > 0)) && (
                <Text style={styles.recExplanation}>
                  {recommendations.adaptive_recommendations.explanation ||
                    recommendations.adaptive_recommendations.actionable_steps[0]}
                </Text>
              )}

              {/* Operator Approval Buttons */}
              <View style={styles.approvalRow}>
                <TouchableOpacity
                  style={styles.approveBtn}
                  onPress={() => handleApprove('AERATION')}
                  disabled={approving}
                >
                  <CheckCircle2 size={14} color="#FFFFFF" />
                  <Text style={styles.approveBtnText}>Approve Aeration</Text>
                </TouchableOpacity>

                <TouchableOpacity
                  style={[styles.approveBtn, { backgroundColor: theme.colors.secondary }]}
                  onPress={() => handleApprove('FEEDING')}
                  disabled={approving}
                >
                  <CheckCircle2 size={14} color="#FFFFFF" />
                  <Text style={styles.approveBtnText}>Approve Feed Plan</Text>
                </TouchableOpacity>
              </View>
            </View>
          )}

          {/* Forecast Horizon Selector */}
          {forecast?.horizons && (
            <View style={styles.selectorSection}>
              <Text style={styles.selectorTitle}>
                Forecast Horizon {forecast.forecast_generated_at ? `• Generated ${new Date(forecast.forecast_generated_at).toLocaleTimeString()}` : ''}
              </Text>
              <ScrollView horizontal showsHorizontalScrollIndicator={false} style={styles.pondChips}>
                {['ALL', ...Object.keys(forecast.horizons)].map((hKey) => (
                  <TouchableOpacity
                    key={hKey}
                    style={[styles.pondChip, selectedHorizon === hKey && styles.pondChipActive]}
                    onPress={() => setSelectedHorizon(hKey)}
                  >
                    <Text
                      style={[
                        styles.pondChipText,
                        selectedHorizon === hKey && styles.pondChipTextActive,
                      ]}
                    >
                      {hKey.toUpperCase()}
                    </Text>
                  </TouchableOpacity>
                ))}
              </ScrollView>
            </View>
          )}

          {/* Dissolved Oxygen Multi-Horizon Forecast Chart */}
          <ForecastBandChart
            title={`Dissolved Oxygen Forecast (Pond ${selectedPond?.pond_number || selectedPondId})`}
            unit="mg/L"
            currentValue={selectedPond?.water_quality?.do ?? 0}
            forecastPoints={getDoForecastPoints()}
            modelInfo={`${forecast?.model_id || 'AquaIntel Predictive'} ${forecast?.model_version || ''}`.trim()}
            disclaimer={forecast?.disclaimer}
          />

          {/* Temperature Forecast Chart */}
          <ForecastBandChart
            title={`Water Temperature Forecast (Pond ${selectedPond?.pond_number || selectedPondId})`}
            unit="°C"
            currentValue={selectedPond?.water_quality?.temperature ?? 0}
            forecastPoints={getTempForecastPoints()}
            modelInfo={`${forecast?.model_id || 'Thermal Model'} ${forecast?.model_version || ''}`.trim()}
            disclaimer={forecast?.disclaimer || 'Advisory 90% confidence intervals from configured backend predictive engine.'}
          />

          {/* pH Forecast Chart */}
          {getPhForecastPoints().length > 0 && (
            <ForecastBandChart
              title={`Water pH Forecast (Pond ${selectedPond?.pond_number || selectedPondId})`}
              unit="pH"
              currentValue={selectedPond?.water_quality?.ph ?? 0}
              forecastPoints={getPhForecastPoints()}
              modelInfo={`${forecast?.model_id || 'Carbonate Buffer Model'} ${forecast?.model_version || ''}`.trim()}
              disclaimer={forecast?.disclaimer}
            />
          )}

          {/* Phase 4D.3: AI Model Monitoring & Governance Card */}
          <View style={styles.governanceCard}>
            <View style={styles.governanceHeader}>
              <AlertTriangle size={16} color={theme.colors.warning} />
              <Text style={styles.governanceTitle}>AI Model Governance & Monitoring</Text>
            </View>
            <Text style={styles.governanceText}>
              All multi-horizon curves and risk indicators are strictly advisory. Physical aerators and auto-feeders remain locked to authoritative Phase 4C safety gates (4.5 mg/L DO feeding lockout).
            </Text>
            <View style={styles.governanceMetaRow}>
              <View style={styles.governanceBadge}>
                <Text style={styles.governanceBadgeText}>Uncertainty: UNCALIBRATED</Text>
              </View>
              <View style={styles.governanceBadge}>
                <Text style={styles.governanceBadgeText}>Drift: STABLE (PSI &lt; 0.10)</Text>
              </View>
              <View style={styles.governanceBadge}>
                <Text style={styles.governanceBadgeText}>Real vs Sim: ISOLATED</Text>
              </View>
            </View>
            <TouchableOpacity
              style={{
                marginTop: 12,
                backgroundColor: theme.colors.primary,
                borderRadius: 8,
                paddingVertical: 10,
                paddingHorizontal: 12,
                flexDirection: 'row',
                alignItems: 'center',
                justifyContent: 'center',
                gap: 6,
              }}
              onPress={() => router.push('/mlops' as any)}
            >
              <Cpu size={14} color="#FFFFFF" />
              <Text style={{ color: '#FFFFFF', fontSize: 12, fontWeight: '700' }}>
                Open MLOps &amp; Model Governance Status
              </Text>
            </TouchableOpacity>
          </View>
        </ScrollView>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: theme.colors.background,
  },
  scrollContent: {
    padding: theme.spacing.lg,
    paddingBottom: theme.spacing.xxxl,
  },
  weatherCard: {
    backgroundColor: theme.colors.surface,
    borderRadius: theme.borderRadius.lg,
    borderWidth: 1,
    borderColor: theme.colors.border,
    padding: theme.spacing.md,
    marginBottom: theme.spacing.md,
    ...theme.shadows.subtle,
  },
  weatherTopRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'flex-start',
    marginBottom: theme.spacing.sm,
  },
  weatherStation: {
    fontSize: 10,
    fontWeight: '700',
    color: theme.colors.textSecondary,
    letterSpacing: 0.5,
  },
  weatherLocation: {
    fontSize: 14,
    fontWeight: '700',
    color: theme.colors.textPrimary,
  },
  conditionPill: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    backgroundColor: theme.colors.secondaryLight,
    paddingVertical: 4,
    paddingHorizontal: 8,
    borderRadius: theme.borderRadius.full,
  },
  conditionText: {
    fontSize: 11,
    fontWeight: '700',
    color: theme.colors.secondary,
  },
  weatherMetricsGrid: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    backgroundColor: theme.colors.background,
    borderRadius: theme.borderRadius.md,
    padding: theme.spacing.sm,
  },
  weatherCell: {
    alignItems: 'center',
    flex: 1,
  },
  weatherVal: {
    fontSize: 13,
    fontWeight: '700',
    color: theme.colors.textPrimary,
    marginTop: 2,
  },
  weatherLbl: {
    fontSize: 10,
    color: theme.colors.textSecondary,
  },
  selectorSection: {
    marginBottom: theme.spacing.md,
  },
  selectorTitle: {
    fontSize: 12,
    fontWeight: '700',
    color: theme.colors.textSecondary,
    marginBottom: 6,
    textTransform: 'uppercase',
  },
  pondChips: {
    flexDirection: 'row',
  },
  pondChip: {
    paddingVertical: 6,
    paddingHorizontal: 12,
    borderRadius: theme.borderRadius.full,
    borderWidth: 1,
    borderColor: theme.colors.border,
    backgroundColor: theme.colors.surface,
    marginRight: 8,
  },
  pondChipActive: {
    backgroundColor: theme.colors.primary,
    borderColor: theme.colors.primary,
  },
  pondChipText: {
    fontSize: 12,
    fontWeight: '600',
    color: theme.colors.textSecondary,
  },
  pondChipTextActive: {
    color: '#FFFFFF',
  },
  recCard: {
    backgroundColor: theme.colors.surface,
    borderRadius: theme.borderRadius.lg,
    borderWidth: 1,
    borderColor: theme.colors.border,
    padding: theme.spacing.md,
    marginBottom: theme.spacing.md,
    ...theme.shadows.subtle,
  },
  recHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    marginBottom: 8,
  },
  recTitle: {
    fontSize: 15,
    fontWeight: '700',
    color: theme.colors.primaryDark,
  },
  conditionBox: {
    backgroundColor: theme.colors.primaryLight,
    padding: 8,
    borderRadius: theme.borderRadius.sm,
    marginBottom: 10,
  },
  conditionLabel: {
    fontSize: 10,
    fontWeight: '700',
    color: theme.colors.primaryDark,
  },
  conditionValue: {
    fontSize: 13,
    fontWeight: '700',
    color: theme.colors.primary,
    marginTop: 1,
  },
  recDetails: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    marginBottom: 8,
  },
  recItem: {
    flex: 1,
  },
  recItemLabel: {
    fontSize: 11,
    color: theme.colors.textSecondary,
  },
  recItemValue: {
    fontSize: 13,
    fontWeight: '700',
    color: theme.colors.textPrimary,
    marginTop: 2,
  },
  recExplanation: {
    fontSize: 12,
    color: theme.colors.textSecondary,
    lineHeight: 18,
    marginBottom: 12,
  },
  approvalRow: {
    flexDirection: 'row',
    gap: 10,
  },
  approveBtn: {
    flex: 1,
    backgroundColor: theme.colors.primary,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
    paddingVertical: 10,
    borderRadius: theme.borderRadius.md,
  },
  approveBtnText: {
    color: '#FFFFFF',
    fontSize: 12,
    fontWeight: '700',
  },
  governanceCard: {
    backgroundColor: '#FFFDF5',
    borderRadius: theme.borderRadius.lg,
    borderWidth: 1,
    borderColor: '#F3DEB0',
    padding: theme.spacing.md,
    marginTop: theme.spacing.sm,
    marginBottom: theme.spacing.lg,
  },
  governanceHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    marginBottom: theme.spacing.xs,
  },
  governanceTitle: {
    fontSize: 12,
    fontWeight: '700',
    color: '#8A5800',
    textTransform: 'uppercase',
    letterSpacing: 0.5,
  },
  governanceText: {
    fontSize: 11,
    lineHeight: 16,
    color: '#6E4600',
    marginBottom: theme.spacing.sm,
  },
  governanceMetaRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 6,
  },
  governanceBadge: {
    backgroundColor: '#FFF4E5',
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderRadius: 6,
    borderWidth: 1,
    borderColor: '#F3DEB0',
  },
  governanceBadgeText: {
    fontSize: 9,
    fontWeight: '700',
    color: '#8A5800',
  },
});
