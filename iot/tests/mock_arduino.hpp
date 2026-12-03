#ifndef MOCK_ARDUINO_HPP
#define MOCK_ARDUINO_HPP

#include <iostream>
#include <string>
#include <vector>
#include <cstring>
#include <cstdint>
#include <cstdlib>
#include <cstdio>
#include <cstdarg>
#include <map>
#include <sstream>

#define HIGH 1
#define LOW  0
#define INPUT_PULLUP 2
#define OUTPUT 1

inline void pinMode(int, int) {}
inline void digitalWrite(int, int) {}
inline int digitalRead(int) { return HIGH; }
inline void delay(unsigned long) {}
inline unsigned long millis() { return 1000; }

class HardwareSerial {
public:
    void begin(unsigned long) {}
    void println(const char* s) { std::cout << s << "\n"; }
    void printf(const char* fmt, ...) {
        va_list args;
        va_start(args, fmt);
        vprintf(fmt, args);
        va_end(args);
    }
};

extern HardwareSerial Serial;

class String {
    std::string s_;
public:
    String() = default;
    String(const char* s) : s_(s ? s : "") {}
    String(const std::string& s) : s_(s) {}
    String(int val) : s_(std::to_string(val)) {}
    String(unsigned int val) : s_(std::to_string(val)) {}
    String(long val) : s_(std::to_string(val)) {}
    String(unsigned long val) : s_(std::to_string(val)) {}
    String(unsigned long long val) : s_(std::to_string(val)) {}
    String(float val, int decimals = 2) {
        char buf[32];
        snprintf(buf, sizeof(buf), "%.*f", decimals, val);
        s_ = buf;
    }

    const char* c_str() const { return s_.c_str(); }
    size_t length() const { return s_.length(); }
    String& operator+=(char c) { s_ += c; return *this; }
    String& operator+=(const char* s) { s_ += (s ? s : ""); return *this; }
    String& operator+=(const String& rhs) { s_ += rhs.s_; return *this; }

    friend String operator+(const String& lhs, const String& rhs) { return String(lhs.s_ + rhs.s_); }
    friend String operator+(const String& lhs, const char* rhs) { return String(lhs.s_ + (rhs ? rhs : "")); }
    friend String operator+(const char* lhs, const String& rhs) { return String((lhs ? lhs : "") + rhs.s_); }
};

inline String serialized(const String& s) { return s; }

class MockLoRaClass {
public:
    void setPins(int, int, int) {}
    bool begin(long) { return true; }
    void setSpreadingFactor(int) {}
    void setSignalBandwidth(long) {}
    void setCodingRate4(int) {}
    void setSyncWord(int) {}
    void enableCrc() {}
    int parsePacket() { return 0; }
    int packetRssi() { return -55; }
    int available() { return 0; }
    int read() { return 0; }
    void beginPacket() {}
    void print(const String&) {}
    void endPacket() {}
};

extern MockLoRaClass LoRa;

class Preferences {
private:
    std::map<std::string, uint64_t> ulongs_;
    std::map<std::string, std::vector<uint8_t>> bytes_;
    bool healthy_ = true;
    bool fail_writes_ = false;

public:
    bool begin(const char*, bool) { return healthy_; }
    void end() {}
    void setFailWrites(bool fail) { fail_writes_ = fail; }
    uint64_t getULong64(const char* key, uint64_t def = 0) {
        if (ulongs_.find(key) != ulongs_.end()) return ulongs_[key];
        return def;
    }
    size_t putULong64(const char* key, uint64_t val) {
        if (fail_writes_) return 0;
        ulongs_[key] = val;
        return sizeof(uint64_t);
    }
    size_t getBytes(const char* key, void* buf, size_t maxLen) {
        if (bytes_.find(key) != bytes_.end()) {
            size_t len = bytes_[key].size() > maxLen ? maxLen : bytes_[key].size();
            std::memcpy(buf, bytes_[key].data(), len);
            return len;
        }
        return 0;
    }
    size_t putBytes(const char* key, const void* buf, size_t len) {
        bytes_[key] = std::vector<uint8_t>((const uint8_t*)buf, (const uint8_t*)buf + len);
        return len;
    }
};

class JsonObject;

class JsonVariant {
    std::string s_val_;
    int64_t i_val_ = 0;
    float f_val_ = 0.0f;
    bool is_null_ = false;

public:
    JsonVariant() : is_null_(true) {}
    JsonVariant(const char* s) : s_val_(s ? s : ""), is_null_(s == nullptr) {}
    JsonVariant(const String& s) : s_val_(s.c_str()), is_null_(false) {}
    JsonVariant(int i) : i_val_(i), f_val_((float)i) {}
    JsonVariant(unsigned long u) : i_val_(u), f_val_((float)u) {}
    JsonVariant(uint64_t u) : i_val_(u), f_val_((float)u) {}
    JsonVariant(float f) : i_val_((int64_t)f), f_val_(f) {}
    JsonVariant(bool b) : i_val_(b ? 1 : 0), f_val_(b ? 1.0f : 0.0f) {}

    JsonVariant& operator=(const char* s) { s_val_ = (s ? s : ""); is_null_ = (s == nullptr); return *this; }
    JsonVariant& operator=(const String& s) { s_val_ = s.c_str(); is_null_ = false; return *this; }
    JsonVariant& operator=(int i) { i_val_ = i; f_val_ = (float)i; is_null_ = false; return *this; }
    JsonVariant& operator=(unsigned long u) { i_val_ = u; f_val_ = (float)u; is_null_ = false; return *this; }
    JsonVariant& operator=(uint64_t u) { i_val_ = u; f_val_ = (float)u; is_null_ = false; return *this; }
    JsonVariant& operator=(float f) { f_val_ = f; i_val_ = (int64_t)f; is_null_ = false; return *this; }
    JsonVariant& operator=(bool b) { i_val_ = b ? 1 : 0; f_val_ = b ? 1.0f : 0.0f; is_null_ = false; return *this; }

    const char* operator|(const char* def) const { return is_null_ ? def : s_val_.c_str(); }
    int operator|(int def) const { return is_null_ ? def : (int)i_val_; }
    uint64_t operator|(uint64_t def) const { return is_null_ ? def : (uint64_t)i_val_; }
    float operator|(float def) const { return is_null_ ? def : f_val_; }
};

class JsonObject {
    std::map<std::string, JsonVariant> map_;
public:
    JsonObject() = default;
    JsonObject(const JsonVariant&) {}
    JsonVariant& operator[](const std::string& k) { return map_[k]; }
    bool containsKey(const std::string& k) const { return map_.find(k) != map_.end(); }
};

template<size_t N>
class StaticJsonDocument {
    std::map<std::string, JsonVariant> map_;
public:
    JsonVariant& operator[](const std::string& k) { return map_[k]; }
    bool containsKey(const std::string& k) const { return map_.find(k) != map_.end(); }
};

struct DeserializationError {
    int code = 0;
    explicit operator bool() const { return code != 0; }
    const char* c_str() const { return "OK"; }
};

template<typename T>
inline DeserializationError deserializeJson(T&, const String&) {
    return DeserializationError{0};
}

template<typename T>
inline DeserializationError deserializeJson(T&, const char*, size_t = 0) {
    return DeserializationError{0};
}

template<typename T>
inline DeserializationError deserializeJson(T&, const uint8_t*, size_t = 0) {
    return DeserializationError{0};
}

template<typename T>
inline void serializeJson(const T&, String& out) {
    out = "{}";
}

#endif // MOCK_ARDUINO_HPP
