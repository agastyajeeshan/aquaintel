#include "safety_engine.hpp"

#if defined(ESP32) || defined(ARDUINO_ARCH_ESP32)
#include "mbedtls/ccm.h"
#include "mbedtls/sha256.h"
#else
#include <CommonCrypto/CommonCryptor.h>
#include <CommonCrypto/CommonDigest.h>
#include <vector>
#endif

namespace AquaIntel {

const char* validityToString(SensorValidity v) {
    switch (v) {
        case SensorValidity::UNINITIALIZED: return "UNINITIALIZED";
        case SensorValidity::VALID:         return "VALID";
        case SensorValidity::STALE:         return "STALE";
        case SensorValidity::DISCONNECTED:  return "DISCONNECTED";
        case SensorValidity::SENSOR_ERROR:  return "SENSOR_ERROR";
        case SensorValidity::OUT_OF_RANGE:  return "OUT_OF_RANGE";
        default:                            return "UNKNOWN";
    }
}

// ----------------------------------------------------------------------------
// CryptoEngine Implementation
// ----------------------------------------------------------------------------
#if defined(ESP32) || defined(ARDUINO_ARCH_ESP32)

bool CryptoEngine::verifyAndDecrypt(
    const uint8_t* key,
    const uint8_t* nonce, size_t nonce_len,
    const uint8_t* aad, size_t aad_len,
    const uint8_t* ciphertext, size_t ciphertext_len,
    const uint8_t* tag, size_t tag_len,
    uint8_t* plaintext_out
) {
    if (!key || !nonce || !tag || nonce_len != NONCE_SIZE || tag_len != TAG_SIZE) {
        return false;
    }
    mbedtls_ccm_context ctx;
    mbedtls_ccm_init(&ctx);
    if (mbedtls_ccm_setkey(&ctx, MBEDTLS_CIPHER_ID_AES, key, 128) != 0) {
        mbedtls_ccm_free(&ctx);
        return false;
    }

    int ret = mbedtls_ccm_auth_decrypt(
        &ctx,
        ciphertext_len,
        nonce, nonce_len,
        aad, aad_len,
        ciphertext,
        plaintext_out,
        tag, tag_len
    );
    mbedtls_ccm_free(&ctx);
    return (ret == 0);
}

bool CryptoEngine::encryptAndTag(
    const uint8_t* key,
    const uint8_t* nonce, size_t nonce_len,
    const uint8_t* aad, size_t aad_len,
    const uint8_t* plaintext, size_t plaintext_len,
    uint8_t* ciphertext_out,
    uint8_t* tag_out, size_t tag_len
) {
    if (!key || !nonce || !tag_out || nonce_len != NONCE_SIZE || tag_len != TAG_SIZE) {
        return false;
    }
    mbedtls_ccm_context ctx;
    mbedtls_ccm_init(&ctx);
    if (mbedtls_ccm_setkey(&ctx, MBEDTLS_CIPHER_ID_AES, key, 128) != 0) {
        mbedtls_ccm_free(&ctx);
        return false;
    }

    int ret = mbedtls_ccm_encrypt_and_tag(
        &ctx,
        plaintext_len,
        nonce, nonce_len,
        aad, aad_len,
        plaintext,
        ciphertext_out,
        tag_out, tag_len
    );
    mbedtls_ccm_free(&ctx);
    return (ret == 0);
}

#else

// ----------------------------------------------------------------------------
// Host-side RFC 3610 AES-128-CCM implementation using CommonCrypto AES-ECB
// ----------------------------------------------------------------------------
static bool aes128_ecb_encrypt_block(const uint8_t* key, const uint8_t in[16], uint8_t out[16]) {
    size_t numBytes = 0;
    CCCryptorStatus status = CCCrypt(
        kCCEncrypt,
        kCCAlgorithmAES128,
        kCCOptionECBMode,
        key, 16,
        nullptr,
        in, 16,
        out, 16,
        &numBytes
    );
    return (status == kCCSuccess && numBytes == 16);
}

static void xor_block(uint8_t* dst, const uint8_t* src) {
    for (int i = 0; i < 16; ++i) dst[i] ^= src[i];
}

bool CryptoEngine::encryptAndTag(
    const uint8_t* key,
    const uint8_t* nonce, size_t nonce_len,
    const uint8_t* aad, size_t aad_len,
    const uint8_t* plaintext, size_t plaintext_len,
    uint8_t* ciphertext_out,
    uint8_t* tag_out, size_t tag_len
) {
    if (!key || !nonce || !tag_out || nonce_len != NONCE_SIZE || tag_len != TAG_SIZE) {
        return false;
    }

    // RFC 3610 Formatting
    // Nonce length 12 -> L = 15 - 12 = 3 (3 octets for payload length)
    // Flags for B_0: Reserved (0) | Adata (1 if aad_len > 0) | ((M - 2)/2 << 3) | (L - 1)
    // M = 16 -> (16 - 2)/2 = 7 -> 7 << 3 = 56 (0x38). L = 3 -> L - 1 = 2.
    uint8_t b0[16] = {0};
    uint8_t flags = (aad_len > 0 ? 0x40 : 0x00) | (7 << 3) | (3 - 1);
    b0[0] = flags;
    std::memcpy(&b0[1], nonce, 12);
    b0[13] = static_cast<uint8_t>((plaintext_len >> 16) & 0xFF);
    b0[14] = static_cast<uint8_t>((plaintext_len >> 8) & 0xFF);
    b0[15] = static_cast<uint8_t>(plaintext_len & 0xFF);

    // CBC-MAC initialization
    uint8_t x[16] = {0};
    if (!aes128_ecb_encrypt_block(key, b0, x)) return false;

    // Process AAD if present
    if (aad_len > 0) {
        std::vector<uint8_t> a_data;
        if (aad_len < 0xFF00) {
            a_data.push_back(static_cast<uint8_t>((aad_len >> 8) & 0xFF));
            a_data.push_back(static_cast<uint8_t>(aad_len & 0xFF));
        } else {
            a_data.push_back(0xFF);
            a_data.push_back(0xFE);
            for (int shift = 24; shift >= 0; shift -= 8) {
                a_data.push_back(static_cast<uint8_t>((aad_len >> shift) & 0xFF));
            }
        }
        a_data.insert(a_data.end(), aad, aad + aad_len);
        while (a_data.size() % 16 != 0) {
            a_data.push_back(0x00);
        }
        for (size_t i = 0; i < a_data.size(); i += 16) {
            xor_block(x, &a_data[i]);
            if (!aes128_ecb_encrypt_block(key, x, x)) return false;
        }
    }

    // Process Plaintext in CBC-MAC
    size_t pt_offset = 0;
    while (pt_offset < plaintext_len) {
        uint8_t blk[16] = {0};
        size_t chunk = (plaintext_len - pt_offset > 16) ? 16 : (plaintext_len - pt_offset);
        std::memcpy(blk, plaintext + pt_offset, chunk);
        xor_block(x, blk);
        if (!aes128_ecb_encrypt_block(key, x, x)) return false;
        pt_offset += 16;
    }

    // CTR mode keystream generation
    // A_0 block for tag encryption: Flags = (L - 1) = 2
    uint8_t a0[16] = {0};
    a0[0] = 0x02;
    std::memcpy(&a0[1], nonce, 12);
    // a0[13..15] = 0 (counter 0)
    uint8_t s0[16] = {0};
    if (!aes128_ecb_encrypt_block(key, a0, s0)) return false;

    // Compute Tag: T = X XOR S_0
    for (size_t i = 0; i < 16; ++i) {
        tag_out[i] = x[i] ^ s0[i];
    }

    // Encrypt payload blocks A_1, A_2, ...
    uint32_t counter = 1;
    pt_offset = 0;
    while (pt_offset < plaintext_len) {
        uint8_t ai[16] = {0};
        ai[0] = 0x02;
        std::memcpy(&ai[1], nonce, 12);
        ai[13] = static_cast<uint8_t>((counter >> 16) & 0xFF);
        ai[14] = static_cast<uint8_t>((counter >> 8) & 0xFF);
        ai[15] = static_cast<uint8_t>(counter & 0xFF);

        uint8_t si[16] = {0};
        if (!aes128_ecb_encrypt_block(key, ai, si)) return false;

        size_t chunk = (plaintext_len - pt_offset > 16) ? 16 : (plaintext_len - pt_offset);
        for (size_t i = 0; i < chunk; ++i) {
            ciphertext_out[pt_offset + i] = plaintext[pt_offset + i] ^ si[i];
        }
        pt_offset += chunk;
        counter++;
    }

    return true;
}

bool CryptoEngine::verifyAndDecrypt(
    const uint8_t* key,
    const uint8_t* nonce, size_t nonce_len,
    const uint8_t* aad, size_t aad_len,
    const uint8_t* ciphertext, size_t ciphertext_len,
    const uint8_t* tag, size_t tag_len,
    uint8_t* plaintext_out
) {
    if (!key || !nonce || !tag || nonce_len != NONCE_SIZE || tag_len != TAG_SIZE) {
        return false;
    }

    // 1. Decrypt ciphertext to candidate plaintext
    uint32_t counter = 1;
    size_t offset = 0;
    while (offset < ciphertext_len) {
        uint8_t ai[16] = {0};
        ai[0] = 0x02;
        std::memcpy(&ai[1], nonce, 12);
        ai[13] = static_cast<uint8_t>((counter >> 16) & 0xFF);
        ai[14] = static_cast<uint8_t>((counter >> 8) & 0xFF);
        ai[15] = static_cast<uint8_t>(counter & 0xFF);

        uint8_t si[16] = {0};
        if (!aes128_ecb_encrypt_block(key, ai, si)) return false;

        size_t chunk = (ciphertext_len - offset > 16) ? 16 : (ciphertext_len - offset);
        for (size_t i = 0; i < chunk; ++i) {
            plaintext_out[offset + i] = ciphertext[offset + i] ^ si[i];
        }
        offset += chunk;
        counter++;
    }

    // 2. Recompute expected tag over candidate plaintext
    uint8_t computed_tag[16] = {0};
    std::vector<uint8_t> temp_ct(ciphertext_len > 0 ? ciphertext_len : 1);
    if (!encryptAndTag(key, nonce, nonce_len, aad, aad_len, plaintext_out, ciphertext_len, temp_ct.data(), computed_tag, 16)) {
        return false;
    }

    // Constant-time tag comparison
    uint8_t diff = 0;
    for (size_t i = 0; i < 16; ++i) {
        diff |= (computed_tag[i] ^ tag[i]);
    }

    if (diff != 0) {
        // Zero out plaintext on authentication failure
        std::memset(plaintext_out, 0, ciphertext_len);
        return false;
    }

    return true;
}

#endif

bool CryptoEngine::computeDevicePrefix(const char* device_id, uint8_t prefix_out[4]) {
    if (!device_id || !prefix_out) return false;
#if defined(ESP32) || defined(ARDUINO_ARCH_ESP32)
    uint8_t hash[32] = {0};
    mbedtls_sha256_context ctx;
    mbedtls_sha256_init(&ctx);
    mbedtls_sha256_starts(&ctx, 0);
    mbedtls_sha256_update(&ctx, reinterpret_cast<const uint8_t*>(device_id), std::strlen(device_id));
    mbedtls_sha256_finish(&ctx, hash);
    mbedtls_sha256_free(&ctx);
    std::memcpy(prefix_out, hash, 4);
#else
    uint8_t hash[CC_SHA256_DIGEST_LENGTH] = {0};
    CC_SHA256(device_id, static_cast<CC_LONG>(std::strlen(device_id)), hash);
    std::memcpy(prefix_out, hash, 4);
#endif
    return true;
}

// ----------------------------------------------------------------------------
// Authoritative Safety Gate Logic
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
    const WaterQualityAssertion* cloud_provenance,
    uint32_t current_time_ms
) {
    if (!equipment_type || !action) {
        return {false, "REJECTED_MALFORMED_METADATA", "Equipment type or action is missing"};
    }

    // Step 1: Chemical Dosing Hard Safety Lock
    if (std::strcmp(equipment_type, "CHEMICAL_DOSER") == 0 ||
        std::strcmp(equipment_type, "MEDICATION_PUMP") == 0 ||
        std::strcmp(action, "DOSE") == 0 ||
        std::strcmp(action, "DISPENSE_CHEMICAL") == 0) {
        return {false, "REJECTED_HARD_SAFETY_LOCK", "HARD SAFETY LOCK: Autonomous chemical or medication dosing is strictly prohibited."};
    }

    // Step 2: Physical Field Emergency Switch Override
    if (manual_switch_engaged) {
        if (std::strcmp(action, "STOP") == 0 || std::strcmp(action, "OFF") == 0 ||
            (target_state && std::strcmp(target_state, "OFF") == 0)) {
            return {false, "REJECTED_MANUAL_OVERRIDE_ENGAGED", "LOCAL_SAFETY_HOLD: Physical field emergency toggle switch engaged. Software shutdown locked out."};
        }
    }

    // Step 3: Physical Motor Overload Contactor Trip
    if (motor_fault_active) {
        if (std::strcmp(action, "START") == 0 || std::strcmp(action, "BOOST") == 0 ||
            (target_state && std::strcmp(target_state, "ON") == 0)) {
            return {false, "REJECTED_MOTOR_OVERLOAD_TRIP", "LOCAL_SAFETY_HOLD: Contactor overload thermal trip active on motor. Electrical protection prevents start."};
        }
    }

    // -------------------------------------------------------------------------
    // POLICY A: AERATOR STOP / OFF / STANDBY / SHUTDOWN
    // -------------------------------------------------------------------------
    if (std::strcmp(equipment_type, "AERATOR") == 0 || std::strcmp(equipment_type, "BACKUP_AERATOR") == 0) {
        if (std::strcmp(action, "STOP") == 0 || std::strcmp(action, "OFF") == 0 ||
            std::strcmp(action, "STANDBY") == 0 || (target_state && std::strcmp(target_state, "OFF") == 0)) {
            
            // Rule A1: Sensor Fault or Invalid DO
            if (do_validity != SensorValidity::VALID) {
                return {false, "REJECTED_SENSOR_FAULT", "LOCAL_SAFETY_HOLD: Cannot stop aeration when DO sensor is invalid/disconnected/error. Fail-safe aeration required."};
            }

            // Rule A2: Staleness Check
            if (do_sample_age_ms > DO_MAX_AGE_MS) {
                return {false, "REJECTED_STALE_TELEMETRY", "LOCAL_SAFETY_HOLD: DO telemetry is stale (> 300s). Fresh DO observation required for shutdown."};
            }

            // Rule A3: Hard Hypoxia Lockout (< 3.8 mg/L)
            if (current_do < DO_AERATOR_LOCKOUT_MG_L) {
                return {false, "REJECTED_HYPOXIA_CRITICAL_LOCKOUT", "LOCAL_SAFETY_HOLD: DO is below hard lockout threshold (3.8 mg/L). Aerator shutdown strictly forbidden."};
            }

            // Rule A4: Operational Advisory Hold (< 4.8 mg/L)
            if (current_do < DO_AERATOR_ADVISORY_MG_L) {
                return {false, "REJECTED_DO_BELOW_ADVISORY_TARGET", "LOCAL_SAFETY_HOLD: DO is below operational advisory target (4.8 mg/L). Normal aeration held."};
            }

            // Rule A5: Motor Anti-Cycle Minimum Runtime Protection
            if (aerator_currently_running && aerator_runtime_ms < MIN_MOTOR_RUNTIME_MS) {
                return {false, "REJECTED_HYSTERESIS_HOLD", "LOCAL_SAFETY_HOLD: Motor anti-cycle runtime protection active (10 min minimum)."};
            }

            return {true, "AUTHORIZED", "Authorized aerator shutdown: water quality safe and motor hysteresis satisfied."};
        }

        // ---------------------------------------------------------------------
        // POLICY B: AERATOR START / ON / BOOST / CASCADE
        // ---------------------------------------------------------------------
        if (std::strcmp(action, "START") == 0 || std::strcmp(action, "ON") == 0 ||
            std::strcmp(action, "BOOST") == 0 || std::strcmp(action, "CASCADE") == 0 ||
            (target_state && std::strcmp(target_state, "ON") == 0)) {
            
            // Anti-cycle restart protection
            if (!aerator_currently_running && motor_offtime_ms < MIN_MOTOR_OFFTIME_MS) {
                // Critical hypoxia (< 3.0 mg/L) overrides restart cooldown
                if (do_validity == SensorValidity::VALID && current_do < DO_CRITICAL_CUTOFF_MG_L) {
                    return {true, "AUTHORIZED_EMERGENCY_HYPOXIA", "Emergency hypoxia startup (< 3.0 mg/L): anti-cycle cooldown overridden to preserve biomass."};
                }
                return {false, "REJECTED_HYSTERESIS_HOLD", "LOCAL_SAFETY_HOLD: Motor anti-cycle restart cooldown active (5 min minimum)."};
            }

            return {true, "AUTHORIZED", "Authorized aerator startup: life-saving protective action."};
        }
    }

    // -------------------------------------------------------------------------
    // POLICY C: FEEDER DISPENSE / FEED
    // -------------------------------------------------------------------------
    if (std::strcmp(equipment_type, "FEEDER") == 0) {
        if (std::strcmp(action, "DISPENSE") == 0 || std::strcmp(action, "FEED") == 0 ||
            std::strcmp(action, "START") == 0) {
            
            // Rule F1: Sensor Validity
            if (do_validity != SensorValidity::VALID) {
                return {false, "REJECTED_SENSOR_FAULT", "LOCAL_SAFETY_HOLD: Feeding blocked because DO sensor is not valid."};
            }

            // Rule F2: Staleness Check
            if (do_sample_age_ms > DO_MAX_AGE_MS) {
                return {false, "REJECTED_STALE_TELEMETRY", "LOCAL_SAFETY_HOLD: Feeding blocked because DO telemetry is stale (> 300s)."};
            }

            // Rule F3: Hypoxia Feeding Cutoff (Harmonized to 4.5 mg/L)
            if (current_do < FEEDER_MIN_DO_MG_L) {
                return {false, "REJECTED_LOW_DO_FEEDING_LOCKOUT", "LOCAL_SAFETY_HOLD: Feeding blocked due to low DO (< 4.5 mg/L safe feeding minimum)."};
            }

            // Rule F4: Cloud Water Quality Provenance Assertion Required
            if (!cloud_provenance || !cloud_provenance->is_valid) {
                return {false, "REJECTED_MISSING_PROVENANCE_TELEMETRY", "LOCAL_SAFETY_HOLD: Feeding requires verified cloud water-quality assertions (TAN, salinity, temperature, un-ionized NH3). Missing or unauthenticated."};
            }

            // Rule F4.1: Simulated Provenance Rejection
            if (cloud_provenance->is_simulated || std::strcmp(cloud_provenance->source_id, "SIMULATOR") == 0) {
                return {false, "REJECTED_SIMULATED_PROVENANCE", "LOCAL_SAFETY_HOLD: Simulated water quality provenance cannot authorize physical feeding."};
            }

            // Rule F4.2: Unit Verification
            if ((cloud_provenance->tan_unit[0] != '\0' && std::strcmp(cloud_provenance->tan_unit, "mg/L") != 0) ||
                (cloud_provenance->temperature_unit[0] != '\0' && std::strcmp(cloud_provenance->temperature_unit, "C") != 0 && std::strcmp(cloud_provenance->temperature_unit, "°C") != 0) ||
                (cloud_provenance->salinity_unit[0] != '\0' && std::strcmp(cloud_provenance->salinity_unit, "ppt") != 0) ||
                (cloud_provenance->nh3_unit[0] != '\0' && std::strcmp(cloud_provenance->nh3_unit, "mg/L") != 0)) {
                return {false, "REJECTED_INVALID_UNITS", "LOCAL_SAFETY_HOLD: Water quality assertion units invalid."};
            }

            // Rule F4.3: Policy Version Verification
            if (cloud_provenance->policy_version[0] != '\0' && std::strcmp(cloud_provenance->policy_version, "1.1") != 0) {
                return {false, "REJECTED_INVALID_POLICY_VERSION", "LOCAL_SAFETY_HOLD: Water quality assertion policy version mismatch."};
            }

            // Provenance Freshness Check
            if (current_time_ms > 0 && cloud_provenance->assertion_timestamp > 0) {
                if (current_time_ms > cloud_provenance->assertion_timestamp + PROVENANCE_MAX_AGE_MS) {
                    return {false, "REJECTED_STALE_PROVENANCE_TELEMETRY", "LOCAL_SAFETY_HOLD: Cloud water-quality provenance assertion is stale (> 300s)."};
                }
            }

            // Rule F5: Physiological Temperature Bounds [25.0, 33.5] °C
            if (cloud_provenance->temperature_c < FEEDER_MIN_TEMP_C || cloud_provenance->temperature_c > FEEDER_MAX_TEMP_C) {
                return {false, "REJECTED_THERMAL_STRESS", "LOCAL_SAFETY_HOLD: Temperature outside safe physiological feeding bounds [25.0, 33.5] C."};
            }
            // Rule F6: Ammonia & Salinity Constraints
            if (cloud_provenance->tan_mg_l > FEEDER_MAX_TAN_MG_L) {
                return {false, "REJECTED_AMMONIA_TOXICITY", "LOCAL_SAFETY_HOLD: Total Ammonia Nitrogen exceeds safety ceiling (0.15 mg/L)."};
            }

            if (cloud_provenance->calculated_nh3_n_mg_l > FEEDER_MAX_NH3_N_MG_L) {
                return {false, "REJECTED_AMMONIA_TOXICITY", "LOCAL_SAFETY_HOLD: Toxic un-ionized ammonia exceeds critical ceiling (0.05 mg/L)."};
            }

            if (cloud_provenance->ph < 6.5f || cloud_provenance->ph > 9.0f) {
                return {false, "REJECTED_WATER_QUALITY_OUT_OF_BOUNDS", "LOCAL_SAFETY_HOLD: Pond pH outside safe feeding physiological bounds [6.5, 9.0]."};
            }

            if (cloud_provenance->salinity_ppt < 0.0f || cloud_provenance->salinity_ppt > 45.0f) {
                return {false, "REJECTED_WATER_QUALITY_OUT_OF_BOUNDS", "LOCAL_SAFETY_HOLD: Pond salinity outside plausible bounds [0.0, 45.0 ppt]."};
            }

            return {true, "AUTHORIZED", "Authorized feed dispense: all water quality and biological constraints satisfied."};
        }

        // ---------------------------------------------------------------------
        // POLICY D: FEEDER STOP / SUSPEND / LOCKOUT
        // -------------------------------------------------------------------------
        if (std::strcmp(action, "STOP") == 0 || std::strcmp(action, "SUSPEND") == 0 ||
            std::strcmp(action, "LOCKOUT") == 0 || (target_state && std::strcmp(target_state, "OFF") == 0)) {
            return {true, "AUTHORIZED", "Authorized feeder suspend: protective action."};
        }
    }

    // Default Deny
    return {false, "REJECTED_DEFAULT_DENY", "DEFAULT-DENY: Equipment and action fell through without explicit authorization."};
}

} // namespace AquaIntel
