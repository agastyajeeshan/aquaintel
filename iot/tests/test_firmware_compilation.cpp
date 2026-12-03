#include "mock_arduino.hpp"

HardwareSerial Serial;
MockLoRaClass LoRa;

// In Arduino/PlatformIO, .ino is compiled as C++
#include "../firmware/esp32_pond_master.ino"

int main() {
    std::cout << "==========================================================" << std::endl;
    std::cout << " AquaIntel ESP32 Firmware C++ Host Compilation Test       " << std::endl;
    std::cout << " Target: esp32_pond_master.ino Real C++ Syntax & Typecheck" << std::endl;
    std::cout << "==========================================================" << std::endl;

    setup();
    loop();

    std::cout << "[+] SUCCESS: esp32_pond_master.ino successfully compiled and linked!" << std::endl;
    return 0;
}
