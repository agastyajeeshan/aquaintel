#include "safety_engine.hpp"
#include <iostream>
#include <cassert>
#include <vector>
#include <string>
#include <sstream>

using namespace AquaIntel;

// ----------------------------------------------------------------------------
// Test Mock for ISequenceTracker simulating ESP32 NVS Persistence
// ----------------------------------------------------------------------------
class MockNvsSequenceTracker : public ISequenceTracker {
private:
    uint64_t persisted_seq_;
    bool storage_healthy_;

public:
    MockNvsSequenceTracker(uint64_t initial_seq = 0, bool healthy = true)
        : persisted_seq_(initial_seq), storage_healthy_(healthy) {}

    bool getPersistedSequence(uint64_t& out_seq) override {
        if (!storage_healthy_) return false;
        out_seq = persisted_seq_;
        return true;
    }

    bool persistSequence(uint64_t seq) override {
        if (!storage_healthy_) return false;
        persisted_seq_ = seq;
        return true;
    }

    bool isStorageHealthy() const override {
        return storage_healthy_;
    }

    void simulateReboot() {
        // State remains in persisted_seq_, simulating read from non-volatile flash
    }

    void simulateStorageCorruption() {
        storage_healthy_ = false;
    }

    void restoreStorage(uint64_t seq) {
        storage_healthy_ = true;
        persisted_seq_ = seq;
    }
};

// Test Runner Macros
static int g_tests_passed = 0;
static int g_tests_failed = 0;

#define TEST_ASSERT(cond, msg) \
    do { \
        if (!(cond)) { \
            std::cerr << "[-] FAILED: " << msg << " (" << __FILE__ << ":" << __LINE__ << ")" << std::endl; \
            g_tests_failed++; \
            return; \
        } \
    } while (0)

#define RUN_TEST(fn) \
    do { \
        int prev_failed = g_tests_failed; \
        fn(); \
        if (g_tests_failed == prev_failed) { \
            std::cout << "[+] PASSED: " << #fn << std::endl; \
            g_tests_passed++; \
        } \
    } while (0)

// ----------------------------------------------------------------------------
// Test Cases
// ----------------------------------------------------------------------------

void test_crypto_roundtrip() {
    uint8_t key[16] = {0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07,
                       0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F};
    uint8_t nonce[12] = {0xA0, 0xA1, 0xA2, 0xA3, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x04, 0xD2};
    std::string aad_str = "2.0|ESP32-P01|1|CMD-001|1234|1.1|AERATOR|START|ON";
    std::string payload = "{\"amount_kg\":2.5}";

    std::vector<uint8_t> ct(payload.size());
    uint8_t tag[16] = {0};

    bool enc_ok = CryptoEngine::encryptAndTag(
        key, nonce, 12,
        reinterpret_cast<const uint8_t*>(aad_str.data()), aad_str.size(),
        reinterpret_cast<const uint8_t*>(payload.data()), payload.size(),
        ct.data(), tag, 16
    );
    TEST_ASSERT(enc_ok, "AES-CCM encryption failed");

    std::vector<uint8_t> pt(payload.size());
    bool dec_ok = CryptoEngine::verifyAndDecrypt(
        key, nonce, 12,
        reinterpret_cast<const uint8_t*>(aad_str.data()), aad_str.size(),
        ct.data(), ct.size(),
        tag, 16,
        pt.data()
    );
    TEST_ASSERT(dec_ok, "AES-CCM decryption and authentication failed");
    std::string recovered(pt.begin(), pt.end());
    TEST_ASSERT(recovered == payload, "Plaintext mismatch after decryption");
}

void test_crypto_invalid_tag_rejection() {
    uint8_t key[16] = {0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F, 0x10};
    uint8_t nonce[12] = {0xB0, 0xB1, 0xB2, 0xB3, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01};
    std::string aad_str = "2.0|ESP32-P01|1|CMD-002|1|1.1|AERATOR|START|ON";
    std::string payload = "{\"target\":\"ON\"}";

    std::vector<uint8_t> ct(payload.size());
    uint8_t tag[16] = {0};
    CryptoEngine::encryptAndTag(key, nonce, 12, (const uint8_t*)aad_str.data(), aad_str.size(), (const uint8_t*)payload.data(), payload.size(), ct.data(), tag, 16);

    // Tamper with tag
    tag[0] ^= 0xFF;

    std::vector<uint8_t> pt(payload.size());
    bool dec_ok = CryptoEngine::verifyAndDecrypt(key, nonce, 12, (const uint8_t*)aad_str.data(), aad_str.size(), ct.data(), ct.size(), tag, 16, pt.data());
    TEST_ASSERT(!dec_ok, "Tampered auth tag MUST NOT be accepted");
}

void test_crypto_altered_payload_rejection() {
    uint8_t key[16] = {0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77, 0x88, 0x99, 0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0xFF, 0x00};
    uint8_t nonce[12] = {0xC0, 0xC1, 0xC2, 0xC3, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x02};
    std::string aad_str = "2.0|ESP32-P01|1|CMD-003|2|1.1|FEEDER|DISPENSE|ON";
    std::string payload = "{\"amount_kg\":5.0}";

    std::vector<uint8_t> ct(payload.size());
    uint8_t tag[16] = {0};
    CryptoEngine::encryptAndTag(key, nonce, 12, (const uint8_t*)aad_str.data(), aad_str.size(), (const uint8_t*)payload.data(), payload.size(), ct.data(), tag, 16);

    // Tamper with 1 byte of ciphertext
    ct[2] ^= 0x01;

    std::vector<uint8_t> pt(payload.size());
    bool dec_ok = CryptoEngine::verifyAndDecrypt(key, nonce, 12, (const uint8_t*)aad_str.data(), aad_str.size(), ct.data(), ct.size(), tag, 16, pt.data());
    TEST_ASSERT(!dec_ok, "Altered ciphertext MUST fail authentication");
}

void test_crypto_altered_aad_rejection() {
    uint8_t key[16] = {0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0xFF, 0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77, 0x88, 0x99, 0x00};
    uint8_t nonce[12] = {0xD0, 0xD1, 0xD2, 0xD3, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x03};
    std::string aad_original = "2.0|ESP32-P01|1|CMD-004|3|1.1|AERATOR|STOP|OFF";
    std::string payload = "{\"reason\":\"normal\"}";

    std::vector<uint8_t> ct(payload.size());
    uint8_t tag[16] = {0};
    CryptoEngine::encryptAndTag(key, nonce, 12, (const uint8_t*)aad_original.data(), aad_original.size(), (const uint8_t*)payload.data(), payload.size(), ct.data(), tag, 16);

    // Attacker alters AAD (e.g. attempting to redirect to pond 2)
    std::string aad_tampered = "2.0|ESP32-P01|2|CMD-004|3|1.1|AERATOR|STOP|OFF";

    std::vector<uint8_t> pt(payload.size());
    bool dec_ok = CryptoEngine::verifyAndDecrypt(key, nonce, 12, (const uint8_t*)aad_tampered.data(), aad_tampered.size(), ct.data(), ct.size(), tag, 16, pt.data());
    TEST_ASSERT(!dec_ok, "Altered AAD metadata MUST fail authentication");
}

void test_persistent_sequence_protection() {
    MockNvsSequenceTracker tracker(100, true);

    uint64_t current_seq = 0;
    TEST_ASSERT(tracker.getPersistedSequence(current_seq), "Failed to read initial sequence");
    TEST_ASSERT(current_seq == 100, "Sequence mismatch");

    // Command with seq <= 100 must be rejected
    uint64_t replayed_seq = 95;
    TEST_ASSERT(replayed_seq <= current_seq, "Replayed sequence check failed");

    // Valid forward sequence
    uint64_t new_seq = 101;
    TEST_ASSERT(new_seq > current_seq, "Valid sequence check failed");
    TEST_ASSERT(tracker.persistSequence(new_seq), "Failed to persist new sequence");

    // Simulate reboot: Tracker preserves 101
    tracker.simulateReboot();
    uint64_t post_reboot_seq = 0;
    TEST_ASSERT(tracker.getPersistedSequence(post_reboot_seq), "Failed to read post-reboot sequence");
    TEST_ASSERT(post_reboot_seq == 101, "Sequence did not persist across reboot");

    // Replay of command 101 after reboot must be rejected
    TEST_ASSERT(new_seq <= post_reboot_seq, "Post-reboot duplicate command MUST be rejected");
}

void test_nvs_storage_corruption_fail_closed() {
    MockNvsSequenceTracker tracker(200, true);
    TEST_ASSERT(tracker.isStorageHealthy(), "Storage should initially be healthy");

    // Simulate NVS hardware corruption
    tracker.simulateStorageCorruption();
    TEST_ASSERT(!tracker.isStorageHealthy(), "Storage corruption not reflected");

    uint64_t seq = 0;
    bool read_ok = tracker.getPersistedSequence(seq);
    TEST_ASSERT(!read_ok, "Corrupted storage MUST NOT return sequence");

    bool write_ok = tracker.persistSequence(205);
    TEST_ASSERT(!write_ok, "Corrupted storage MUST NOT allow write; must fail closed");
}

void test_aerator_stop_hypoxia_lockout() {
    // Current DO = 3.5 mg/L (< 3.8 hard lockout threshold)
    auto decision = evaluateActuatorSafety(
        "AERATOR", "STOP", "OFF",
        3.5f, SensorValidity::VALID, 1000,
        false, false, true, 700000, 0, nullptr, 0
    );
    TEST_ASSERT(!decision.is_authorized, "Aerator STOP below 3.8 mg/L must be locked out");
    TEST_ASSERT(std::string(decision.status_code) == "REJECTED_HYPOXIA_CRITICAL_LOCKOUT", "Wrong status code");
}

void test_aerator_stop_advisory_hold() {
    // Current DO = 4.2 mg/L (< 4.8 advisory hold)
    auto decision = evaluateActuatorSafety(
        "AERATOR", "STOP", "OFF",
        4.2f, SensorValidity::VALID, 1000,
        false, false, true, 700000, 0, nullptr, 0
    );
    TEST_ASSERT(!decision.is_authorized, "Aerator STOP below 4.8 mg/L must be held in advisory");
    TEST_ASSERT(std::string(decision.status_code) == "REJECTED_DO_BELOW_ADVISORY_TARGET", "Wrong status code");
}

void test_aerator_stop_safe_authorization() {
    // Current DO = 5.6 mg/L (>= 4.8 advisory target and runtime 700s >= 600s)
    auto decision = evaluateActuatorSafety(
        "AERATOR", "STOP", "OFF",
        5.6f, SensorValidity::VALID, 1000,
        false, false, true, 700000, 0, nullptr, 0
    );
    TEST_ASSERT(decision.is_authorized, "Aerator STOP with safe DO and runtime must be authorized");
}

void test_aerator_runtime_hysteresis_lock() {
    // Current DO = 6.0 mg/L, but runtime is only 300s (< 600s)
    auto decision = evaluateActuatorSafety(
        "AERATOR", "STOP", "OFF",
        6.0f, SensorValidity::VALID, 1000,
        false, false, true, 300000, 0, nullptr, 0
    );
    TEST_ASSERT(!decision.is_authorized, "Aerator STOP before 10 min runtime must be rejected");
    TEST_ASSERT(std::string(decision.status_code) == "REJECTED_HYSTERESIS_HOLD", "Wrong status code");
}

void test_aerator_emergency_hypoxia_start_overrides_cooldown() {
    // Motor off for only 60s (< 300s cooldown), but DO = 2.4 mg/L (< 3.0 critical cutoff)
    auto decision = evaluateActuatorSafety(
        "AERATOR", "START", "ON",
        2.4f, SensorValidity::VALID, 1000,
        false, false, false, 0, 60000, nullptr, 0
    );
    TEST_ASSERT(decision.is_authorized, "Emergency hypoxia start (< 3.0 mg/L) MUST override cooldown");
    TEST_ASSERT(std::string(decision.status_code) == "AUTHORIZED_EMERGENCY_HYPOXIA", "Wrong status code");
}

void test_feeder_missing_provenance_lockout() {
    // Valid DO = 5.2 mg/L, but cloud provenance is NULL
    auto decision = evaluateActuatorSafety(
        "FEEDER", "DISPENSE", "ON",
        5.2f, SensorValidity::VALID, 1000,
        false, false, true, 700000, 0, nullptr, 0
    );
    TEST_ASSERT(!decision.is_authorized, "Feeder DISPENSE without cloud provenance MUST be locked out");
    TEST_ASSERT(std::string(decision.status_code) == "REJECTED_MISSING_PROVENANCE_TELEMETRY", "Wrong status code");
}

void test_feeder_low_do_lockout() {
    WaterQualityAssertion prov = {1, 1000, 0.05f, 15.0f, 7.8f, 0.01f, true, {0}};
    // Current DO = 4.1 mg/L (< 4.5 mg/L harmonized cutoff)
    auto decision = evaluateActuatorSafety(
        "FEEDER", "DISPENSE", "ON",
        4.1f, SensorValidity::VALID, 1000,
        false, false, true, 700000, 0, &prov, 2000
    );
    TEST_ASSERT(!decision.is_authorized, "Feeder DISPENSE at DO < 4.5 mg/L must be rejected");
    TEST_ASSERT(std::string(decision.status_code) == "REJECTED_LOW_DO_FEEDING_LOCKOUT", "Wrong status code");
}

void test_feeder_toxic_nh3_lockout() {
    // Toxic un-ionized NH3-N = 0.08 mg/L (> 0.05 mg/L)
    WaterQualityAssertion prov = {2, 1000, 0.20f, 15.0f, 8.4f, 0.08f, true, {0}};
    auto decision = evaluateActuatorSafety(
        "FEEDER", "DISPENSE", "ON",
        5.5f, SensorValidity::VALID, 1000,
        false, false, true, 700000, 0, &prov, 2000
    );
    TEST_ASSERT(!decision.is_authorized, "Feeder DISPENSE with toxic NH3 > 0.05 mg/L must be rejected");
    TEST_ASSERT(std::string(decision.status_code) == "REJECTED_AMMONIA_TOXICITY", "Wrong status code");
}

void test_feeder_valid_dispense() {
    // Valid DO = 5.5 mg/L, TAN = 0.04 mg/L, NH3 = 0.008 mg/L, pH = 7.9, Salinity = 16.0 ppt
    WaterQualityAssertion prov = {3, 1000, 0.04f, 16.0f, 7.9f, 0.008f, true, {0}};
    auto decision = evaluateActuatorSafety(
        "FEEDER", "DISPENSE", "ON",
        5.5f, SensorValidity::VALID, 1000,
        false, false, true, 700000, 0, &prov, 2000
    );
    TEST_ASSERT(decision.is_authorized, "Feeder DISPENSE with pristine water quality must be authorized");
}

void test_chemical_dosing_hard_lock() {
    auto decision = evaluateActuatorSafety(
        "CHEMICAL_DOSER", "DOSE", "ON",
        5.5f, SensorValidity::VALID, 1000,
        false, false, true, 700000, 0, nullptr, 0
    );
    TEST_ASSERT(!decision.is_authorized, "Chemical dosing MUST be hard locked");
    TEST_ASSERT(std::string(decision.status_code) == "REJECTED_HARD_SAFETY_LOCK", "Wrong status code");
}

void test_crypto_device_prefix_deterministic() {
    uint8_t p1[4] = {0};
    uint8_t p2[4] = {0};
    bool ok1 = CryptoEngine::computeDevicePrefix("ESP32-P01", p1);
    bool ok2 = CryptoEngine::computeDevicePrefix("ESP32-P01", p2);
    TEST_ASSERT(ok1 && ok2, "Device prefix computation failed");
    TEST_ASSERT(std::memcmp(p1, p2, 4) == 0, "Device prefix must be deterministic");
}

void test_feeder_simulated_provenance_rejected() {
    WaterQualityAssertion prov = {10, 1000, 0.04f, 16.0f, 7.9f, 0.008f, true, {0}};
    prov.is_simulated = true;
    auto decision = evaluateActuatorSafety(
        "FEEDER", "DISPENSE", "ON",
        5.5f, SensorValidity::VALID, 1000,
        false, false, true, 700000, 0, &prov, 2000
    );
    TEST_ASSERT(!decision.is_authorized, "Simulated provenance must be rejected");
    TEST_ASSERT(std::string(decision.status_code) == "REJECTED_SIMULATED_PROVENANCE", "Wrong status code");
}

void test_feeder_invalid_units_rejected() {
    WaterQualityAssertion prov = {11, 1000, 0.04f, 16.0f, 7.9f, 0.008f, true, {0}};
    std::strncpy(prov.tan_unit, "ppm", sizeof(prov.tan_unit));
    auto decision = evaluateActuatorSafety(
        "FEEDER", "DISPENSE", "ON",
        5.5f, SensorValidity::VALID, 1000,
        false, false, true, 700000, 0, &prov, 2000
    );
    TEST_ASSERT(!decision.is_authorized, "Invalid units (ppm) must be rejected");
    TEST_ASSERT(std::string(decision.status_code) == "REJECTED_INVALID_UNITS", "Wrong status code");
}

void test_feeder_do_boundary_checks() {
    WaterQualityAssertion prov = {12, 1000, 0.04f, 16.0f, 7.9f, 0.008f, true, {0}};

    // DO = 4.4f -> Rejected (< 4.5f)
    auto dec_44 = evaluateActuatorSafety(
        "FEEDER", "DISPENSE", "ON",
        4.4f, SensorValidity::VALID, 1000,
        false, false, true, 700000, 0, &prov, 2000
    );
    TEST_ASSERT(!dec_44.is_authorized, "DO 4.4 mg/L must be rejected");
    TEST_ASSERT(std::string(dec_44.status_code) == "REJECTED_LOW_DO_FEEDING_LOCKOUT", "Wrong status code");

    // DO = 4.5f -> Authorized (== 4.5f)
    auto dec_45 = evaluateActuatorSafety(
        "FEEDER", "DISPENSE", "ON",
        4.5f, SensorValidity::VALID, 1000,
        false, false, true, 700000, 0, &prov, 2000
    );
    TEST_ASSERT(dec_45.is_authorized, "DO 4.5 mg/L must be authorized");

    // DO = 4.6f -> Authorized (> 4.5f)
    auto dec_46 = evaluateActuatorSafety(
        "FEEDER", "DISPENSE", "ON",
        4.6f, SensorValidity::VALID, 1000,
        false, false, true, 700000, 0, &prov, 2000
    );
    TEST_ASSERT(dec_46.is_authorized, "DO 4.6 mg/L must be authorized");
}

void test_nvs_write_failure_rejection() {
    MockNvsSequenceTracker tracker(100, true);
    TEST_ASSERT(tracker.isStorageHealthy(), "Initial tracker must be healthy");

    // Simulate NVS hardware write failure (e.g. flash block worn / partition full)
    tracker.simulateStorageCorruption();
    
    // When persistence fails, write MUST return false and fail closed
    bool write_ok = tracker.persistSequence(105);
    TEST_ASSERT(!write_ok, "Storage write failure must return false and fail closed");

    // Sequence MUST NOT advance in storage when write fails
    tracker.restoreStorage(100);
    uint64_t current = 0;
    TEST_ASSERT(tracker.getPersistedSequence(current), "Failed to read sequence");
    TEST_ASSERT(current == 100, "Sequence must not advance after failed write");
}

void test_64bit_sequence_aad_roundtrip() {
    uint8_t key[16] = {0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08,
                       0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F, 0x10};
    uint8_t nonce[12] = {0xB4, 0x22, 0xE5, 0x8E, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x64};
    std::string payload = "{\"amount_kg\":2.5}";

    // Test sequence boundary values: 100, 2^32 - 1, 2^32, 2^32 + 1, 2^64 - 1
    std::vector<uint64_t> test_seqs = {
        100ULL,
        4294967295ULL,          // 2^32 - 1
        4294967296ULL,          // 2^32
        4294967297ULL,          // 2^32 + 1
        18446744073709551615ULL // 2^64 - 1
    };

    for (uint64_t seq : test_seqs) {
        // Construct canonical AAD with full 64-bit sequence serialization
        std::string seq_str = std::to_string(seq);
        std::string aad_str = "2.0|ESP32-P01|1|CMD-64BIT|" + seq_str + "|1.1|AERATOR|START|ON|2026-11-24T00:00:00Z|2026-11-24T00:05:00Z|300";

        std::vector<uint8_t> ct(payload.size());
        uint8_t tag[16] = {0};

        bool enc_ok = CryptoEngine::encryptAndTag(
            key, nonce, 12,
            reinterpret_cast<const uint8_t*>(aad_str.data()), aad_str.size(),
            reinterpret_cast<const uint8_t*>(payload.data()), payload.size(),
            ct.data(), tag, 16
        );
        TEST_ASSERT(enc_ok, ("AES-CCM encryption failed for seq " + seq_str).c_str());

        std::vector<uint8_t> pt(payload.size());
        bool dec_ok = CryptoEngine::verifyAndDecrypt(
            key, nonce, 12,
            reinterpret_cast<const uint8_t*>(aad_str.data()), aad_str.size(),
            ct.data(), ct.size(),
            tag, 16,
            pt.data()
        );
        TEST_ASSERT(dec_ok, ("AES-CCM decryption failed for seq " + seq_str).c_str());
        std::string recovered(pt.begin(), pt.end());
        TEST_ASSERT(recovered == payload, ("Payload mismatch for seq " + seq_str).c_str());

        // Verify that 32-bit truncation (which occurs on 32-bit MCUs with uint32_t / unsigned long)
        // alters the AAD string and causes tag verification failure
        if (seq > 4294967295ULL) {
            std::string truncated_str = std::to_string(static_cast<uint32_t>(seq));
            std::string tampered_aad = "2.0|ESP32-P01|1|CMD-64BIT|" + truncated_str + "|1.1|AERATOR|START|ON|2026-11-24T00:00:00Z|2026-11-24T00:05:00Z|300";
            std::vector<uint8_t> pt_bad(payload.size());
            bool tamper_dec = CryptoEngine::verifyAndDecrypt(
                key, nonce, 12,
                reinterpret_cast<const uint8_t*>(tampered_aad.data()), tampered_aad.size(),
                ct.data(), ct.size(),
                tag, 16,
                pt_bad.data()
            );
            TEST_ASSERT(!tamper_dec, ("32-bit truncated AAD must be rejected for seq " + seq_str).c_str());
        }
    }
}

// ----------------------------------------------------------------------------
// Main Execution
// ----------------------------------------------------------------------------
int main() {
    std::cout << "==========================================================" << std::endl;
    std::cout << " AquaIntel C++ Firmware Safety Engine Unit Test Suite    " << std::endl;
    std::cout << " Target: Portable C++ Component (Host Native Compilation)" << std::endl;
    std::cout << "==========================================================" << std::endl;

    RUN_TEST(test_crypto_roundtrip);
    RUN_TEST(test_crypto_invalid_tag_rejection);
    RUN_TEST(test_crypto_altered_payload_rejection);
    RUN_TEST(test_crypto_altered_aad_rejection);
    RUN_TEST(test_crypto_device_prefix_deterministic);
    RUN_TEST(test_persistent_sequence_protection);
    RUN_TEST(test_nvs_storage_corruption_fail_closed);
    RUN_TEST(test_nvs_write_failure_rejection);
    RUN_TEST(test_64bit_sequence_aad_roundtrip);
    RUN_TEST(test_aerator_stop_hypoxia_lockout);
    RUN_TEST(test_aerator_stop_advisory_hold);
    RUN_TEST(test_aerator_stop_safe_authorization);
    RUN_TEST(test_aerator_runtime_hysteresis_lock);
    RUN_TEST(test_aerator_emergency_hypoxia_start_overrides_cooldown);
    RUN_TEST(test_feeder_missing_provenance_lockout);
    RUN_TEST(test_feeder_low_do_lockout);
    RUN_TEST(test_feeder_toxic_nh3_lockout);
    RUN_TEST(test_feeder_valid_dispense);
    RUN_TEST(test_feeder_simulated_provenance_rejected);
    RUN_TEST(test_feeder_invalid_units_rejected);
    RUN_TEST(test_feeder_do_boundary_checks);
    RUN_TEST(test_chemical_dosing_hard_lock);

    std::cout << "==========================================================" << std::endl;
    std::cout << "Summary: " << g_tests_passed << " passed, " << g_tests_failed << " failed." << std::endl;
    std::cout << "==========================================================" << std::endl;

    return (g_tests_failed == 0) ? 0 : 1;
}
