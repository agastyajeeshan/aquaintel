import test from "node:test";
import assert from "node:assert/strict";

// Helper functions matching frontend safety rules in DiseaseIntelligence.tsx and Ponds.tsx
export function getRiskLevelBadgeClass(riskLevel: string, isAssessed?: boolean): string {
  if (riskLevel === "UNKNOWN" || isAssessed === false) {
    return "badge-unassessed-neutral";
  }
  if (riskLevel === "HIGH" || riskLevel === "CRITICAL") {
    return "badge-soft-danger";
  }
  if (riskLevel === "MEDIUM") {
    return "badge-soft-warning";
  }
  return "badge-soft-success";
}

export function formatRiskDisplay(riskLevel: string, riskScore: number, isAssessed?: boolean): string {
  if (riskLevel === "UNKNOWN" || isAssessed === false) {
    return "UNKNOWN (UNASSESSED)";
  }
  return `${riskLevel} (${riskScore}%)`;
}

export function getTelemetryBadgeConfig(
  isSimulated: boolean,
  dataQualityStatus: string
): { label: string; badgeClass: string } {
  if (isSimulated) {
    return { label: "SIMULATED RISK", badgeClass: "badge-soft-warning" };
  }
  if (dataQualityStatus === "SUFFICIENT_DATA") {
    return { label: "GENUINE TELEMETRY", badgeClass: "badge-soft-success" };
  }
  if (dataQualityStatus === "STALE_DATA") {
    return { label: "STALE TELEMETRY", badgeClass: "badge-soft-warning" };
  }
  return { label: "INSUFFICIENT DATA", badgeClass: "badge-soft-danger" };
}

export function isActuatorControlPermitted(
  dataQualityStatus: string,
  isStale: boolean,
  dataCompleteness: string,
  dataFreshness: string
): boolean {
  return (
    dataQualityStatus === "SUFFICIENT_DATA" &&
    !isStale &&
    dataCompleteness === "COMPLETE" &&
    (dataFreshness === "FRESH" || dataFreshness === "ACCEPTABLE")
  );
}

test("UNKNOWN risk-state must NEVER receive a green badge or low-risk styling", () => {
  const badgeClass = getRiskLevelBadgeClass("UNKNOWN", false);
  assert.notEqual(badgeClass, "badge-soft-success", "UNKNOWN must not render green success badge");
  assert.equal(badgeClass, "badge-unassessed-neutral");

  const display = formatRiskDisplay("UNKNOWN", 0, false);
  assert.equal(display, "UNKNOWN (UNASSESSED)");
  assert.ok(!display.includes("0%"), "UNKNOWN must not render fabricated 0% risk score");
});

test("Stale telemetry is clearly distinguished from genuine live telemetry", () => {
  const freshConfig = getTelemetryBadgeConfig(false, "SUFFICIENT_DATA");
  assert.equal(freshConfig.label, "GENUINE TELEMETRY");
  assert.equal(freshConfig.badgeClass, "badge-soft-success");

  const staleConfig = getTelemetryBadgeConfig(false, "STALE_DATA");
  assert.equal(staleConfig.label, "STALE TELEMETRY");
  assert.equal(staleConfig.badgeClass, "badge-soft-warning");

  const insufficientConfig = getTelemetryBadgeConfig(false, "INSUFFICIENT_DATA");
  assert.equal(insufficientConfig.label, "INSUFFICIENT DATA");
  assert.equal(insufficientConfig.badgeClass, "badge-soft-danger");
});

test("Simulation mode is visibly flagged and cannot be claimed as genuine telemetry", () => {
  const simConfig = getTelemetryBadgeConfig(true, "SYNTHETIC_SIMULATION");
  assert.equal(simConfig.label, "SIMULATED RISK");
  assert.equal(simConfig.badgeClass, "badge-soft-warning");
});

test("Actuator control safety: stale, expired, or missing telemetry blocks automated control", () => {
  // Fresh live data -> authorized
  assert.equal(isActuatorControlPermitted("SUFFICIENT_DATA", false, "COMPLETE", "FRESH"), true);
  assert.equal(isActuatorControlPermitted("SUFFICIENT_DATA", false, "COMPLETE", "ACCEPTABLE"), true);

  // Stale data -> BLOCKED
  assert.equal(isActuatorControlPermitted("STALE_DATA", true, "COMPLETE", "STALE"), false);

  // Missing data -> BLOCKED
  assert.equal(isActuatorControlPermitted("INSUFFICIENT_DATA", false, "INCOMPLETE", "UNAVAILABLE"), false);

  // Invalid data -> BLOCKED
  assert.equal(isActuatorControlPermitted("INVALID_DATA", false, "INVALID", "UNAVAILABLE"), false);
});
