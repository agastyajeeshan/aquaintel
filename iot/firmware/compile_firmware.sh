#!/usr/bin/env bash
set -euo pipefail

echo "=========================================================="
echo " AquaIntel ESP32 Firmware Build & Verification Harness   "
echo "=========================================================="

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"

cd "${ROOT_DIR}"

echo "[1/3] Compiling and running portable C++ Safety Engine unit tests..."
clang++ -std=c++17 -Wall -Wextra -Werror -Iiot/firmware iot/firmware/safety_engine.cpp iot/tests/test_safety_engine.cpp -o iot/tests/test_safety_engine
./iot/tests/test_safety_engine

echo "[2/3] Compiling and verifying esp32_pond_master.ino real C++ source..."
clang++ -std=c++17 -Wall -Wextra -Wno-unused-variable -Iiot/tests/mock_include -Iiot/firmware iot/firmware/safety_engine.cpp iot/tests/test_firmware_compilation.cpp -o iot/tests/test_firmware_compilation
./iot/tests/test_firmware_compilation

echo "[3/3] Checking for PlatformIO / Arduino-CLI embedded cross-compilers..."
if command -v pio >/dev/null 2>&1; then
    echo "[+] PlatformIO detected. Building ESP32 Xtensa target binary..."
    pio run -d iot/firmware
elif command -v arduino-cli >/dev/null 2>&1; then
    echo "[+] Arduino-CLI detected. Compiling for esp32:esp32:esp32..."
    arduino-cli compile --fqbn esp32:esp32:esp32 iot/firmware
else
    echo "[!] Neither pio nor arduino-cli found on host."
    echo "[!] Cross-compilation to Xtensa binary is automated via .github/workflows/firmware_ci.yml."
    echo "[+] Real C++ source compilation and link test verified via clang++."
fi

echo "=========================================================="
echo " AquaIntel Firmware Compilation Completed Successfully    "
echo "=========================================================="
