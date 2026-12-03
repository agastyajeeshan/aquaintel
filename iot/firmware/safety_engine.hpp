#ifndef AQUAINTEL_SAFETY_ENGINE_HPP
#define AQUAINTEL_SAFETY_ENGINE_HPP

#include <cstdint>
#include <cstddef>
#include <cstring>

namespace AquaIntel {

// ----------------------------------------------------------------------------
// Protocol and Policy Version Metadata
// ----------------------------------------------------------------------------
constexpr const char* PROTOCOL_VERSION = "2.0";
constexpr const char* POLICY_VERSION   = "1.1";

// ----------------------------------------------------------------------------
// Biological & Electrical Safety Limits (Litopenaeus vannamei)
// Harmonized Authoritative Safety Contract
// ----------------------------------------------------------------------------
constexpr float DO_CRITICAL_CUTOFF_MG_L = 3.0f; // Critical hypoxia: force aeration ON, halt feed
constexpr float DO_AERATOR_LOCKOUT_MG_L = 3.8f; // Hard safety lockout: aerator STOP strictly forbidden
constexpr float DO_AERATOR_ADVISORY_MG_L= 4.8f; // Operational advisory: aerator STOP held unless full redundancy
constexpr float DO_SAFE_TARGET_MG_L     = 5.5f; // Safe hysteresis target: aerators maintain run until 5.5 reached
constexpr float FEEDER_MIN_DO_MG_L      = 4.5f; // Feeder DO minimum: feeding prohibited below 4.5 mg/L
constexpr float FEEDER_MIN_TEMP_C       = 25.0f;// Feeder temp min: optimal metabolic band
constexpr float FEEDER_MAX_TEMP_C       = 33.5f;// Feeder temp max: thermal stress ceiling
constexpr float FEEDER_MAX_TAN_MG_L     = 0.15f;// Total Ammonia Nitrogen safety ceiling
constexpr float FEEDER_MAX_NH3_N_MG_L   = 0.05f;// Toxic un-ionized ammonia ceiling

// Sensor & Actuator Timers (milliseconds)
constexpr uint32_t DO_MAX_AGE_MS          = 300000; // 5 minutes max observation age
constexpr uint32_t PROVENANCE_MAX_AGE_MS  = 300000; // 5 minutes max cloud telemetry age
constexpr uint32_t MIN_MOTOR_RUNTIME_MS   = 600000; // 10 minutes anti-cycle minimum run
constexpr uint32_t MIN_MOTOR_OFFTIME_MS   = 300000; // 5 minutes anti-cycle minimum cooldown

// ----------------------------------------------------------------------------
// State Machine Enums
// ----------------------------------------------------------------------------
enum class SensorValidity : uint8_t {
    UNINITIALIZED = 0,
    VALID         = 1,
    STALE         = 2,
    DISCONNECTED  = 3,
    SENSOR_ERROR  = 4,
    OUT_OF_RANGE  = 5
};

enum class CommandStatus : uint8_t {
    RECEIVED      = 0,
    VALIDATED     = 1,
    REJECTED      = 2,
    AUTHORIZED    = 3,
    EXECUTED      = 4,
    FAILED        = 5,
    EXPIRED       = 6
};

// ----------------------------------------------------------------------------
// Actuator Output Verification States (Hardware Boundary)
// ----------------------------------------------------------------------------
enum class ActuatorVerificationState : uint8_t {
    OUTPUT_REQUESTED        = 0, // Command received and authorized by safety gate
    RELAY_SWITCHED          = 1, // GPIO pin state transitioned to energize coil
    CONTACTOR_CONFIRMED     = 2, // Auxiliary NO contact closure confirmed (requires wiring)
    MOTOR_CURRENT_CONFIRMED = 3, // Current transformer reports FLA current draw (requires CT)
    PHYSICALLY_VERIFIED     = 4  // Both contactor and current actively verified
};

// ----------------------------------------------------------------------------
// Cloud Water Quality Provenance Telemetry Assertion
// ----------------------------------------------------------------------------
struct WaterQualityAssertion {
    uint64_t assertion_seq = 0;
    uint32_t assertion_timestamp = 0; // Unix epoch or relative monotonic ms
    float tan_mg_l = 0.0f;
    float salinity_ppt = 0.0f;
    float ph = 7.5f;
    float calculated_nh3_n_mg_l = 0.0f;
    bool is_valid = false;
    uint8_t auth_tag[16] = {0};

    // Extended provenance fields
    uint32_t measurement_timestamp = 0;
    char farm_id[32] = "farm-01";
    uint32_t pond_id = 1;
    char device_id[32] = "ESP32-P01";
    char source_id[32] = "SENSORS";
    char tan_unit[8] = "mg/L";
    float temperature_c = 28.0f;
    char temperature_unit[8] = "C";
    char salinity_unit[8] = "ppt";
    char nh3_unit[8] = "mg/L";
    char calculation_method[32] = "EMERSON_1975";
    char policy_version[16] = "1.1";
    bool is_simulated = false;
};

// ----------------------------------------------------------------------------
// Persistent Sequence Tracker Interface (NVS / Memory / Disk)
// ----------------------------------------------------------------------------
class ISequenceTracker {
public:
    virtual ~ISequenceTracker() = default;
    virtual bool getPersistedSequence(uint64_t& out_seq) = 0;
    virtual bool persistSequence(uint64_t seq) = 0;
    virtual bool isStorageHealthy() const = 0;
};

// ----------------------------------------------------------------------------
// Safety Evaluation Decision Structure
// ----------------------------------------------------------------------------
struct SafetyDecision {
    bool is_authorized;
    const char* status_code;
    const char* rejection_reason;
};

// ----------------------------------------------------------------------------
// AES-128-CCM Authenticated Encryption & Decryption
// ----------------------------------------------------------------------------
class CryptoEngine {
public:
    static constexpr size_t KEY_SIZE   = 16;
    static constexpr size_t NONCE_SIZE = 12;
    static constexpr size_t TAG_SIZE   = 16;

    // Verifies and decrypts an AES-128-CCM envelope
    static bool verifyAndDecrypt(
        const uint8_t* key,
        const uint8_t* nonce, size_t nonce_len,
        const uint8_t* aad, size_t aad_len,
        const uint8_t* ciphertext, size_t ciphertext_len,
        const uint8_t* tag, size_t tag_len,
        uint8_t* plaintext_out
    );

    // Encrypts and tags an AES-128-CCM envelope
    static bool encryptAndTag(
        const uint8_t* key,
        const uint8_t* nonce, size_t nonce_len,
        const uint8_t* aad, size_t aad_len,
        const uint8_t* plaintext, size_t plaintext_len,
        uint8_t* ciphertext_out,
        uint8_t* tag_out, size_t tag_len
    );

    // Computes deterministic 4-byte device prefix (SHA-256 slice)
    static bool computeDevicePrefix(const char* device_id, uint8_t prefix_out[4]);
};

// ----------------------------------------------------------------------------
// Core Pre-Actuation Safety Function
// ----------------------------------------------------------------------------
SafetyDecision evaluateActuatorSafety(
    const char* equipment_type,
    const char* action,
    const char* target_state,
    float current_do,
    SensorValidity do_validity,
    uint32_t do_sample_age_ms,
    bool manual_switch_engaged,
    bool motor_fault_active,
    bool aerator_currently_running,
    uint32_t aerator_runtime_ms,
    uint32_t motor_offtime_ms,
    const WaterQualityAssertion* cloud_provenance = nullptr,
    uint32_t current_time_ms = 0
);

const char* validityToString(SensorValidity v);

} // namespace AquaIntel

#endif // AQUAINTEL_SAFETY_ENGINE_HPP
