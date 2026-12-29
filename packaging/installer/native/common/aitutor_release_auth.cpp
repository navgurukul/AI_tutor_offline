#include "aitutor_release_auth.h"

#include <nlohmann/json.hpp>
#include <sodium.h>

#include <algorithm>
#include <array>
#include <cerrno>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <limits>
#include <set>
#include <string>
#include <regex>
#include <vector>

#if defined(_WIN32)
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#else
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#endif

namespace {
using Json = nlohmann::json;
#if defined(AITUTOR_TEST_BUILD) || defined(AITUTOR_RELEASE_TRUST_CONFIGURED)
constexpr std::size_t kMaxDocumentBytes = 2 * 1024 * 1024;
constexpr std::uint64_t kMaxPackageBytes = 8ull * 1024 * 1024 * 1024;
constexpr char kEnvelopeDomain[] = "AI-TUTOR-RELEASE-ENVELOPE\0v2\0";
#endif

void copy_text(char* destination, std::size_t capacity, const std::string& value) {
    if (!destination || capacity == 0) return;
    const auto count = (std::min)(capacity - 1, value.size());
    std::memcpy(destination, value.data(), count);
    destination[count] = '\0';
}

int refuse(int status, const char* reason, char* release_id, std::size_t release_id_capacity,
           char* reason_out, std::size_t reason_capacity) {
    copy_text(release_id, release_id_capacity, "");
    copy_text(reason_out, reason_capacity, reason);
    return status;
}

#if defined(AITUTOR_TEST_BUILD) || defined(AITUTOR_RELEASE_TRUST_CONFIGURED)
std::string digest_hex(const std::array<unsigned char, crypto_hash_sha256_BYTES>& digest) {
    static constexpr char hex[] = "0123456789abcdef";
    std::string result;
    result.reserve(digest.size() * 2);
    for (const unsigned char byte : digest) {
        result.push_back(hex[byte >> 4]);
        result.push_back(hex[byte & 0x0f]);
    }
    return result;
}
#endif

#if defined(AITUTOR_TEST_BUILD)
struct TestKey {
    const char* key_id;
    std::array<unsigned char, crypto_sign_PUBLICKEYBYTES> public_key;
    bool revoked;
};

// Compiled only into aitutor_release_auth_test. No private key is shipped.
constexpr TestKey kTestKeys[] = {
    {"native-test-only-2026",
     {0xfa,0xb1,0x93,0x18,0xb6,0xcf,0x8f,0xb6,0xc5,0x29,0xf1,0x04,0xfd,0xaa,0xbc,0x50,
      0x01,0x0f,0x0e,0xfa,0x32,0x05,0xe1,0xd4,0x4a,0xfc,0xdf,0x2b,0x51,0x1a,0x29,0x30}, false},
    {"native-revoked-test-2026",
     {0x6e,0x13,0x38,0x3a,0xc5,0x28,0xd4,0x0d,0xcf,0x05,0x53,0x8a,0x5e,0xca,0xde,0x97,
      0xc9,0x27,0xe2,0x54,0xbb,0x67,0xf2,0x46,0x27,0x83,0x9f,0x7d,0xc5,0xc1,0x78,0xe7}, true},
};
#endif

#if defined(AITUTOR_TEST_BUILD) || defined(AITUTOR_RELEASE_TRUST_CONFIGURED)
bool package_path_is_safe(const std::filesystem::path& path) {
#if defined(_WIN32)
    std::filesystem::path current = path.root_path();
    auto part = path.begin();
    if (part != path.end()) ++part;
    for (; part != path.end(); ++part) {
        current /= *part;
        const DWORD attributes = GetFileAttributesW(current.c_str());
        if (attributes == INVALID_FILE_ATTRIBUTES || (attributes & FILE_ATTRIBUTE_REPARSE_POINT) != 0) return false;
    }
    return true;
#else
    (void)path;
    return true;
#endif
}

bool verify_package(const std::filesystem::path& package, std::uint64_t expected_size,
                    const std::string& expected_digest) {
    if (expected_size == 0 || expected_size > kMaxPackageBytes || !package_path_is_safe(package)) return false;
    crypto_hash_sha256_state state{};
    if (crypto_hash_sha256_init(&state) != 0) return false;
    std::array<unsigned char, 64 * 1024> buffer{};
    std::uint64_t total = 0;
#if defined(_WIN32)
    HANDLE raw = CreateFileW(package.c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING,
                             FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
    if (raw == INVALID_HANDLE_VALUE) return false;
    struct HandleGuard { HANDLE h; ~HandleGuard() { if (h != INVALID_HANDLE_VALUE) CloseHandle(h); } } guard{raw};
    BY_HANDLE_FILE_INFORMATION info{};
    if (!GetFileInformationByHandle(raw, &info) ||
        (info.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) != 0 ||
        info.nNumberOfLinks != 1 || info.nFileSizeHigh != 0 || info.nFileSizeLow != expected_size) return false;
    for (;;) {
        DWORD count = 0;
        if (!ReadFile(raw, buffer.data(), static_cast<DWORD>(buffer.size()), &count, nullptr)) return false;
        if (count == 0) break;
        total += count;
        if (total > expected_size || crypto_hash_sha256_update(&state, buffer.data(), count) != 0) return false;
    }
#else
    const int fd = open(package.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) return false;
    struct FdGuard { int fd; ~FdGuard() { if (fd >= 0) close(fd); } } guard{fd};
    struct stat info{};
    if (fstat(fd, &info) != 0 || !S_ISREG(info.st_mode) || info.st_nlink != 1 ||
        static_cast<std::uint64_t>(info.st_size) != expected_size) return false;
    for (;;) {
        const auto count = read(fd, buffer.data(), buffer.size());
        if (count < 0) { if (errno == EINTR) continue; return false; }
        if (count == 0) break;
        total += static_cast<std::uint64_t>(count);
        if (total > expected_size || crypto_hash_sha256_update(&state, buffer.data(), count) != 0) return false;
    }
#endif
    std::array<unsigned char, crypto_hash_sha256_BYTES> actual{};
    return total == expected_size && crypto_hash_sha256_final(&state, actual.data()) == 0 &&
           digest_hex(actual) == expected_digest;
}

bool get_string(const Json& object, const char* key, std::string* output) {
    if (!object.contains(key) || !object.at(key).is_string()) return false;
    *output = object.at(key).get<std::string>();
    return true;
}

bool is_semver(const Json& value) {
    if (!value.is_string()) return false;
    static const std::regex pattern(
        R"((0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-([0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*))?(\+([0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*))?)");
    const auto text = value.get<std::string>();
    if (!std::regex_match(text, pattern)) return false;
    const auto dash = text.find('-');
    if (dash == std::string::npos) return true;
    const auto plus = text.find('+', dash);
    const auto prerelease = text.substr(dash + 1, plus == std::string::npos ? std::string::npos : plus - dash - 1);
    std::size_t start = 0;
    while (start <= prerelease.size()) {
        const auto end = prerelease.find('.', start);
        const auto id = prerelease.substr(start, end == std::string::npos ? std::string::npos : end - start);
        if (id.size() > 1 && id.front() == '0' &&
            std::all_of(id.begin(), id.end(), [](char ch) { return ch >= '0' && ch <= '9'; })) return false;
        if (end == std::string::npos) break;
        start = end + 1;
    }
    return true;
}
#endif
}  // namespace

extern "C" int aitutor_authorize_release_v2(
    const unsigned char* document, std::size_t document_size, const char* package_path,
    const char* expected_platform, const char* expected_architecture, const char* expected_variant,
    const char* expected_channel, char* release_id_out, std::size_t release_id_capacity,
    char* reason_out, std::size_t reason_capacity) {
    copy_text(release_id_out, release_id_capacity, "");
    copy_text(reason_out, reason_capacity, "authorization_refused");
#if !defined(AITUTOR_TEST_BUILD) && !defined(AITUTOR_RELEASE_TRUST_CONFIGURED)
    (void)document; (void)document_size; (void)package_path; (void)expected_platform;
    (void)expected_architecture; (void)expected_variant; (void)expected_channel;
    return refuse(AITUTOR_TRUST_NOT_CONFIGURED, "production_trust_not_configured", release_id_out,
                  release_id_capacity, reason_out, reason_capacity);
#else
    if (!document || document_size == 0 || document_size > kMaxDocumentBytes || !package_path ||
        !expected_platform || !expected_architecture || !expected_variant || !expected_channel) {
        return refuse(AITUTOR_INVALID_DOCUMENT, "invalid_arguments", release_id_out, release_id_capacity,
                      reason_out, reason_capacity);
    }
    if (sodium_init() < 0) return refuse(AITUTOR_TRUST_NOT_CONFIGURED, "crypto_unavailable",
                                         release_id_out, release_id_capacity, reason_out, reason_capacity);
    try {
        const std::string raw(reinterpret_cast<const char*>(document), document_size);
        const Json outer = Json::parse(raw);
        if (!outer.is_object() || outer.size() != 2 || !outer.contains("envelope") ||
            !outer.contains("signature") || !outer.at("envelope").is_object() ||
            !outer.at("signature").is_string() ||
            outer.dump(-1, ' ', false, Json::error_handler_t::strict) != raw) {
            return refuse(AITUTOR_INVALID_DOCUMENT, "invalid_document", release_id_out,
                          release_id_capacity, reason_out, reason_capacity);
        }
        const Json& envelope = outer.at("envelope");
        static const std::set<std::string> fields = {
            "architecture", "channel", "key_id", "manifest_contract", "min_supported_version", "notes",
            "paused", "platform", "release_id", "required", "rollout_percent", "schema_version",
            "sha256", "size_bytes", "url", "variant", "version"};
        std::set<std::string> supplied;
        for (auto it = envelope.begin(); it != envelope.end(); ++it) supplied.insert(it.key());
        if (supplied != fields || !envelope.at("schema_version").is_number_integer() ||
            envelope.at("schema_version").get<int>() != 2 ||
            envelope.at("manifest_contract") != "mitra-release-envelope/2") {
            return refuse(AITUTOR_INVALID_DOCUMENT, "unsupported_envelope", release_id_out,
                          release_id_capacity, reason_out, reason_capacity);
        }
        const std::string canonical = envelope.dump(-1, ' ', false, Json::error_handler_t::strict);
        std::string key_id, platform, architecture, variant, channel, digest, release_id, signature;
        if (!get_string(envelope, "key_id", &key_id) || !get_string(envelope, "platform", &platform) ||
            !get_string(envelope, "architecture", &architecture) || !get_string(envelope, "variant", &variant) ||
            !get_string(envelope, "channel", &channel) || !get_string(envelope, "sha256", &digest) ||
            !get_string(envelope, "release_id", &release_id) || !get_string(outer, "signature", &signature) ||
            release_id.empty() || digest.size() != 64 ||
            !std::all_of(digest.begin(), digest.end(), [](char ch) {
                return (ch >= '0' && ch <= '9') || (ch >= 'a' && ch <= 'f');
            })) {
            return refuse(AITUTOR_INVALID_DOCUMENT, "invalid_envelope_fields", release_id_out,
                          release_id_capacity, reason_out, reason_capacity);
        }
        const auto& url_value = envelope.at("url");
        const auto& notes_value = envelope.at("notes");
        const auto& rollout_value = envelope.at("rollout_percent");
        const auto& minimum_value = envelope.at("min_supported_version");
        const std::regex release_id_pattern(R"([A-Za-z0-9][A-Za-z0-9._:-]{0,127})");
        const std::regex url_pattern(R"(https://[^/@#\s]+(?:[/?][^\s#]*)?)");
        if (!std::regex_match(release_id, release_id_pattern) || !is_semver(envelope.at("version")) ||
            !url_value.is_string() || !std::regex_match(url_value.get<std::string>(), url_pattern) ||
            !notes_value.is_array() || notes_value.size() > 100 ||
            !std::all_of(notes_value.begin(), notes_value.end(), [](const Json& note) { return note.is_string(); }) ||
            !rollout_value.is_number_integer() || rollout_value.get<int>() < 0 || rollout_value.get<int>() > 100 ||
            !envelope.at("paused").is_boolean() || !envelope.at("required").is_boolean() ||
            (!minimum_value.is_null() && !is_semver(minimum_value)) ||
            (channel != "all" && channel != "pilot") ||
            (platform != "windows" && platform != "macos") ||
            (architecture != "x86_64" && architecture != "arm64") ||
            (platform == "windows" && (architecture != "x86_64" ||
                (variant != "online" && variant != "lite"))) ||
            (platform == "macos" && variant != "standard")) {
            return refuse(AITUTOR_INVALID_DOCUMENT, "unsupported_release_metadata", release_id_out,
                          release_id_capacity, reason_out, reason_capacity);
        }
        if (platform != expected_platform || architecture != expected_architecture || variant != expected_variant ||
            channel != expected_channel) {
            return refuse(AITUTOR_TARGET_MISMATCH, "target_mismatch", release_id_out,
                          release_id_capacity, reason_out, reason_capacity);
        }
        std::array<unsigned char, crypto_sign_PUBLICKEYBYTES> selected_key{};
        bool key_found = false;
        bool key_revoked = false;
#if defined(AITUTOR_TEST_BUILD)
        for (const auto& key : kTestKeys) {
            if (key_id == key.key_id) {
                selected_key = key.public_key;
                key_found = true;
                key_revoked = key.revoked;
                break;
            }
        }
#else
        if (key_id == AITUTOR_RELEASE_KEY_ID) {
            constexpr char key_hex[] = AITUTOR_RELEASE_PUBLIC_KEY_HEX;
            if (sizeof(key_hex) == crypto_sign_PUBLICKEYBYTES * 2 + 1) {
                auto nibble = [](char value) -> int {
                    if (value >= '0' && value <= '9') return value - '0';
                    if (value >= 'a' && value <= 'f') return value - 'a' + 10;
                    if (value >= 'A' && value <= 'F') return value - 'A' + 10;
                    return -1;
                };
                key_found = true;
                for (std::size_t i = 0; i < selected_key.size(); ++i) {
                    const int high = nibble(key_hex[i * 2]);
                    const int low = nibble(key_hex[i * 2 + 1]);
                    if (high < 0 || low < 0) { key_found = false; break; }
                    selected_key[i] = static_cast<unsigned char>((high << 4) | low);
                }
            }
        }
#endif
        if (!key_found) return refuse(AITUTOR_UNKNOWN_KEY, "unknown_key", release_id_out,
                                      release_id_capacity, reason_out, reason_capacity);
        if (key_revoked) return refuse(AITUTOR_REVOKED_KEY, "revoked_key", release_id_out,
                                       release_id_capacity, reason_out, reason_capacity);
        std::array<unsigned char, crypto_sign_BYTES> signature_bytes{};
        std::size_t signature_size = 0;
        if (sodium_base642bin(signature_bytes.data(), signature_bytes.size(), signature.c_str(), signature.size(),
                              nullptr, &signature_size, nullptr, sodium_base64_VARIANT_ORIGINAL) != 0 ||
            signature_size != signature_bytes.size()) {
            return refuse(AITUTOR_INVALID_SIGNATURE, "invalid_signature_encoding", release_id_out,
                          release_id_capacity, reason_out, reason_capacity);
        }
        std::vector<unsigned char> signed_message(sizeof(kEnvelopeDomain) - 1 + canonical.size());
        std::memcpy(signed_message.data(), kEnvelopeDomain, sizeof(kEnvelopeDomain) - 1);
        std::memcpy(signed_message.data() + sizeof(kEnvelopeDomain) - 1, canonical.data(), canonical.size());
        if (crypto_sign_verify_detached(signature_bytes.data(), signed_message.data(), signed_message.size(),
                                        selected_key.data()) != 0) {
            return refuse(AITUTOR_INVALID_SIGNATURE, "invalid_signature", release_id_out,
                          release_id_capacity, reason_out, reason_capacity);
        }
        const auto& size_json = envelope.at("size_bytes");
        if (!size_json.is_number_integer() || size_json.get<std::int64_t>() <= 0) {
            return refuse(AITUTOR_INVALID_DOCUMENT, "invalid_package_size", release_id_out,
                          release_id_capacity, reason_out, reason_capacity);
        }
        const auto package_size = size_json.get<std::uint64_t>();
        const auto package_utf8 = std::u8string(reinterpret_cast<const char8_t*>(package_path));
        if (!verify_package(std::filesystem::path(package_utf8), package_size, digest)) {
            return refuse(AITUTOR_PACKAGE_MISMATCH, "package_mismatch", release_id_out,
                          release_id_capacity, reason_out, reason_capacity);
        }
        copy_text(release_id_out, release_id_capacity, release_id);
        copy_text(reason_out, reason_capacity, "authorized");
        return AITUTOR_AUTHORIZED;
    } catch (...) {
        return refuse(AITUTOR_INVALID_DOCUMENT, "invalid_document", release_id_out,
                      release_id_capacity, reason_out, reason_capacity);
    }
#endif
}
