#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <winternl.h>
#include <tlhelp32.h>
#include <shellapi.h>
#include <winhttp.h>
#include <algorithm>
#include <string>
#include <vector>
#include <iostream>
#include <sstream>
#include <chrono>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <filesystem>
#include <array>
#include <cstdint>
#include <cwctype>
#include <cctype>
#include <regex>
#include <tuple>
#include <thread>
#include <set>
#include <functional>
#include <sodium.h>
#include <nlohmann/json.hpp>

#include "../common/aitutor_release_auth.h"

namespace {

using Json = nlohmann::json;

std::wstring process_image_path(DWORD process_id);

class UniqueHandle {
public:
    explicit UniqueHandle(HANDLE value = nullptr) : value_(value) {}
    ~UniqueHandle() { if (value_ && value_ != INVALID_HANDLE_VALUE) CloseHandle(value_); }
    UniqueHandle(const UniqueHandle&) = delete;
    UniqueHandle& operator=(const UniqueHandle&) = delete;
    HANDLE get() const { return value_; }
    explicit operator bool() const { return value_ && value_ != INVALID_HANDLE_VALUE; }
    void reset() {
        if (value_ && value_ != INVALID_HANDLE_VALUE) CloseHandle(value_);
        value_ = nullptr;
    }
    void reset(HANDLE value) {
        if (value_ == value) return;
        if (value_ && value_ != INVALID_HANDLE_VALUE) CloseHandle(value_);
        value_ = value;
    }
private:
    HANDLE value_;
};

class WinHttpHandle {
public:
    explicit WinHttpHandle(HINTERNET value = nullptr) : value_(value) {}
    ~WinHttpHandle() { if (value_) WinHttpCloseHandle(value_); }
    WinHttpHandle(const WinHttpHandle&) = delete;
    WinHttpHandle& operator=(const WinHttpHandle&) = delete;
    HINTERNET get() const { return value_; }
    explicit operator bool() const { return value_ != nullptr; }
private:
    HINTERNET value_;
};

std::wstring canonical_path(const std::wstring& value);
bool same_path(const std::wstring& left, const std::wstring& right);
bool path_has_reparse_component(const std::filesystem::path& path);

class InstallationLock {
public:
    bool acquire(const std::wstring& lock_path, const std::wstring& root, const std::string& id) {
        static const std::regex uuid(R"(^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$)");
        if (!std::regex_match(id, uuid)) return false;
        const auto canonical_root = canonical_path(root);
        const auto canonical_parent = canonical_path(std::filesystem::path(lock_path).parent_path().native());
        if (canonical_root.empty() || canonical_parent.empty() ||
            !same_path(canonical_parent, std::filesystem::path(canonical_root).parent_path().native()) ||
            std::filesystem::path(lock_path).filename() != L".aitutor-update.lock" ||
            path_has_reparse_component(std::filesystem::path(lock_path).parent_path())) return false;
        handle_.reset(CreateFileW(lock_path.c_str(), GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE,
                                  nullptr, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OPEN_REPARSE_POINT, nullptr));
        if (!handle_ || GetFileType(handle_.get()) != FILE_TYPE_DISK) return false;
        BY_HANDLE_FILE_INFORMATION info{};
        if (!GetFileInformationByHandle(handle_.get(), &info) || (info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) || info.nNumberOfLinks != 1) return false;
        OVERLAPPED overlap{};
        if (!LockFileEx(handle_.get(), LOCKFILE_EXCLUSIVE_LOCK | LOCKFILE_FAIL_IMMEDIATELY, 0, 1, 0, &overlap)) return false;
        locked_ = true;
        return true;
    }
    ~InstallationLock() { if (locked_) { OVERLAPPED overlap{}; UnlockFileEx(handle_.get(), 0, 1, 0, &overlap); } }
private:
    UniqueHandle handle_;
    bool locked_ = false;
};

struct SupervisionResult {
    bool created = false;
    bool assigned = false;
    bool resumed = false;
    bool timed_out = false;
    bool terminated = false;
    bool zero_active_confirmed = false;
    DWORD exit_code = STILL_ACTIVE;
    DWORD peak_active = 0;
    DWORD error = ERROR_SUCCESS;
};

std::wstring format_win32_error(DWORD error) {
    wchar_t* message = nullptr;
    const DWORD count = FormatMessageW(FORMAT_MESSAGE_ALLOCATE_BUFFER | FORMAT_MESSAGE_FROM_SYSTEM |
        FORMAT_MESSAGE_IGNORE_INSERTS, nullptr, error, 0, reinterpret_cast<wchar_t*>(&message), 0, nullptr);
    std::wstring result = count && message ? std::wstring(message, count) : L"message unavailable";
    if (message) LocalFree(message);
    while (!result.empty() && (result.back() == L'\r' || result.back() == L'\n' || result.back() == L' '))
        result.pop_back();
    return result;
}

void log_win32_failure(const wchar_t* stage, DWORD error) {
    std::wcerr << L"NATIVE_DIAGNOSTIC stage=" << stage << L" win32_error=" << error
               << L" (0x" << std::hex << error << std::dec << L") message=\""
               << format_win32_error(error) << L"\"\n";
}

std::wstring quote_arg(const std::wstring& input) {
    std::wstring output = L"\"";
    unsigned slashes = 0;
    for (wchar_t ch : input) {
        if (ch == L'\\') {
            ++slashes;
        } else if (ch == L'\"') {
            output.append(slashes * 2 + 1, L'\\');
            output.push_back(ch);
            slashes = 0;
        } else {
            output.append(slashes, L'\\');
            slashes = 0;
            output.push_back(ch);
        }
    }
    output.append(slashes * 2, L'\\');
    output.push_back(L'\"');
    return output;
}

bool query_active(HANDLE job, DWORD* active) {
    JOBOBJECT_BASIC_ACCOUNTING_INFORMATION info{};
    if (!QueryInformationJobObject(job, JobObjectBasicAccountingInformation,
                                   &info, sizeof(info), nullptr)) return false;
    *active = info.ActiveProcesses;
    return true;
}

SupervisionResult supervise_process(const std::wstring& executable,
                                    const std::wstring& arguments,
                                    DWORD timeout_ms,
                                    bool terminate_on_timeout) {
    SupervisionResult result;
    std::wstring command = quote_arg(executable);
    if (!arguments.empty()) command += L" " + arguments;
    wchar_t working_directory[32768]{};
    const DWORD cwd_length = GetCurrentDirectoryW(static_cast<DWORD>(std::size(working_directory)), working_directory);
    std::wcerr << L"NATIVE_DIAGNOSTIC supervise executable=\"" << executable
               << L"\" arguments=\"" << arguments << L"\" cwd=\""
               << (cwd_length && cwd_length < std::size(working_directory) ? working_directory : L"<unavailable>")
               << L"\" parent_pid=" << GetCurrentProcessId() << L"\n";
    UniqueHandle job(CreateJobObjectW(nullptr, nullptr));
    if (!job) { result.error = GetLastError(); log_win32_failure(L"CreateJobObjectW", result.error); return result; }
    std::wcerr << L"NATIVE_DIAGNOSTIC job_create=success\n";

    JOBOBJECT_EXTENDED_LIMIT_INFORMATION limits{};
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    if (!SetInformationJobObject(job.get(), JobObjectExtendedLimitInformation,
                                 &limits, sizeof(limits))) {
        result.error = GetLastError();
        log_win32_failure(L"SetInformationJobObject", result.error);
        return result;
    }
    std::wcerr << L"NATIVE_DIAGNOSTIC job_kill_on_close=success\n";

    STARTUPINFOW startup{};
    startup.cb = sizeof(startup);
    PROCESS_INFORMATION process{};
    if (!CreateProcessW(executable.c_str(), command.data(), nullptr, nullptr, FALSE,
                        CREATE_SUSPENDED | CREATE_UNICODE_ENVIRONMENT | CREATE_NO_WINDOW,
                        nullptr, nullptr, &startup, &process)) {
        result.error = GetLastError();
        log_win32_failure(L"CreateProcessW", result.error);
        return result;
    }
    UniqueHandle process_handle(process.hProcess);
    UniqueHandle thread_handle(process.hThread);
    result.created = true;
    std::wcerr << L"NATIVE_DIAGNOSTIC process_create=success child_pid=" << process.dwProcessId << L"\n";
    if (!AssignProcessToJobObject(job.get(), process_handle.get())) {
        result.error = GetLastError();
        log_win32_failure(L"AssignProcessToJobObject", result.error);
        TerminateProcess(process_handle.get(), ERROR_ACCESS_DENIED);
        WaitForSingleObject(process_handle.get(), 5000);
        return result;
    }
    result.assigned = true;
    std::wcerr << L"NATIVE_DIAGNOSTIC process_job_assignment=success\n";
    if (ResumeThread(thread_handle.get()) == static_cast<DWORD>(-1)) {
        result.error = GetLastError();
        log_win32_failure(L"ResumeThread", result.error);
        TerminateJobObject(job.get(), ERROR_PROCESS_ABORTED);
        WaitForSingleObject(process_handle.get(), 5000);
        DWORD active = 1;
        result.zero_active_confirmed = query_active(job.get(), &active) && active == 0;
        result.terminated = result.zero_active_confirmed;
        return result;
    }
    result.resumed = true;
    std::wcerr << L"NATIVE_DIAGNOSTIC process_resume=success\n";

    const auto started = std::chrono::steady_clock::now();
    bool process_exited = false;
    for (;;) {
        DWORD active = 0;
        if (!query_active(job.get(), &active)) {
            result.error = GetLastError();
            log_win32_failure(L"QueryInformationJobObject", result.error);
            break;
        }
        if (active > result.peak_active) result.peak_active = active;
        if (WaitForSingleObject(process_handle.get(), 0) == WAIT_OBJECT_0) process_exited = true;
        if (process_exited && active == 0) {
            result.zero_active_confirmed = true;
            if (!GetExitCodeProcess(process_handle.get(), &result.exit_code)) {
                result.error = GetLastError();
                log_win32_failure(L"GetExitCodeProcess", result.error);
                return result;
            }
            std::wcerr << L"NATIVE_DIAGNOSTIC process_exit_code=" << result.exit_code
                       << L" active_processes=0\n";
            return result;
        }
        const auto elapsed = std::chrono::duration_cast<std::chrono::milliseconds>(
            std::chrono::steady_clock::now() - started).count();
        if (elapsed >= timeout_ms) {
            result.timed_out = true;
            break;
        }
        Sleep(25);
    }

    if (terminate_on_timeout) {
        if (!TerminateJobObject(job.get(), ERROR_TIMEOUT)) {
            result.error = GetLastError();
            log_win32_failure(L"TerminateJobObject", result.error);
        } else {
            result.terminated = true;
            std::wcerr << L"NATIVE_DIAGNOSTIC job_termination=success reason=timeout\n";
        }
        const auto termination_deadline = std::chrono::steady_clock::now() + std::chrono::seconds(5);
        do {
            DWORD active = 1;
            if (!query_active(job.get(), &active)) {
                result.error = GetLastError();
                log_win32_failure(L"QueryInformationJobObject_after_termination", result.error);
                break;
            }
            if (active == 0) {
                result.zero_active_confirmed = true;
                break;
            }
            Sleep(25);
        } while (std::chrono::steady_clock::now() < termination_deadline);
        WaitForSingleObject(process_handle.get(), 5000);
        if (!GetExitCodeProcess(process_handle.get(), &result.exit_code)) {
            result.error = GetLastError();
            log_win32_failure(L"GetExitCodeProcess_after_termination", result.error);
        } else {
            std::wcerr << L"NATIVE_DIAGNOSTIC process_exit_code=" << result.exit_code
                       << L" after_termination=1\n";
        }
    }
    return result;
}

std::wstring module_path() {
    std::wstring path(32768, L'\0');
    const DWORD count = GetModuleFileNameW(nullptr, path.data(), static_cast<DWORD>(path.size()));
    if (count == 0 || count >= static_cast<DWORD>(path.size())) return {};
    path.resize(count);
    return path;
}

std::wstring canonical_path(const std::wstring& value) {
    std::error_code error;
    const auto canonical = std::filesystem::canonical(value, error);
    return error ? std::wstring{} : canonical.native();
}

bool same_path(const std::wstring& left, const std::wstring& right) {
    if (left.empty() || right.empty()) return false;
    return CompareStringOrdinal(left.c_str(), -1, right.c_str(), -1, TRUE) == CSTR_EQUAL;
}

bool inside_directory(const std::wstring& child, const std::wstring& parent) {
    if (child.empty() || parent.empty()) return false;
    std::wstring prefix = parent;
    if (!prefix.empty() && prefix.back() != L'\\') prefix.push_back(L'\\');
    if (child.size() <= prefix.size()) return false;
    return CompareStringOrdinal(child.data(), static_cast<int>(prefix.size()),
                                prefix.data(), static_cast<int>(prefix.size()), TRUE) == CSTR_EQUAL;
}

std::wstring utf8_to_wide(const std::string& value) {
    if (value.empty()) return {};
    const int count = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, value.data(),
                                          static_cast<int>(value.size()), nullptr, 0);
    if (count <= 0) return {};
    std::wstring output(static_cast<size_t>(count), L'\0');
    if (MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, value.data(),
                            static_cast<int>(value.size()), output.data(), count) != count) return {};
    return output;
}

std::string wide_to_utf8(const std::wstring& value) {
    if (value.empty()) return {};
    const int count = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, value.data(),
                                          static_cast<int>(value.size()), nullptr, 0, nullptr, nullptr);
    if (count <= 0) return {};
    std::string output(static_cast<size_t>(count), '\0');
    if (WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, value.data(),
                            static_cast<int>(value.size()), output.data(), count, nullptr, nullptr) != count) return {};
    return output;
}

bool path_has_reparse_component(const std::filesystem::path& path) {
    std::filesystem::path component = path.root_path();
    auto part = path.begin();
    if (part != path.end()) ++part;
    for (; part != path.end(); ++part) {
        component /= *part;
        const DWORD attributes = GetFileAttributesW(component.c_str());
        if (attributes == INVALID_FILE_ATTRIBUTES || (attributes & FILE_ATTRIBUTE_REPARSE_POINT) != 0) return true;
    }
    return false;
}

bool read_exact(HANDLE handle, void* destination, DWORD size) {
    auto* output = static_cast<unsigned char*>(destination);
    DWORD offset = 0;
    while (offset < size) {
        DWORD count = 0;
        if (!ReadFile(handle, output + offset, size - offset, &count, nullptr) || count == 0) return false;
        offset += count;
    }
    return true;
}

bool write_exact(HANDLE handle, const void* source, DWORD size) {
    const auto* input = static_cast<const unsigned char*>(source);
    DWORD offset = 0;
    while (offset < size) {
        DWORD count = 0;
        if (!WriteFile(handle, input + offset, size - offset, &count, nullptr) || count == 0) return false;
        offset += count;
    }
    return true;
}

bool read_bounded_frame(HANDLE handle, std::string* frame, DWORD timeout_ms = 30000) {
    if (!frame) return false;
    const ULONGLONG deadline = GetTickCount64() + timeout_ms;
    auto read_available = [&](unsigned char* output, DWORD wanted) {
        DWORD offset = 0;
        while (offset < wanted) {
            DWORD available = 0;
            if (!PeekNamedPipe(handle, nullptr, 0, nullptr, &available, nullptr)) return false;
            if (available) {
                const DWORD amount = std::min(wanted - offset, available);
                DWORD count = 0;
                if (!ReadFile(handle, output + offset, amount, &count, nullptr) || count == 0) return false;
                offset += count;
            } else {
                if (GetTickCount64() >= deadline) return false;
                Sleep(5);
            }
        }
        return true;
    };
    unsigned char prefix[4]{};
    if (!read_available(prefix, sizeof(prefix))) return false;
    const uint32_t size = static_cast<uint32_t>(prefix[0]) |
        (static_cast<uint32_t>(prefix[1]) << 8) | (static_cast<uint32_t>(prefix[2]) << 16) |
        (static_cast<uint32_t>(prefix[3]) << 24);
    if (size == 0 || size > 8192) return false;
    frame->assign(size, '\0');
    return read_available(reinterpret_cast<unsigned char*>(frame->data()), size);
}

bool write_bounded_frame(HANDLE handle, const std::string& frame) {
    if (frame.empty() || frame.size() > 8192) return false;
    std::vector<unsigned char> bytes(sizeof(uint32_t) + frame.size());
    const uint32_t size = static_cast<uint32_t>(frame.size());
    bytes[0] = static_cast<unsigned char>(size & 0xff);
    bytes[1] = static_cast<unsigned char>((size >> 8) & 0xff);
    bytes[2] = static_cast<unsigned char>((size >> 16) & 0xff);
    bytes[3] = static_cast<unsigned char>((size >> 24) & 0xff);
    std::copy(frame.begin(), frame.end(), bytes.begin() + sizeof(uint32_t));

    std::atomic<bool> delivered{false};
    std::thread writer([&]() {
        delivered.store(write_exact(handle, bytes.data(), static_cast<DWORD>(bytes.size())),
                        std::memory_order_release);
    });
    HANDLE writer_handle = static_cast<HANDLE>(writer.native_handle());
    const DWORD wait = WaitForSingleObject(writer_handle, 5000);
    if (wait != WAIT_OBJECT_0) {
        CancelSynchronousIo(writer_handle);
        WaitForSingleObject(writer_handle, INFINITE);
        writer.join();
        return false;
    }
    writer.join();
    return delivered.load(std::memory_order_acquire);
}

bool verify_pending_sidecar_digest(const std::filesystem::path& path, const std::string& expected_hex) {
    if (path_has_reparse_component(path)) return false;
    UniqueHandle file(CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING,
                                  FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OPEN_REPARSE_POINT, nullptr));
    if (!file) return false;
    BY_HANDLE_FILE_INFORMATION info{};
    if (!GetFileInformationByHandle(file.get(), &info) ||
        (info.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) != 0 ||
        info.nNumberOfLinks != 1 || info.nFileSizeHigh != 0 || info.nFileSizeLow > 64 * 1024) return false;
    std::vector<unsigned char> bytes(info.nFileSizeLow);
    if (!read_exact(file.get(), bytes.data(), info.nFileSizeLow)) return false;
    std::array<unsigned char, crypto_hash_sha256_BYTES> digest{};
    crypto_hash_sha256(digest.data(), bytes.data(), bytes.size());
    static constexpr char hex[] = "0123456789abcdef";
    std::string actual;
    for (auto byte : digest) { actual.push_back(hex[byte >> 4]); actual.push_back(hex[byte & 15]); }
    return actual == expected_hex;
}

bool read_regular_file(const std::filesystem::path& path, std::size_t maximum,
                       std::vector<unsigned char>* bytes) {
    if (!bytes || path_has_reparse_component(path)) return false;
    UniqueHandle file(CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING,
                                  FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OPEN_REPARSE_POINT, nullptr));
    if (!file) return false;
    BY_HANDLE_FILE_INFORMATION info{};
    if (!GetFileInformationByHandle(file.get(), &info) ||
        (info.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) != 0 ||
        info.nNumberOfLinks != 1 || info.nFileSizeHigh != 0 || info.nFileSizeLow > maximum) return false;
    bytes->resize(info.nFileSizeLow);
    return read_exact(file.get(), bytes->data(), info.nFileSizeLow);
}

void lifecycle_milestone(const wchar_t* name) {
#if defined(AITUTOR_SUPERVISOR_TEST_BUILD)
    std::wcerr << L"NATIVE_DIAGNOSTIC lifecycle=" << name << L"\n";
#else
    (void)name;
#endif
}

bool sha256_regular_file(const std::filesystem::path& path, std::string* output) {
    lifecycle_milestone(L"sha256_regular_file_start");
    if (!output || path_has_reparse_component(path)) return false;
    UniqueHandle file(CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING,
                                  FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OPEN_REPARSE_POINT, nullptr));
    if (!file) return false;
    BY_HANDLE_FILE_INFORMATION info{};
    if (!GetFileInformationByHandle(file.get(), &info) ||
        (info.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) != 0 ||
        info.nNumberOfLinks != 1) return false;
    crypto_hash_sha256_state state{};
    if (crypto_hash_sha256_init(&state) != 0) return false;
    std::array<unsigned char, 64 * 1024> buffer{};
    for (;;) {
        DWORD count = 0;
        if (!ReadFile(file.get(), buffer.data(), static_cast<DWORD>(buffer.size()), &count, nullptr)) return false;
        if (count == 0) break;
        if (crypto_hash_sha256_update(&state, buffer.data(), count) != 0) return false;
    }
    std::array<unsigned char, crypto_hash_sha256_BYTES> digest{};
    if (crypto_hash_sha256_final(&state, digest.data()) != 0) return false;
    static constexpr char hex[] = "0123456789abcdef";
    output->clear();
    output->reserve(digest.size() * 2);
    for (const auto byte : digest) { output->push_back(hex[byte >> 4]); output->push_back(hex[byte & 15]); }
    lifecycle_milestone(L"sha256_regular_file_complete");
    return true;
}

std::string sha256_text(const std::string& value) {
    std::array<unsigned char, crypto_hash_sha256_BYTES> digest{};
    crypto_hash_sha256(digest.data(), reinterpret_cast<const unsigned char*>(value.data()), value.size());
    static constexpr char hex[] = "0123456789abcdef";
    std::string output;
    output.reserve(digest.size() * 2);
    for (const auto byte : digest) { output.push_back(hex[byte >> 4]); output.push_back(hex[byte & 15]); }
    return output;
}

bool canonical_installation_id(const std::string& value) {
    static const std::regex pattern(
        R"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})");
    return std::regex_match(value, pattern);
}

std::string immutable_package_name(const Json& envelope, const std::string& signature) {
    if (!envelope.is_object() || !envelope.contains("url") || !envelope.at("url").is_string() ||
        !envelope.contains("sha256") || !envelope.at("sha256").is_string()) return {};
    std::string url = envelope.at("url").get<std::string>();
    const auto query = url.find_first_of("?#");
    if (query != std::string::npos) url.resize(query);
    const auto slash = url.find_last_of('/');
    std::string basename = url.substr(slash == std::string::npos ? 0 : slash + 1);
    std::string safe;
    for (const unsigned char ch : basename) {
        if ((ch >= 'a' && ch <= 'z') || (ch >= 'A' && ch <= 'Z') ||
            (ch >= '0' && ch <= '9') || ch == '.' || ch == '-' || ch == '_') {
            safe.push_back(static_cast<char>(ch));
        }
    }
    if (safe.empty() || safe == "." || safe == "..") safe = "AITutor-update.package";
    const auto dot = safe.find_last_of('.');
    std::string stem = safe;
    std::string suffix;
    if (dot != std::string::npos && dot != 0) {
        stem = safe.substr(0, dot);
        suffix = safe.substr(dot);
    }
    const auto digest = envelope.at("sha256").get<std::string>();
    if (digest.size() != 64) return {};
    return stem.substr(0, 72) + "." + digest + "." + sha256_text(signature).substr(0, 32) +
           suffix.substr(0, 16);
}

struct PendingAuthorization {
    int status = AITUTOR_INVALID_DOCUMENT;
    std::string reason = "invalid_pending_update";
    std::string release_id;
    std::filesystem::path package_path;
    std::string target_version;
    std::string package_sha256;
    std::uint64_t package_size = 0;
};

PendingAuthorization authorize_pending_sidecar(const std::filesystem::path& sidecar,
                                                const std::filesystem::path& install_root,
                                                const std::filesystem::path& data_root,
                                                const std::string& installation_id,
                                                const std::string& expected_sidecar_digest) {
    PendingAuthorization result;
    if (!canonical_installation_id(installation_id) || path_has_reparse_component(sidecar) ||
        path_has_reparse_component(install_root) || path_has_reparse_component(data_root)) {
        result.reason = "unsafe_installation_identity_or_path";
        return result;
    }
    const auto expected_cache = std::filesystem::path(canonical_path(data_root.native())) /
                                L"cache" / L"updates";
    const auto canonical_sidecar = canonical_path(sidecar.native());
    if (canonical_sidecar.empty() || !same_path(std::filesystem::path(canonical_sidecar).parent_path().native(),
                                                canonical_path(expected_cache.native()))) {
        result.reason = "pending_sidecar_outside_update_cache";
        return result;
    }
    std::size_t sidecar_count = 0;
    std::error_code directory_error;
    std::filesystem::directory_iterator entry(expected_cache, directory_error);
    const std::filesystem::directory_iterator end;
    while (!directory_error && entry != end) {
        const auto filename = entry->path().filename().native();
        constexpr wchar_t suffix[] = L".release.json";
        if (filename.size() >= std::size(suffix) - 1 &&
            filename.compare(filename.size() - (std::size(suffix) - 1), std::size(suffix) - 1, suffix) == 0) {
            ++sidecar_count;
            if (!same_path(canonical_path(entry->path().native()), canonical_sidecar)) {
                result.reason = "multiple_pending_sidecars";
                return result;
            }
        }
        entry.increment(directory_error);
    }
    if (directory_error || sidecar_count != 1) {
        result.reason = "pending_sidecar_missing_or_cache_unavailable";
        return result;
    }
    std::vector<unsigned char> sidecar_bytes;
    if (!read_regular_file(sidecar, 64 * 1024, &sidecar_bytes)) {
        result.reason = "unsafe_pending_sidecar";
        return result;
    }
    const std::string raw(sidecar_bytes.begin(), sidecar_bytes.end());
    if (sha256_text(raw) != expected_sidecar_digest) {
        result.reason = "pending_sidecar_changed_after_handoff";
        return result;
    }
    Json pending;
    try {
        pending = Json::parse(raw);
        if (pending.dump(-1, ' ', false, Json::error_handler_t::strict) != raw ||
            !pending.is_object() || pending.size() != 4 ||
            !pending.contains("installation_id") || !pending.contains("package_file") ||
            !pending.contains("schema_version") || !pending.contains("signed_release") ||
            !pending.at("schema_version").is_number_integer() || pending.at("schema_version") != 1 ||
            !pending.at("installation_id").is_string() ||
            pending.at("installation_id").get<std::string>() != installation_id ||
            !pending.at("package_file").is_string() || !pending.at("signed_release").is_object()) {
            result.reason = "malformed_pending_sidecar";
            return result;
        }
    } catch (...) {
        result.reason = "malformed_pending_sidecar";
        return result;
    }

    const Json& signed_release = pending.at("signed_release");
    if (signed_release.size() != 2 || !signed_release.contains("envelope") ||
        !signed_release.contains("signature") || !signed_release.at("envelope").is_object() ||
        !signed_release.at("signature").is_string()) {
        result.reason = "malformed_signed_release";
        return result;
    }
    const std::string signature = signed_release.at("signature").get<std::string>();
    const std::string expected_name = immutable_package_name(signed_release.at("envelope"), signature);
    const std::string package_file = pending.at("package_file").get<std::string>();
    if (expected_name.empty() || package_file != expected_name ||
        std::filesystem::path(package_file).filename().string() != package_file ||
        std::filesystem::path(canonical_sidecar).filename().native() !=
            std::filesystem::path(utf8_to_wide(package_file + ".release.json")).native()) {
        result.reason = "pending_package_name_mismatch";
        return result;
    }
    const auto package = expected_cache / utf8_to_wide(expected_name);
    result.package_path = package;

    std::vector<unsigned char> local_id_bytes;
    if (!read_regular_file(data_root / L"config" / L"update-installation-id", 64, &local_id_bytes)) {
        result.reason = "installation_identity_unavailable";
        return result;
    }
    std::string local_id(local_id_bytes.begin(), local_id_bytes.end());
    while (!local_id.empty() && (local_id.back() == '\n' || local_id.back() == '\r')) local_id.pop_back();
    if (local_id != installation_id) {
        result.reason = "installation_identity_mismatch";
        return result;
    }

    std::vector<unsigned char> build_bytes;
    if (!read_regular_file(install_root / L"config" / L"build.json", 64 * 1024, &build_bytes)) {
        result.reason = "installed_build_identity_unavailable";
        return result;
    }
    std::string expected_platform, expected_architecture, expected_variant, expected_channel;
    try {
        const Json build = Json::parse(std::string(build_bytes.begin(), build_bytes.end()));
        if (!build.is_object() || !build.contains("platform") || !build.at("platform").is_string() ||
            !build.contains("architecture") || !build.at("architecture").is_string() ||
            !build.contains("install_variant") || !build.at("install_variant").is_string() ||
            !build.contains("update_channel") || !build.at("update_channel").is_string()) {
            result.reason = "installed_build_identity_invalid";
            return result;
        }
        expected_platform = build.at("platform").get<std::string>();
        expected_architecture = build.at("architecture").get<std::string>();
        expected_variant = build.at("install_variant").get<std::string>();
        expected_channel = build.at("update_channel").get<std::string>();
    } catch (...) {
        result.reason = "installed_build_identity_invalid";
        return result;
    }
#if defined(_M_X64) || defined(__x86_64__)
    if (expected_platform != "windows" || expected_architecture != "x86_64") {
        result.status = AITUTOR_TARGET_MISMATCH;
        result.reason = "installed_target_does_not_match_native_runtime";
        return result;
    }
#else
    result.status = AITUTOR_TARGET_MISMATCH;
    result.reason = "unsupported_native_runtime_architecture";
    return result;
#endif

    const std::string release_document = signed_release.dump(-1, ' ', false,
        Json::error_handler_t::strict);
    try {
        const auto& envelope = signed_release.at("envelope");
        result.target_version = envelope.at("version").get<std::string>();
        result.package_sha256 = envelope.at("sha256").get<std::string>();
        result.package_size = envelope.at("size_bytes").get<std::uint64_t>();
    } catch (...) {
        result.reason = "malformed_signed_release";
        return result;
    }
    const std::string package_utf8 = wide_to_utf8(package.native());
    char release_id[160]{};
    char reason[160]{};
    result.status = aitutor_authorize_release_v2(
        reinterpret_cast<const unsigned char*>(release_document.data()), release_document.size(),
        package_utf8.c_str(), expected_platform.c_str(), expected_architecture.c_str(),
        expected_variant.c_str(), expected_channel.c_str(), release_id, sizeof(release_id),
        reason, sizeof(reason));
    result.reason = reason;
    result.release_id = release_id;
    return result;
}

bool write_transaction_record(const std::filesystem::path& journal, const Json& record) {
    if (path_has_reparse_component(journal.parent_path()) ||
        (std::filesystem::exists(journal) && path_has_reparse_component(journal))) return false;
    const auto temporary = journal.parent_path() /
        (L".aitutor-transaction-" + utf8_to_wide(sha256_text(record.dump()).substr(0, 24)) + L".tmp");
    const auto bytes = record.dump(-1, ' ', false, Json::error_handler_t::strict);
    UniqueHandle file(CreateFileW(temporary.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_NEW,
                                  FILE_ATTRIBUTE_NORMAL | FILE_FLAG_WRITE_THROUGH, nullptr));
    if (!file) return false;
    DWORD written = 0;
    const bool saved = WriteFile(file.get(), bytes.data(), static_cast<DWORD>(bytes.size()), &written, nullptr) &&
        written == bytes.size() && FlushFileBuffers(file.get());
    file.reset();
    if (!saved) { DeleteFileW(temporary.c_str()); return false; }
    if (!MoveFileExW(temporary.c_str(), journal.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
        DeleteFileW(temporary.c_str());
        return false;
    }
    return true;
}

bool tree_digest(const std::filesystem::path& root, std::string* digest_out) {
    lifecycle_milestone(L"tree_digest_start");
    if (!digest_out || path_has_reparse_component(root)) return false;
    std::vector<std::filesystem::path> entries;
    std::error_code error;
    for (std::filesystem::recursive_directory_iterator it(root, error), end; !error && it != end; it.increment(error)) {
        const auto path = it->path();
        const DWORD attributes = GetFileAttributesW(path.c_str());
        if (attributes == INVALID_FILE_ATTRIBUTES || (attributes & FILE_ATTRIBUTE_REPARSE_POINT) != 0) return false;
        if ((attributes & FILE_ATTRIBUTE_DIRECTORY) == 0) {
            std::string ignored;
            lifecycle_milestone(L"tree_digest_file_safety_hash_start");
            if (!sha256_regular_file(path, &ignored)) return false;
        }
        entries.push_back(path);
    }
    if (error) return false;
    std::sort(entries.begin(), entries.end(), [&](const auto& left, const auto& right) {
        return left.lexically_relative(root).native() < right.lexically_relative(root).native();
    });
    std::string material = "MITRA-WINDOWS-APP-TREE-v1\n";
    for (const auto& path : entries) {
        material += wide_to_utf8(path.lexically_relative(root).native());
        material.push_back('\0');
        const DWORD attributes = GetFileAttributesW(path.c_str());
        if ((attributes & FILE_ATTRIBUTE_DIRECTORY) != 0) material += "D\n";
        else {
            std::string digest;
            lifecycle_milestone(L"tree_digest_file_content_hash_start");
            if (!sha256_regular_file(path, &digest)) return false;
            material += "F:" + digest + "\n";
        }
    }
    *digest_out = sha256_text(material);
    lifecycle_milestone(L"tree_digest_complete");
    return true;
}

bool copy_application_tree(const std::filesystem::path& source, const std::filesystem::path& destination,
                           std::string* digest_out) {
    lifecycle_milestone(L"copy_application_tree_start");
    if (!digest_out || !tree_digest(source, digest_out) || path_has_reparse_component(destination.parent_path()) ||
        std::filesystem::exists(destination)) return false;
    std::error_code error;
    std::filesystem::create_directory(destination, error);
    if (error) return false;
    for (std::filesystem::recursive_directory_iterator it(source, error), end; !error && it != end; it.increment(error)) {
        const auto relative = it->path().lexically_relative(source);
        const auto target = destination / relative;
        const DWORD attributes = GetFileAttributesW(it->path().c_str());
        if (attributes == INVALID_FILE_ATTRIBUTES || (attributes & FILE_ATTRIBUTE_REPARSE_POINT) != 0) { error = std::make_error_code(std::errc::permission_denied); break; }
        if ((attributes & FILE_ATTRIBUTE_DIRECTORY) != 0) std::filesystem::create_directory(target, error);
        else if (!CopyFileW(it->path().c_str(), target.c_str(), TRUE)) error = std::error_code(GetLastError(), std::system_category());
        if (error) break;
    }
    std::string copied;
    if (error || !tree_digest(destination, &copied) || copied != *digest_out) {
        std::filesystem::remove_all(destination, error);
        lifecycle_milestone(L"copy_application_tree_failed");
        return false;
    }
    lifecycle_milestone(L"copy_application_tree_complete");
    return true;
}

bool restore_application_tree(const std::filesystem::path& backup, const std::filesystem::path& root,
                              const std::string& expected_digest, const std::string& transaction_id) {
    std::string actual;
    if (!tree_digest(backup, &actual) || actual != expected_digest ||
        path_has_reparse_component(root.parent_path()) ||
        (std::filesystem::exists(root) && path_has_reparse_component(root))) return false;
    const auto staged = root.parent_path() / (L"." + root.filename().native() + L".restore-" + utf8_to_wide(transaction_id));
    const auto displaced = root.parent_path() / (L"." + root.filename().native() + L".failed-" + utf8_to_wide(transaction_id));
    std::string current_digest;
    if (std::filesystem::exists(root)) {
        if (tree_digest(root, &current_digest) && current_digest == expected_digest) {
            std::error_code ignored; std::filesystem::remove_all(displaced, ignored);
            std::filesystem::remove_all(staged, ignored);
            return !ignored;
        }
    }
    std::string staged_digest;
    if (std::filesystem::exists(staged)) {
        if (!tree_digest(staged, &staged_digest) || staged_digest != expected_digest) return false;
    } else if (!copy_application_tree(backup, staged, &staged_digest) || staged_digest != expected_digest) return false;
    if (std::filesystem::exists(root) && !std::filesystem::exists(displaced) &&
        !MoveFileExW(root.c_str(), displaced.c_str(), MOVEFILE_WRITE_THROUGH)) return false;
    if (!std::filesystem::exists(root) &&
        !MoveFileExW(staged.c_str(), root.c_str(), MOVEFILE_WRITE_THROUGH)) return false;
    if (std::filesystem::exists(root) && !tree_digest(root, &current_digest)) return false;
    if (current_digest != expected_digest) return false;
    std::error_code ignored;
    std::filesystem::remove_all(displaced, ignored);
    return !ignored;
}

bool run_and_wait(const std::wstring& executable, const std::wstring& arguments,
                  DWORD timeout_ms, DWORD* exit_code) {
    std::wstring command = quote_arg(executable) + L" " + arguments;
    STARTUPINFOW startup{}; startup.cb = sizeof(startup);
    PROCESS_INFORMATION process{};
    if (!CreateProcessW(executable.c_str(), command.data(), nullptr, nullptr, FALSE, CREATE_NO_WINDOW,
                        nullptr, std::filesystem::path(executable).parent_path().c_str(), &startup, &process)) return false;
    UniqueHandle child(process.hProcess), thread(process.hThread);
    const DWORD waited = WaitForSingleObject(child.get(), timeout_ms);
    if (waited != WAIT_OBJECT_0) { TerminateProcess(child.get(), ERROR_TIMEOUT); WaitForSingleObject(child.get(), 10000); return false; }
    DWORD code = ERROR_GEN_FAILURE;
    if (!GetExitCodeProcess(child.get(), &code)) return false;
    if (exit_code) *exit_code = code;
    return code == 0;
}

bool valid_application_health(DWORD http_status, const std::string& body) {
    if (http_status != 200 || body.empty() || body.size() > 4096) return false;
    try {
        const auto health = Json::parse(body);
        return health.is_object() && health.value("status", std::string{}) == "ok" &&
               !health.value("version", std::string{}).empty();
    } catch (...) { return false; }
}

bool wait_for_application_processes(const std::filesystem::path& root, DWORD timeout_ms) {
    const auto canonical_root = canonical_path(root.native());
    if (canonical_root.empty()) return false;
    const ULONGLONG deadline = GetTickCount64() + timeout_ms;
    for (;;) {
        bool found = false;
        UniqueHandle snapshot(CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0));
        if (!snapshot || snapshot.get() == INVALID_HANDLE_VALUE) return false;
        PROCESSENTRY32W entry{}; entry.dwSize = sizeof(entry);
        if (!Process32FirstW(snapshot.get(), &entry)) return false;
        do {
            if (entry.th32ProcessID == GetCurrentProcessId()) continue;
            const auto image = canonical_path(process_image_path(entry.th32ProcessID));
            if (image.empty()) {
                if (_wcsicmp(entry.szExeFile, L"python.exe") == 0 ||
                    _wcsicmp(entry.szExeFile, L"pythonw.exe") == 0) return false;
                continue;
            }
            const auto root_prefix = canonical_root.back() == L'\\' ? canonical_root : canonical_root + L'\\';
            if (image.size() >= root_prefix.size() &&
                CompareStringOrdinal(image.data(), static_cast<int>(root_prefix.size()),
                                     root_prefix.data(), static_cast<int>(root_prefix.size()), TRUE) == CSTR_EQUAL) {
                found = true;
                break;
            }
        } while (Process32NextW(snapshot.get(), &entry));
        if (!found) return true;
        if (GetTickCount64() >= deadline) return false;
        Sleep(250);
    }
}

bool stop_launched_child(HANDLE child, DWORD exit_code) {
    if (!child || child == INVALID_HANDLE_VALUE) return false;
    if (WaitForSingleObject(child, 0) == WAIT_OBJECT_0) return true;
    if (!TerminateProcess(child, exit_code) && WaitForSingleObject(child, 0) != WAIT_OBJECT_0) return false;
    return WaitForSingleObject(child, 10000) == WAIT_OBJECT_0;
}

bool launch_application(const std::filesystem::path& root, bool wait_for_stability) {
    const auto pythonw = root / L"python" / L"pythonw.exe";
    const auto launcher = root / L"launcher" / L"aitutor_launcher.py";
    if (path_has_reparse_component(pythonw) || path_has_reparse_component(launcher) ||
        !std::filesystem::is_regular_file(pythonw) || !std::filesystem::is_regular_file(launcher)) return false;
    std::wstring command = quote_arg(pythonw.native()) + L" " + quote_arg(launcher.native());
    STARTUPINFOW startup{}; startup.cb = sizeof(startup);
    PROCESS_INFORMATION process{};
    if (!CreateProcessW(pythonw.c_str(), command.data(), nullptr, nullptr, FALSE, CREATE_NO_WINDOW,
                        nullptr, root.c_str(), &startup, &process)) return false;
    UniqueHandle child(process.hProcess), thread(process.hThread);
    if (!wait_for_stability) return true;
    WinHttpHandle session(WinHttpOpen(L"MITRA updater health check/1", WINHTTP_ACCESS_TYPE_NO_PROXY,
                                     WINHTTP_NO_PROXY_NAME, WINHTTP_NO_PROXY_BYPASS, 0));
    if (!session) {
        if (!stop_launched_child(child.get(), ERROR_WINHTTP_INTERNAL_ERROR))
            WaitForSingleObject(child.get(), INFINITE);
        return false;
    }
    WinHttpSetTimeouts(session.get(), 1000, 1000, 1000, 1000);
    const ULONGLONG deadline = GetTickCount64() + 5 * 60 * 1000;
    ULONGLONG healthy_since = 0;
    while (GetTickCount64() < deadline) {
        if (WaitForSingleObject(child.get(), 0) == WAIT_OBJECT_0) return false;
        bool healthy = false;
        WinHttpHandle connection(WinHttpConnect(session.get(), L"127.0.0.1", 8756, 0));
        if (connection) {
            WinHttpHandle request(WinHttpOpenRequest(connection.get(), L"GET", L"/health", nullptr,
                WINHTTP_NO_REFERER, WINHTTP_DEFAULT_ACCEPT_TYPES, 0));
            if (request && WinHttpSendRequest(request.get(), WINHTTP_NO_ADDITIONAL_HEADERS, 0,
                    WINHTTP_NO_REQUEST_DATA, 0, 0, 0) && WinHttpReceiveResponse(request.get(), nullptr)) {
                DWORD status = 0, length = sizeof(status);
                if (WinHttpQueryHeaders(request.get(), WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER,
                        WINHTTP_HEADER_NAME_BY_INDEX, &status, &length, WINHTTP_NO_HEADER_INDEX) && status == 200) {
                    std::string body;
                    std::array<char, 1024> buffer{};
                    DWORD received = 0;
                    while (WinHttpReadData(request.get(), buffer.data(), static_cast<DWORD>(buffer.size()), &received) && received) {
                        if (body.size() + received > 4096) { body.clear(); break; }
                        body.append(buffer.data(), received);
                    }
                    healthy = valid_application_health(status, body);
                }
            }
        }
        if (healthy && WaitForSingleObject(child.get(), 0) == WAIT_TIMEOUT) {
            if (healthy_since == 0) healthy_since = GetTickCount64();
            if (GetTickCount64() - healthy_since >= 15 * 1000) return true;
        } else healthy_since = 0;
        Sleep(1000);
    }
    if (!stop_launched_child(child.get(), ERROR_TIMEOUT))
        WaitForSingleObject(child.get(), INFINITE);
    return false;
}

bool verify_installed_build(const std::filesystem::path& root, const std::string& expected_version) {
    std::vector<unsigned char> bytes;
    if (!read_regular_file(root / L"config" / L"build.json", 64 * 1024, &bytes)) return false;
    try {
        const auto build = Json::parse(std::string(bytes.begin(), bytes.end()));
        if (!build.is_object() || !build.contains("app_version") ||
            build.at("app_version").get<std::string>() != expected_version) return false;
    } catch (...) { return false; }
    DWORD exit_code = ERROR_GEN_FAILURE;
    return run_and_wait((root / L"python" / L"python.exe").native(),
        quote_arg((root / L"launcher" / L"aitutor_launcher.py").native()) + L" --check",
        10 * 60 * 1000, &exit_code);
}

struct UpdateTransactionHooks {
    std::function<bool()> install;
    std::function<bool()> verify;
    std::function<bool()> launch_and_check_health;
};

bool execute_update_transaction(const std::filesystem::path& root, const std::filesystem::path& data_root,
                                const std::string& install_id, const std::string& transaction_id,
                                const std::filesystem::path& sidecar, const std::filesystem::path& package,
                                const std::string& package_digest, const std::string& previous_version,
                                const std::string& target_version, const UpdateTransactionHooks& hooks) {
    if (!hooks.install || !hooks.verify || !hooks.launch_and_check_health ||
        !canonical_installation_id(install_id) || !canonical_installation_id(transaction_id) ||
        package_digest.size() != 64 || previous_version.empty() || target_version.empty() ||
        path_has_reparse_component(root) || path_has_reparse_component(data_root) ||
        path_has_reparse_component(sidecar) || path_has_reparse_component(package)) return false;
    const auto journal = data_root / L"cache" / L"updates" / L"transaction.json";
    const auto backup = root.parent_path() /
        (L"." + root.filename().native() + L".aitutor-update-backup-" + utf8_to_wide(transaction_id));
    if (std::filesystem::exists(journal) || std::filesystem::exists(backup)) return false;
    std::error_code log_error;
    std::filesystem::create_directories(data_root / L"logs", log_error);
    if (log_error) return false;
    std::string backup_digest;
    if (!copy_application_tree(root, backup, &backup_digest)) return false;
    Json state = {{"schema", 1}, {"installation_id", install_id}, {"transaction_id", transaction_id},
        {"root", wide_to_utf8(root.native())}, {"backup", wide_to_utf8(backup.native())},
        {"backup_sha256", backup_digest}, {"package", wide_to_utf8(package.native())},
        {"package_sha256", package_digest}, {"previous_version", previous_version},
        {"target_version", target_version}, {"state", "backup_ready"}};
    if (!write_transaction_record(journal, state)) {
        std::error_code ignored; std::filesystem::remove_all(backup, ignored); return false;
    }
    state["state"] = "installer_running";
    if (!write_transaction_record(journal, state)) {
        std::error_code ignored; std::filesystem::remove_all(backup, ignored); DeleteFileW(journal.c_str()); return false;
    }
    const bool installed = hooks.install();
    state["state"] = installed ? "installed" : "rollback_required";
    if (!write_transaction_record(journal, state)) return false;
    const bool healthy_build = installed && hooks.verify();
    auto rollback = [&]() {
        state["state"] = "rollback_in_progress";
        if (!write_transaction_record(journal, state) ||
            !restore_application_tree(backup, root, backup_digest, transaction_id)) return false;
        state["state"] = "rolled_back";
        if (!write_transaction_record(journal, state)) return false;
        if (!DeleteFileW(journal.c_str())) return false;
        DeleteFileW(sidecar.c_str());
        DeleteFileW(package.c_str());
        return hooks.launch_and_check_health();
    };
    if (!healthy_build) return rollback();
    state["state"] = "health_check_passed";
    if (!write_transaction_record(journal, state)) return false;
    if (!hooks.launch_and_check_health()) return rollback();
    state["state"] = "completed";
    if (!write_transaction_record(journal, state)) return false;
    std::error_code cleanup_error;
    std::filesystem::remove_all(backup, cleanup_error);
    if (cleanup_error || !DeleteFileW(journal.c_str())) return false;
    DeleteFileW(sidecar.c_str());
    DeleteFileW(package.c_str());
    return true;
}

bool install_authorized_update(const PendingAuthorization& authorization, const std::filesystem::path& root,
                               const std::filesystem::path& data_root, const std::string& install_id,
                               const std::filesystem::path& sidecar, const std::string& sidecar_digest,
                               const std::string& transaction_id) {
    if (authorization.status != AITUTOR_AUTHORIZED || authorization.package_path.empty() ||
        authorization.target_version.empty() || authorization.package_sha256.size() != 64 ||
        authorization.package_size == 0 ||
        !canonical_installation_id(install_id) || transaction_id.empty() ||
        path_has_reparse_component(authorization.package_path) || path_has_reparse_component(root) ||
        path_has_reparse_component(data_root)) return false;
    const auto checked = authorize_pending_sidecar(sidecar, root, data_root, install_id, sidecar_digest);
    if (checked.status != AITUTOR_AUTHORIZED || checked.package_path != authorization.package_path ||
        checked.package_sha256 != authorization.package_sha256 || checked.package_size != authorization.package_size ||
        checked.target_version != authorization.target_version || checked.release_id != authorization.release_id) return false;
    UniqueHandle package_guard(CreateFileW(authorization.package_path.c_str(), GENERIC_READ, FILE_SHARE_READ,
        nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OPEN_REPARSE_POINT, nullptr));
    BY_HANDLE_FILE_INFORMATION package_info{};
    std::string locked_package_digest;
    if (!package_guard || !GetFileInformationByHandle(package_guard.get(), &package_info) ||
        (package_info.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) != 0 ||
        package_info.nNumberOfLinks != 1 ||
        (static_cast<std::uint64_t>(package_info.nFileSizeHigh) << 32 | package_info.nFileSizeLow) != authorization.package_size ||
        !sha256_regular_file(authorization.package_path, &locked_package_digest) ||
        locked_package_digest != authorization.package_sha256 || !wait_for_application_processes(root, 5 * 60 * 1000)) return false;
    std::vector<unsigned char> old_build;
    if (!read_regular_file(root / L"config" / L"build.json", 64 * 1024, &old_build)) return false;
    std::string previous_version;
    try { previous_version = Json::parse(std::string(old_build.begin(), old_build.end())).at("app_version").get<std::string>(); }
    catch (...) { return false; }
    const auto log = data_root / L"logs" / L"update-installer.log";
    const auto args = L"/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /LOG=" + quote_arg(log.native());
    UpdateTransactionHooks hooks;
    hooks.install = [&]() {
        DWORD installer_exit = ERROR_GEN_FAILURE;
        return run_and_wait(authorization.package_path.native(), args, 30 * 60 * 1000, &installer_exit);
    };
    hooks.verify = [&]() { return verify_installed_build(root, authorization.target_version); };
    hooks.launch_and_check_health = [&]() { return launch_application(root, true); };
    return execute_update_transaction(root, data_root, install_id, transaction_id, sidecar,
        authorization.package_path, authorization.package_sha256, previous_version,
        authorization.target_version, hooks);
}

bool recover_interrupted_update(const std::filesystem::path& data_root, const std::filesystem::path& root,
                                const std::string& installation_id, const std::filesystem::path& sidecar,
                                bool* recovered) {
    if (!recovered) return false;
    *recovered = false;
    const auto journal = data_root / L"cache" / L"updates" / L"transaction.json";
    if (!std::filesystem::exists(journal)) return true;
    std::vector<unsigned char> bytes;
    if (!read_regular_file(journal, 64 * 1024, &bytes)) return false;
    try {
        const auto state = Json::parse(std::string(bytes.begin(), bytes.end()));
        if (!state.is_object() || state.at("schema") != 1 ||
            state.at("installation_id").get<std::string>() != installation_id ||
            state.at("root").get<std::string>() != wide_to_utf8(root.native())) return false;
        const auto backup = std::filesystem::u8path(state.at("backup").get<std::string>());
        const auto transaction_id = state.at("transaction_id").get<std::string>();
        const auto digest = state.at("backup_sha256").get<std::string>();
        const auto package = std::filesystem::u8path(state.at("package").get<std::string>());
        const auto transaction_state = state.at("state").get<std::string>();
        if (!canonical_installation_id(transaction_id) || digest.size() != 64 ||
            !std::all_of(digest.begin(), digest.end(), [](unsigned char ch) { return std::isxdigit(ch) != 0; })) return false;
        const auto expected_backup = root.parent_path() /
            (L"." + root.filename().native() + L".aitutor-update-backup-" + utf8_to_wide(transaction_id));
        if (!same_path(backup.native(), expected_backup.native())) return false;
        const auto expected_cache = data_root / L"cache" / L"updates";
        if ((std::filesystem::exists(backup) && path_has_reparse_component(backup)) ||
            (transaction_state != "completed" && transaction_state != "rolled_back" && !std::filesystem::exists(backup)) ||
            path_has_reparse_component(package.parent_path()) ||
            (std::filesystem::exists(package) && path_has_reparse_component(package)) ||
            !same_path(std::filesystem::path(canonical_path(package.parent_path().native())).native(),
                       canonical_path(expected_cache.native()))) return false;
        bool rolled_back = transaction_state != "completed" && transaction_state != "rolled_back";
        if (rolled_back) {
            if (!restore_application_tree(backup, root, digest, transaction_id)) return false;
        }
        std::vector<unsigned char> build_bytes;
        if (!read_regular_file(root / L"config" / L"build.json", 64 * 1024, &build_bytes)) return false;
        const auto expected_version = state.at(rolled_back ? "previous_version" : "target_version").get<std::string>();
        try {
            const auto build = Json::parse(std::string(build_bytes.begin(), build_bytes.end()));
            if (!build.is_object() || build.at("app_version").get<std::string>() != expected_version) return false;
        } catch (...) { return false; }
        std::error_code ignored;
        if (std::filesystem::exists(backup)) std::filesystem::remove_all(backup, ignored);
        if (ignored || !DeleteFileW(journal.c_str())) return false;
        DeleteFileW(sidecar.c_str());
        DeleteFileW(package.c_str());
        *recovered = true;
        return launch_application(root, true);
    } catch (...) { return false; }
}

std::wstring process_image_path(DWORD process_id) {
    UniqueHandle process(OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, process_id));
    if (!process) return {};
    std::wstring path(32768, L'\0');
    DWORD size = static_cast<DWORD>(path.size());
    if (!QueryFullProcessImageNameW(process.get(), 0, path.data(), &size)) return {};
    path.resize(size);
    return path;
}

bool valid_launcher_process(DWORD pid, const std::wstring& root) {
    const auto image = canonical_path(process_image_path(pid));
    const auto python = canonical_path((std::filesystem::path(root) / L"python" / L"python.exe").native());
    const auto pythonw = canonical_path((std::filesystem::path(root) / L"python" / L"pythonw.exe").native());
    if (!(same_path(image, python) || same_path(image, pythonw))) return false;

    using NtQueryInformationProcessFn = NTSTATUS(NTAPI*)(HANDLE, PROCESSINFOCLASS, PVOID, ULONG, PULONG);
    const auto ntdll = GetModuleHandleW(L"ntdll.dll");
    const auto query = ntdll ? reinterpret_cast<NtQueryInformationProcessFn>(
        GetProcAddress(ntdll, "NtQueryInformationProcess")) : nullptr;
    if (!query) return false;
    // The Windows SDK exposes the parent-process field as Reserved3 in some
    // winternl.h versions; NtQueryInformationProcess still returns the stable
    // PROCESS_BASIC_INFORMATION layout.
    struct ProcessBasicInformationWithParent {
        NTSTATUS exit_status;
        PPEB peb_base_address;
        ULONG_PTR affinity_mask;
        LONG base_priority;
        ULONG_PTR unique_process_id;
        ULONG_PTR inherited_from_unique_process_id;
    } supervisor_info{};
    if (query(GetCurrentProcess(), ProcessBasicInformation, &supervisor_info,
              sizeof(supervisor_info), nullptr) < 0 ||
        static_cast<DWORD>(supervisor_info.inherited_from_unique_process_id) != pid) return false;

    UniqueHandle launcher(OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, pid));
    if (!launcher) return false;
    constexpr auto command_line_info = static_cast<PROCESSINFOCLASS>(60); // ProcessCommandLineInformation
    ULONG needed = 0;
    query(launcher.get(), command_line_info, nullptr, 0, &needed);
    if (needed < sizeof(UNICODE_STRING) || needed > 64 * 1024) return false;
    std::vector<unsigned char> buffer(needed);
    if (query(launcher.get(), command_line_info, buffer.data(), needed, &needed) < 0) return false;
    const auto* command = reinterpret_cast<const UNICODE_STRING*>(buffer.data());
    const auto begin = reinterpret_cast<ULONG_PTR>(buffer.data());
    const auto end = begin + buffer.size();
    const auto chars = reinterpret_cast<ULONG_PTR>(command->Buffer);
    if (!command->Buffer || command->Length == 0 || command->Length % sizeof(wchar_t) != 0 ||
        chars < begin || chars + command->Length > end) return false;
    const std::wstring command_text(command->Buffer, command->Length / sizeof(wchar_t));
    int argc = 0;
    LPWSTR* argv = CommandLineToArgvW(command_text.c_str(), &argc);
    if (!argv) return false;
    bool valid = argc >= 2 && same_path(canonical_path(argv[0]), image) &&
        same_path(canonical_path(argv[1]), canonical_path(
            (std::filesystem::path(root) / L"launcher" / L"aitutor_launcher.py").native()));
    LocalFree(argv);
    return valid;
}

struct AuthenticatedRequestContext {
    int protocol_version = 0;
    std::string installation_uuid;
    std::string transaction_id;
    std::string session_id;
    std::string pipe_identifier;
};

bool derive_session_key(const std::array<unsigned char, crypto_auth_hmacsha256_KEYBYTES>& secret,
                        const AuthenticatedRequestContext& context,
                        std::array<unsigned char, 32>* output) {
    if (!output || context.protocol_version != 2) return false;
    static constexpr char domain[] = "MITRA-AITUTOR-WINDOWS-SESSION-HMAC-V1";
    std::vector<unsigned char> message;
    const auto append_u16 = [&](size_t n) {
        message.push_back(static_cast<unsigned char>((n >> 8) & 0xff));
        message.push_back(static_cast<unsigned char>(n & 0xff));
    };
    const auto append_text = [&](const std::string& value) {
        if (value.size() > 65535) return false;
        append_u16(value.size());
        message.insert(message.end(), value.begin(), value.end());
        return true;
    };
    append_u16(sizeof(domain) - 1);
    message.insert(message.end(), domain, domain + sizeof(domain) - 1);
    const uint32_t version = 2;
    message.push_back(static_cast<unsigned char>((version >> 24) & 0xff));
    message.push_back(static_cast<unsigned char>((version >> 16) & 0xff));
    message.push_back(static_cast<unsigned char>((version >> 8) & 0xff));
    message.push_back(static_cast<unsigned char>(version & 0xff));
    if (!append_text(context.installation_uuid) || !append_text(context.transaction_id) ||
        !append_text(context.session_id) || !append_text(context.pipe_identifier)) return false;
    return crypto_generichash(output->data(), output->size(), message.data(), message.size(),
                              secret.data(), secret.size()) == 0;
}

bool authenticate_request_frame(const std::string& frame,
                                const std::array<unsigned char, crypto_auth_hmacsha256_KEYBYTES>& token,
                                const std::wstring& expected_root, DWORD expected_pid,
                                const std::string& expected_install_id,
                                const std::wstring& expected_data_root,
                                std::filesystem::path* sidecar_out, std::string* sidecar_digest_out,
                                AuthenticatedRequestContext* context_out) {
    try {
        const auto outer = Json::parse(frame);
        if (!outer.is_object() || outer.size() != 2 || !outer.contains("payload") || !outer.contains("mac") ||
            !outer["payload"].is_object() || !outer["mac"].is_string() ||
            outer.dump(-1, ' ', false, Json::error_handler_t::strict) != frame) return false;
        const auto& payload = outer["payload"];
        if (payload.size() != 10 || !payload.contains("data_root") || !payload.contains("installation_id") ||
            !payload.contains("launcher_pid") ||
            !payload.contains("pending_sidecar") || !payload.contains("pending_sidecar_sha256") ||
            !payload.contains("pipe_identifier") || !payload.contains("protocol_version") || !payload.contains("root") || !payload.contains("session_id") ||
            !payload.contains("transaction_id") || !payload["session_id"].is_string() ||
            !payload["transaction_id"].is_string() || !payload["protocol_version"].is_number_integer() ||
            payload["protocol_version"].get<int>() != 2) return false;
        const std::string session = payload["session_id"].get<std::string>();
        if (session.size() != 32 || !std::all_of(session.begin(), session.end(), [](char ch) {
                return (ch >= '0' && ch <= '9') || (ch >= 'a' && ch <= 'f');
            })) return false;
        const std::string transaction = payload["transaction_id"].get<std::string>();
        const std::string pipe_id = payload["pipe_identifier"].get<std::string>();
        static constexpr char pipe_prefix[] = "mitra-aitutor-";
        if (pipe_id.size() != sizeof(pipe_prefix) - 1 + 32 || pipe_id.compare(0, sizeof(pipe_prefix) - 1, pipe_prefix) != 0 ||
            !std::all_of(pipe_id.begin() + sizeof(pipe_prefix) - 1, pipe_id.end(), [](char ch) {
                return (ch >= '0' && ch <= '9') || (ch >= 'a' && ch <= 'f');
            })) return false;
        static const std::regex uuid_pattern(R"(^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$)");
        if (!std::regex_match(transaction, uuid_pattern)) return false;
        const std::string canonical = payload.dump(-1, ' ', false, Json::error_handler_t::strict);
        std::array<unsigned char, crypto_auth_hmacsha256_BYTES> expected{};
        if (crypto_auth_hmacsha256(expected.data(),
                reinterpret_cast<const unsigned char*>(canonical.data()), canonical.size(), token.data()) != 0) return false;
        const std::string mac = outer["mac"].get<std::string>();
        if (mac.size() != crypto_auth_hmacsha256_BYTES * 2) return false;
        std::array<unsigned char, crypto_auth_hmacsha256_BYTES> provided{};
        for (size_t i = 0; i < provided.size(); ++i) {
            const auto byte = mac.substr(i * 2, 2);
            char* parse_end = nullptr;
            const auto value = std::strtoul(byte.c_str(), &parse_end, 16);
            if (!parse_end || *parse_end || value > 255) return false;
            provided[i] = static_cast<unsigned char>(value);
        }
        if (sodium_memcmp(expected.data(), provided.data(), provided.size()) != 0 ||
            payload["installation_id"].get<std::string>() != expected_install_id ||
            payload["launcher_pid"].get<DWORD>() != expected_pid ||
            !same_path(utf8_to_wide(payload["root"].get<std::string>()), expected_root) ||
            !same_path(utf8_to_wide(payload["data_root"].get<std::string>()), expected_data_root)) return false;
        const std::filesystem::path sidecar = std::filesystem::u8path(payload["pending_sidecar"].get<std::string>());
        const std::string sidecar_digest = payload["pending_sidecar_sha256"].get<std::string>();
        if (!sidecar.is_absolute() || sidecar.filename().native().size() < 12 ||
            sidecar.filename().native().find(L".release.json") == std::wstring::npos ||
            sidecar_digest.size() != 64 || !std::all_of(sidecar_digest.begin(), sidecar_digest.end(), [](char ch) {
                return (ch >= '0' && ch <= '9') || (ch >= 'a' && ch <= 'f');
            })) return false;
        if (sidecar_out) *sidecar_out = sidecar;
        if (sidecar_digest_out) *sidecar_digest_out = sidecar_digest;
        AuthenticatedRequestContext verified;
        verified.protocol_version = 2;
        verified.installation_uuid = payload["installation_id"].get<std::string>();
        verified.transaction_id = transaction;
        verified.session_id = session;
        verified.pipe_identifier = pipe_id;
        if (context_out) *context_out = std::move(verified);
        return true;
    } catch (...) {
        return false;
    }
}

class OneUseRequestGate {
public:
    bool accept(const std::string& frame,
                const std::array<unsigned char, crypto_auth_hmacsha256_KEYBYTES>& token,
                const std::wstring& root, DWORD pid, const std::string& install_id,
                const std::wstring& data_root,
                std::filesystem::path* sidecar_out = nullptr, std::string* sidecar_digest_out = nullptr,
                AuthenticatedRequestContext* context_out = nullptr) {
        if (used_) return false;
        used_ = true;
        return authenticate_request_frame(frame, token, root, pid, install_id, data_root,
                                          sidecar_out, sidecar_digest_out, context_out);
    }
private:
    bool used_ = false;
};

class SessionValidator {
public:
    SessionValidator(const std::array<unsigned char, crypto_auth_hmacsha256_KEYBYTES>& secret,
                     std::string installation_uuid, std::string transaction_id, std::string session_id)
        : secret_(secret), installation_uuid_(std::move(installation_uuid)),
          transaction_id_(std::move(transaction_id)), session_id_(std::move(session_id)) {}

    bool accept(const std::string& frame, std::string* type_out = nullptr) {
        try {
            const Json message = Json::parse(frame);
            static const std::set<std::string> fields = {"version", "type", "installation_uuid",
                "transaction_id", "session_id", "sequence", "authentication"};
            if (!message.is_object() || message.size() != fields.size() || terminal_) return false;
            for (const auto& field : fields) if (!message.contains(field)) return false;
            if (!message["version"].is_number_integer() || message["version"].get<int>() != 1 ||
                !message["type"].is_string() || !message["installation_uuid"].is_string() ||
                !message["transaction_id"].is_string() || !message["session_id"].is_string() ||
                !message["sequence"].is_number_unsigned() || !message["authentication"].is_string()) return false;
            const std::string type = message["type"].get<std::string>();
            static const std::set<std::string> types = {"HELLO", "AUTHENTICATE", "READY", "HEARTBEAT", "STATUS", "COMPLETE", "ERROR"};
            if (!types.count(type) || message["installation_uuid"].get<std::string>() != installation_uuid_ ||
                message["transaction_id"].get<std::string>() != transaction_id_ ||
                message["session_id"].get<std::string>() != session_id_ ||
                message["sequence"].get<uint64_t>() != sequence_ + 1) return false;
            Json body = message;
            const std::string provided_hex = body["authentication"].get<std::string>();
            body.erase("authentication");
            const std::string canonical = body.dump(-1, ' ', false, Json::error_handler_t::strict);
            std::array<unsigned char, crypto_auth_hmacsha256_BYTES> expected{};
            if (crypto_auth_hmacsha256(expected.data(), reinterpret_cast<const unsigned char*>(canonical.data()),
                                       canonical.size(), secret_.data()) != 0 ||
                provided_hex.size() != expected.size() * 2) return false;
            std::array<unsigned char, crypto_auth_hmacsha256_BYTES> provided{};
            for (size_t i = 0; i < provided.size(); ++i) {
                char* end = nullptr;
                const auto value = std::strtoul(provided_hex.substr(i * 2, 2).c_str(), &end, 16);
                if (!end || *end || value > 255) return false;
                provided[i] = static_cast<unsigned char>(value);
            }
            if (sodium_memcmp(expected.data(), provided.data(), provided.size()) != 0) return false;
            ++sequence_;
            terminal_ = type == "COMPLETE" || type == "ERROR";
            if (type_out) *type_out = type;
            return true;
        } catch (...) { return false; }
    }
private:
    std::array<unsigned char, crypto_auth_hmacsha256_KEYBYTES> secret_;
    std::string installation_uuid_, transaction_id_, session_id_;
    uint64_t sequence_ = 0;
    bool terminal_ = false;
};

struct SecretToken {
    std::array<unsigned char, crypto_auth_hmacsha256_KEYBYTES> value{};
    ~SecretToken() { sodium_memzero(value.data(), value.size()); }
};

int broker_mode(int argc, wchar_t** argv) {
    // Handles are capabilities supplied only through the restricted STARTUPINFOEX handle list.
    if (argc != 11) return 30;
    wchar_t* end = nullptr;
    const auto request_value = _wcstoui64(argv[2], &end, 10);
    if (!end || *end != L'\0' || request_value == 0) return 30;
    const auto response_value = _wcstoui64(argv[3], &end, 10);
    if (!end || *end != L'\0' || response_value == 0 || response_value == request_value) return 30;
    UniqueHandle request(reinterpret_cast<HANDLE>(static_cast<ULONG_PTR>(request_value)));
    UniqueHandle response(reinterpret_cast<HANDLE>(static_cast<ULONG_PTR>(response_value)));
    const std::wstring root = canonical_path(argv[4]);
    wchar_t* pid_end = nullptr;
    const auto launcher_pid_value = wcstoul(argv[5], &pid_end, 10);
    if (root.empty() || !pid_end || *pid_end != L'\0' || launcher_pid_value == 0) return 30;
    const DWORD launcher_pid = static_cast<DWORD>(launcher_pid_value);
    std::string install_id;
    for (const wchar_t ch : std::wstring(argv[6])) {
        if (ch > 0x7f) return 30;
        install_id.push_back(static_cast<char>(ch));
    }
    if (install_id.size() != 36) return 30;
    InstallationLock installation_lock;
    if (!installation_lock.acquire(argv[10], root, install_id)) return 37;
    const auto data_root = canonical_path(argv[7]);
    wchar_t local_app_data_buffer[32768]{};
    const DWORD local_app_data_size = GetEnvironmentVariableW(
        L"LOCALAPPDATA", local_app_data_buffer, static_cast<DWORD>(std::size(local_app_data_buffer)));
    const auto local_app_data = local_app_data_size > 0 &&
        local_app_data_size < std::size(local_app_data_buffer)
        ? canonical_path(local_app_data_buffer) : std::wstring{};
    const auto source_exe = canonical_path(argv[8]);
    const std::string expected_digest = wide_to_utf8(argv[9]);
    const auto expected_source = canonical_path((std::filesystem::path(root) / L"launcher" /
                                                  L"aitutor_supervisor.exe").native());
    const auto expected_stage_dir = canonical_path((std::filesystem::path(data_root) / L"cache" /
                                                     L"supervisor").native());
    const auto current_exe = canonical_path(module_path());
    const auto expected_stage_exe = canonical_path((std::filesystem::path(expected_stage_dir) /
        (L"aitutor_supervisor." + utf8_to_wide(expected_digest) + L".exe")).native());
    std::string source_digest, current_digest;
    if (data_root.empty() || local_app_data.empty() || !inside_directory(data_root, local_app_data) ||
        source_exe.empty() || expected_source.empty() || expected_stage_dir.empty() ||
        expected_stage_exe.empty() ||
        !same_path(source_exe, expected_source) ||
        !same_path(std::filesystem::path(current_exe).parent_path().native(), expected_stage_dir) ||
        !same_path(current_exe, expected_stage_exe) ||
        expected_digest.size() != 64 ||
        !std::all_of(expected_digest.begin(), expected_digest.end(), [](char ch) {
            return (ch >= '0' && ch <= '9') || (ch >= 'a' && ch <= 'f');
        }) || path_has_reparse_component(root) || path_has_reparse_component(data_root) ||
        path_has_reparse_component(source_exe) || path_has_reparse_component(current_exe) ||
        !sha256_regular_file(source_exe, &source_digest) ||
        !sha256_regular_file(current_exe, &current_digest) || source_digest != current_digest ||
        source_digest != expected_digest || GetFileType(request.get()) != FILE_TYPE_PIPE ||
        GetFileType(response.get()) != FILE_TYPE_PIPE || !valid_launcher_process(launcher_pid, root)) return 31;
    BOOL in_job = FALSE;
    if (!IsProcessInJob(GetCurrentProcess(), nullptr, &in_job) || in_job) return 32;
    if (sodium_init() < 0) return 33;

    SecretToken token;
    if (!read_exact(request.get(), token.value.data(), static_cast<DWORD>(token.value.size()))) return 34;
    const unsigned char ready = 1;
    if (!write_exact(response.get(), &ready, 1)) return 34;

    DWORD frame_size = 0;
    if (!read_exact(request.get(), &frame_size, sizeof(frame_size)) || frame_size == 0 || frame_size > 8192) return 35;
    std::string frame(frame_size, '\0');
    if (!read_exact(request.get(), frame.data(), frame_size)) return 35;
    std::filesystem::path pending_sidecar;
    std::string pending_sidecar_digest;
    AuthenticatedRequestContext authenticated_context;
    OneUseRequestGate gate;
    if (!gate.accept(frame, token.value, root, launcher_pid, install_id, data_root, &pending_sidecar,
                     &pending_sidecar_digest, &authenticated_context) ||
        !verify_pending_sidecar_digest(pending_sidecar, pending_sidecar_digest)) return 36;
    if (authenticated_context.protocol_version != 2 || authenticated_context.installation_uuid != install_id ||
        authenticated_context.transaction_id.empty() || authenticated_context.session_id.empty()) return 36;
    std::array<unsigned char, 32> session_key{};
    if (!derive_session_key(token.value, authenticated_context, &session_key)) return 36;
    Json ack_body = {{"version", 1}, {"type", "READY"},
        {"installation_uuid", authenticated_context.installation_uuid},
        {"transaction_id", authenticated_context.transaction_id},
        {"session_id", authenticated_context.session_id}, {"sequence", 1}};
    const std::string ack_canonical = ack_body.dump(-1, ' ', false, Json::error_handler_t::strict);
    std::array<unsigned char, crypto_auth_hmacsha256_BYTES> ack_mac{};
    if (crypto_auth_hmacsha256(ack_mac.data(), reinterpret_cast<const unsigned char*>(ack_canonical.data()),
                               ack_canonical.size(), session_key.data()) != 0) return 36;
    static constexpr char ack_hex[] = "0123456789abcdef";
    std::string ack_auth;
    for (auto byte : ack_mac) { ack_auth.push_back(ack_hex[byte >> 4]); ack_auth.push_back(ack_hex[byte & 15]); }
    ack_body["authentication"] = ack_auth;
    if (!write_bounded_frame(response.get(), ack_body.dump(-1, ' ', false, Json::error_handler_t::strict))) return 36;

    // First post-READY exchange: client STATUS sequence 1, supervisor STATUS sequence 2
    // (READY already consumed outbound sequence 1).
    std::string status_frame;
    if (!read_bounded_frame(request.get(), &status_frame, 30000)) return 36;
    SessionValidator inbound_session(session_key, authenticated_context.installation_uuid,
        authenticated_context.transaction_id, authenticated_context.session_id);
    std::string inbound_type;
    if (!inbound_session.accept(status_frame, &inbound_type) || inbound_type != "STATUS") return 36;

    Json status_body = {{"version", 1}, {"type", "STATUS"},
        {"installation_uuid", authenticated_context.installation_uuid},
        {"transaction_id", authenticated_context.transaction_id},
        {"session_id", authenticated_context.session_id}, {"sequence", 2}};
    const std::string status_canonical = status_body.dump(-1, ' ', false, Json::error_handler_t::strict);
    std::array<unsigned char, crypto_auth_hmacsha256_BYTES> status_mac{};
    if (crypto_auth_hmacsha256(status_mac.data(), reinterpret_cast<const unsigned char*>(status_canonical.data()),
                               status_canonical.size(), session_key.data()) != 0) return 36;
    std::string status_auth;
    for (auto byte : status_mac) { status_auth.push_back(ack_hex[byte >> 4]); status_auth.push_back(ack_hex[byte & 15]); }
    status_body["authentication"] = status_auth;
    if (!write_bounded_frame(response.get(), status_body.dump(-1, ' ', false, Json::error_handler_t::strict))) return 36;

        // The launcher owns all app processes. The broker remains outside that job and
        // cannot replace application files until the launcher and every root process exit.
        UniqueHandle launcher(OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, FALSE, launcher_pid));
        if (!launcher) return 39;
        if (WaitForSingleObject(launcher.get(), 0) != WAIT_TIMEOUT) return 39;
        if (WaitForSingleObject(launcher.get(), 5 * 60 * 1000) != WAIT_OBJECT_0) return 39;
        BOOL still_in_job = FALSE;
        if (!IsProcessInJob(GetCurrentProcess(), nullptr, &still_in_job) || still_in_job) return 32;
        bool recovered = false;
        if (!recover_interrupted_update(std::filesystem::path(data_root), std::filesystem::path(root),
                                        install_id, pending_sidecar, &recovered)) return 41;
        if (recovered) return 0;
        const auto authorization = authorize_pending_sidecar(
            pending_sidecar, std::filesystem::path(root), std::filesystem::path(data_root), install_id,
            pending_sidecar_digest);
        if (authorization.status != AITUTOR_AUTHORIZED) {
            std::wcout << L"{\"status\":\"authorization_refused\",\"reason\":\""
                       << utf8_to_wide(authorization.reason) << L"\"}\n";
            launch_application(std::filesystem::path(root), false);
            return authorization.status;
        }
#if defined(AITUTOR_SUPERVISOR_TEST_BUILD)
        // Broker integration tests stop at authorization so test packages never reach Inno.
        return 40;
#else
        const bool installed = install_authorized_update(authorization, std::filesystem::path(root),
            std::filesystem::path(data_root), install_id, pending_sidecar, pending_sidecar_digest,
            authenticated_context.transaction_id);
        if (installed) return 0;
        const auto journal = std::filesystem::path(data_root) / L"cache" / L"updates" / L"transaction.json";
        if (std::filesystem::exists(journal)) return 42;  // preserve recovery evidence; next launch recovers.
        return launch_application(std::filesystem::path(root), true) ? 43 : 44;
#endif
}

#if defined(AITUTOR_SUPERVISOR_TEST_BUILD)
std::wstring self_arguments(const std::wstring& tail) {
    return L"--test-child " + tail;
}

int child_mode(int argc, wchar_t** argv) {
    if (argc < 3) return 90;
    const std::wstring mode = argv[2];
    if (mode == L"member") {
        BOOL in_job = FALSE;
        return IsProcessInJob(GetCurrentProcess(), nullptr, &in_job) && in_job ? 0 : 91;
    }
    if (mode == L"outside") {
        BOOL in_job = FALSE;
        return IsProcessInJob(GetCurrentProcess(), nullptr, &in_job) && !in_job ? 0 : 96;
    }
    if (mode == L"handles") {
        ULONG_PTR intended = argc > 3 ? static_cast<ULONG_PTR>(_wcstoui64(argv[3], nullptr, 10)) : 0;
        ULONG_PTR unrelated = argc > 4 ? static_cast<ULONG_PTR>(_wcstoui64(argv[4], nullptr, 10)) : 0;
        DWORD intended_flags = 0, unrelated_flags = 0;
        const bool has_intended = intended && GetHandleInformation(reinterpret_cast<HANDLE>(intended), &intended_flags);
        const bool has_unrelated = unrelated && GetHandleInformation(reinterpret_cast<HANDLE>(unrelated), &unrelated_flags);
        return has_intended && !has_unrelated ? 0 : 97;
    }
    if (mode == L"sleep") {
        const DWORD delay = argc > 3 ? static_cast<DWORD>(_wtoi(argv[3])) : 100;
        Sleep(delay);
        return 0;
    }
    if (mode == L"spawn") {
        const DWORD child_delay = argc > 3 ? static_cast<DWORD>(_wtoi(argv[3])) : 1000;
        const std::wstring exe = module_path();
        std::wstring command = quote_arg(exe) + L" --test-child sleep " + std::to_wstring(child_delay);
        STARTUPINFOW startup{};
        startup.cb = sizeof(startup);
        PROCESS_INFORMATION child{};
        if (!CreateProcessW(exe.c_str(), command.data(), nullptr, nullptr, FALSE,
                            CREATE_NO_WINDOW, nullptr, nullptr, &startup, &child)) return 92;
        CloseHandle(child.hThread);
        CloseHandle(child.hProcess);
        Sleep(400);
        return 0;
    }
    if (mode == L"breakaway") {
        const std::wstring exe = module_path();
        std::wstring command = quote_arg(exe) + L" --test-child sleep 100";
        STARTUPINFOW startup{};
        startup.cb = sizeof(startup);
        PROCESS_INFORMATION child{};
        const BOOL created = CreateProcessW(exe.c_str(), command.data(), nullptr, nullptr, FALSE,
                                            CREATE_NO_WINDOW | CREATE_BREAKAWAY_FROM_JOB,
                                            nullptr, nullptr, &startup, &child);
        if (created) {
            TerminateProcess(child.hProcess, ERROR_ACCESS_DENIED);
            CloseHandle(child.hThread);
            CloseHandle(child.hProcess);
            return 93;
        }
        return GetLastError() == ERROR_ACCESS_DENIED ? 0 : 94;
    }
    return 95;
}

bool expect(bool condition, const wchar_t* name) {
    std::wcout << (condition ? L"PASS " : L"FAIL ") << name << L"\n";
    return condition;
}

std::vector<unsigned char> read_bytes(const std::filesystem::path& path) {
    std::ifstream input(path, std::ios::binary);
    return std::vector<unsigned char>(std::istreambuf_iterator<char>(input),
                                      std::istreambuf_iterator<char>());
}

int run_native_tests(const std::filesystem::path& fixture_dir) {
    // Keep native CI diagnostics visible even when a Windows API failure aborts the process.
    std::wcout << std::unitbuf;
    std::wcerr << std::unitbuf;
    const std::wstring self = module_path();
    if (self.empty()) return 10;
    std::wcerr << L"NATIVE_DIAGNOSTIC suite_start executable=\"" << self
               << L"\" fixture_dir=\"" << fixture_dir.native()
               << L"\" parent_pid=" << GetCurrentProcessId() << L"\n";
    bool ok = true;

    STARTUPINFOW child_startup{};
    child_startup.cb = sizeof(child_startup);
    PROCESS_INFORMATION health_client_failure_child{};
    std::wstring health_client_failure_command = quote_arg(self) + L" --test-child sleep 30000";
    bool health_client_failure_stopped = CreateProcessW(self.c_str(), health_client_failure_command.data(),
        nullptr, nullptr, FALSE, CREATE_NO_WINDOW, nullptr, nullptr, &child_startup,
        &health_client_failure_child) != 0;
    if (!health_client_failure_stopped) {
        const DWORD error = GetLastError();
        log_win32_failure(L"health_client_failure_CreateProcessW", error);
    } else {
        std::wcerr << L"NATIVE_DIAGNOSTIC health_client_failure_child_pid="
                   << health_client_failure_child.dwProcessId << L"\n";
    }
    if (health_client_failure_stopped) {
        CloseHandle(health_client_failure_child.hThread);
        health_client_failure_stopped = stop_launched_child(health_client_failure_child.hProcess,
            ERROR_WINHTTP_INTERNAL_ERROR) &&
            WaitForSingleObject(health_client_failure_child.hProcess, 0) == WAIT_OBJECT_0;
        CloseHandle(health_client_failure_child.hProcess);
    }
    ok &= expect(health_client_failure_stopped,
        L"health client initialization failure stops the launched application before rollback");

    bool handoff_auth = false;
    bool handoff_replay = false;
    bool handoff_modified = false;
    bool context_exact = false, transaction_rejected = false, session_rejected = false;
    bool invalid_mac_no_context = false, invalid_version_no_context = false;
    bool session_status_valid = false;
    bool session_bad_hmac_rejected = false;
    bool shared_session_fixtures = false;
    bool kdf_vector = false, kdf_session_bound = false, kdf_transaction_bound = false;
    bool kdf_install_bound = false, kdf_secret_bound = false, kdf_bad_context_rejected = false;
    bool kdf_bad_length_rejected = false;
    if (sodium_init() >= 0) {
        std::array<unsigned char, crypto_auth_hmacsha256_KEYBYTES> token{};
        token.fill(0x5a);
        const auto root = std::filesystem::path(self).parent_path().parent_path().native();
        const auto data_root = (std::filesystem::temp_directory_path() / L"mitra-native-data").native();
        Json payload = {{"data_root", wide_to_utf8(data_root)},
                        {"installation_id", "ad8ef0a8-8372-4409-9fb5-abbfecdb2407"},
                        {"launcher_pid", GetCurrentProcessId()},
                        {"pending_sidecar", wide_to_utf8((std::filesystem::temp_directory_path() /
                                                          L"package.release.json").native())},
                        {"pending_sidecar_sha256", std::string(64, '0')},
                        {"pipe_identifier", "mitra-aitutor-0123456789abcdef0123456789abcdef"},
                        {"protocol_version", 2},
                        {"root", wide_to_utf8(root)},
                        {"session_id", "0123456789abcdef0123456789abcdef"},
                        {"transaction_id", "a48ef0a8-8372-4409-9fb5-abbfecdb2407"}};
        const auto canonical = payload.dump(-1, ' ', false, Json::error_handler_t::strict);
        std::array<unsigned char, crypto_auth_hmacsha256_BYTES> mac{};
        crypto_auth_hmacsha256(mac.data(), reinterpret_cast<const unsigned char*>(canonical.data()),
                               canonical.size(), token.data());
        static constexpr char hex[] = "0123456789abcdef";
        std::string mac_text;
        for (auto byte : mac) { mac_text.push_back(hex[byte >> 4]); mac_text.push_back(hex[byte & 15]); }
        const std::string frame = Json({{"payload", payload}, {"mac", mac_text}})
                                      .dump(-1, ' ', false, Json::error_handler_t::strict);
        OneUseRequestGate gate;
        AuthenticatedRequestContext verified_context;
        handoff_auth = gate.accept(frame, token, root, GetCurrentProcessId(),
                                   "ad8ef0a8-8372-4409-9fb5-abbfecdb2407", data_root,
                                   nullptr, nullptr, &verified_context);
        context_exact = handoff_auth && verified_context.protocol_version == 2 &&
            verified_context.installation_uuid == "ad8ef0a8-8372-4409-9fb5-abbfecdb2407" &&
            verified_context.transaction_id == "a48ef0a8-8372-4409-9fb5-abbfecdb2407" &&
            verified_context.session_id == "0123456789abcdef0123456789abcdef" &&
            verified_context.pipe_identifier == "mitra-aitutor-0123456789abcdef0123456789abcdef";
        handoff_replay = !gate.accept(frame, token, root, GetCurrentProcessId(),
                                      "ad8ef0a8-8372-4409-9fb5-abbfecdb2407", data_root);
        auto changed_payload = payload;
        changed_payload["installation_id"] = "ad8ef0a8-8372-4409-9fb5-abbfecdb2408";
        const std::string changed = Json({{"payload", changed_payload}, {"mac", mac_text}})
                                        .dump(-1, ' ', false, Json::error_handler_t::strict);
        OneUseRequestGate changed_gate;
        handoff_modified = !changed_gate.accept(changed, token, root, GetCurrentProcessId(),
                                                "ad8ef0a8-8372-4409-9fb5-abbfecdb2407", data_root);
        auto changed_transaction = payload;
        changed_transaction["transaction_id"] = "a48ef0a8-8372-4409-9fb5-abbfecdb2408";
        auto tx_frame = Json({{"payload", changed_transaction}, {"mac", mac_text}}).dump(-1, ' ', false, Json::error_handler_t::strict);
        OneUseRequestGate tx_gate;
        AuthenticatedRequestContext tx_context;
        transaction_rejected = !tx_gate.accept(tx_frame, token, root, GetCurrentProcessId(),
            "ad8ef0a8-8372-4409-9fb5-abbfecdb2407", data_root, nullptr, nullptr, &tx_context) && tx_context.transaction_id.empty();
        auto changed_session = payload;
        changed_session["session_id"] = "fedcba9876543210fedcba9876543210";
        auto sid_frame = Json({{"payload", changed_session}, {"mac", mac_text}}).dump(-1, ' ', false, Json::error_handler_t::strict);
        OneUseRequestGate sid_gate;
        AuthenticatedRequestContext sid_context;
        session_rejected = !sid_gate.accept(sid_frame, token, root, GetCurrentProcessId(),
            "ad8ef0a8-8372-4409-9fb5-abbfecdb2407", data_root, nullptr, nullptr, &sid_context) && sid_context.session_id.empty();
        OneUseRequestGate mac_gate;
        AuthenticatedRequestContext mac_context;
        invalid_mac_no_context = !mac_gate.accept(Json({{"payload", payload}, {"mac", std::string(64, '0')}})
            .dump(-1, ' ', false, Json::error_handler_t::strict), token, root, GetCurrentProcessId(),
            "ad8ef0a8-8372-4409-9fb5-abbfecdb2407", data_root, nullptr, nullptr, &mac_context) && mac_context.installation_uuid.empty();
        auto wrong_version = payload; wrong_version["protocol_version"] = 3;
        OneUseRequestGate version_gate;
        AuthenticatedRequestContext version_context;
        invalid_version_no_context = !version_gate.accept(Json({{"payload", wrong_version}, {"mac", mac_text}})
            .dump(-1, ' ', false, Json::error_handler_t::strict), token, root, GetCurrentProcessId(),
            "ad8ef0a8-8372-4409-9fb5-abbfecdb2407", data_root, nullptr, nullptr, &version_context) && version_context.installation_uuid.empty();

        const std::string install_uuid = "ad8ef0a8-8372-4409-9fb5-abbfecdb2407";
        const std::string transaction_uuid = "a48ef0a8-8372-4409-9fb5-abbfecdb2407";
        const std::string session_id = "0123456789abcdef0123456789abcdef";
        Json session_body = {{"version", 1}, {"type", "STATUS"}, {"installation_uuid", install_uuid},
            {"transaction_id", transaction_uuid}, {"session_id", session_id}, {"sequence", 1}};
        const std::string session_canonical = session_body.dump(-1, ' ', false, Json::error_handler_t::strict);
        std::array<unsigned char, crypto_auth_hmacsha256_BYTES> session_mac{};
        crypto_auth_hmacsha256(session_mac.data(), reinterpret_cast<const unsigned char*>(session_canonical.data()),
                               session_canonical.size(), token.data());
        static constexpr char session_hex[] = "0123456789abcdef";
        std::string session_mac_text;
        for (auto byte : session_mac) { session_mac_text.push_back(session_hex[byte >> 4]); session_mac_text.push_back(session_hex[byte & 15]); }
        Json session_message = session_body;
        session_message["authentication"] = session_mac_text;
        SessionValidator validator(token, install_uuid, transaction_uuid, session_id);
        std::string session_type;
        session_status_valid = validator.accept(session_message.dump(-1, ' ', false, Json::error_handler_t::strict), &session_type) && session_type == "STATUS";
        session_message["authentication"] = std::string(64, '0');
        SessionValidator bad_validator(token, install_uuid, transaction_uuid, session_id);
        session_bad_hmac_rejected = !bad_validator.accept(session_message.dump(-1, ' ', false, Json::error_handler_t::strict));

        std::array<unsigned char, crypto_auth_hmacsha256_KEYBYTES> kdf_secret{};
        for (size_t i = 0; i < kdf_secret.size(); ++i) kdf_secret[i] = static_cast<unsigned char>(i);
        AuthenticatedRequestContext kdf_context{2, "ad8ef0a8-8372-4409-9fb5-abbfecdb2407",
            "a48ef0a8-8372-4409-9fb5-abbfecdb2407", "0123456789abcdef0123456789abcdef",
            "mitra-aitutor-0123456789abcdef0123456789abcdef"};
        std::array<unsigned char, 32> kdf_output{};
        kdf_vector = derive_session_key(kdf_secret, kdf_context, &kdf_output);
        static constexpr char expected_kdf_hex[] = "34d143fe476eb1a99c01d13aecd8229c033f4b30a2617d58c8a5ab187791111b";
        static constexpr char hex_digits[] = "0123456789abcdef";
        std::string actual_kdf_hex;
        for (auto byte : kdf_output) { actual_kdf_hex.push_back(hex_digits[byte >> 4]); actual_kdf_hex.push_back(hex_digits[byte & 15]); }
        kdf_vector = kdf_vector && actual_kdf_hex == expected_kdf_hex;
        auto differs = [&](AuthenticatedRequestContext changed, std::array<unsigned char, crypto_auth_hmacsha256_KEYBYTES> changed_secret) {
            std::array<unsigned char, 32> candidate{};
            return derive_session_key(changed_secret, changed, &candidate) && sodium_memcmp(candidate.data(), kdf_output.data(), candidate.size()) != 0;
        };
        auto changed_context = kdf_context; changed_context.session_id = "fedcba9876543210fedcba9876543210";
        kdf_session_bound = differs(changed_context, kdf_secret);
        changed_context = kdf_context; changed_context.transaction_id = "b48ef0a8-8372-4409-9fb5-abbfecdb2407";
        kdf_transaction_bound = differs(changed_context, kdf_secret);
        changed_context = kdf_context; changed_context.installation_uuid = "bd8ef0a8-8372-4409-9fb5-abbfecdb2407";
        kdf_install_bound = differs(changed_context, kdf_secret);
        auto changed_secret = kdf_secret; changed_secret[0] ^= 0xff;
        kdf_secret_bound = differs(kdf_context, changed_secret);
        changed_context = kdf_context; changed_context.protocol_version = 3;
        kdf_bad_context_rejected = !derive_session_key(kdf_secret, changed_context, &kdf_output);
        changed_context = kdf_context; changed_context.session_id = std::string(65536, 'a');
        kdf_bad_length_rejected = !derive_session_key(kdf_secret, changed_context, &kdf_output);

        std::ifstream fixture_input(fixture_dir / L"supervisor_session_v1.json", std::ios::binary);
        if (fixture_input.is_open()) {
            try {
                const Json fixtures = Json::parse(fixture_input);
                const std::string fixture_secret_hex = fixtures.at("secret_hex").get<std::string>();
                std::array<unsigned char, crypto_auth_hmacsha256_KEYBYTES> fixture_secret{};
                bool decoded = fixture_secret_hex.size() == fixture_secret.size() * 2;
                for (size_t i = 0; decoded && i < fixture_secret.size(); ++i) {
                    const std::string byte = fixture_secret_hex.substr(i * 2, 2);
                    char* endp = nullptr;
                    const auto value = std::strtoul(byte.c_str(), &endp, 16);
                    if (!endp || *endp || value > 255) decoded = false;
                    else fixture_secret[i] = static_cast<unsigned char>(value);
                }
                shared_session_fixtures = decoded;
                size_t checked = 0;
                for (const auto& test_case : fixtures.at("cases")) {
                    const std::vector<Json> messages = test_case.contains("messages")
                        ? test_case.at("messages").get<std::vector<Json>>()
                        : std::vector<Json>{test_case.at("message")};
                    const std::vector<std::string> canonical_values = test_case.contains("canonical_utf8") && test_case.at("canonical_utf8").is_array()
                        ? test_case.at("canonical_utf8").get<std::vector<std::string>>()
                        : std::vector<std::string>{test_case.at("canonical_utf8").get<std::string>()};
                    const Json expected_values = test_case.at("expected_valid");
                    SessionValidator fixture_validator(fixture_secret,
                        fixtures.at("installation_uuid").get<std::string>(),
                        fixtures.at("transaction_id").get<std::string>(),
                        fixtures.at("session_id").get<std::string>());
                    if (messages.size() != canonical_values.size()) { shared_session_fixtures = false; break; }
                    for (size_t i = 0; i < messages.size(); ++i) {
                        Json body = messages[i];
                        body.erase("authentication");
                        const std::string canonical = body.dump(-1, ' ', false, Json::error_handler_t::strict);
                        const bool expected_valid = expected_values.is_array()
                            ? expected_values.at(i).get<bool>() : expected_values.get<bool>();
                        std::string accepted_type;
                        const bool accepted = fixture_validator.accept(messages[i].dump(-1, ' ', false,
                            Json::error_handler_t::strict), &accepted_type);
                        if (canonical != canonical_values[i] || accepted != expected_valid) shared_session_fixtures = false;
                        if (accepted) {
                            std::array<unsigned char, crypto_auth_hmacsha256_BYTES> mac{};
                            crypto_auth_hmacsha256(mac.data(), reinterpret_cast<const unsigned char*>(canonical.data()),
                                                   canonical.size(), fixture_secret.data());
                            static constexpr char hex[] = "0123456789abcdef";
                            std::string calculated;
                            for (auto byte : mac) { calculated.push_back(hex[byte >> 4]); calculated.push_back(hex[byte & 15]); }
                            if (calculated != messages[i].at("authentication").get<std::string>()) shared_session_fixtures = false;
                        }
                        ++checked;
                    }
                }
                shared_session_fixtures = shared_session_fixtures && checked == 11;
            } catch (...) { shared_session_fixtures = false; }
        }
    }
    ok &= expect(handoff_auth, L"one-use HMAC authenticates installation-bound handoff");
    ok &= expect(handoff_replay, L"replayed authenticated handoff is rejected");
    ok &= expect(handoff_modified, L"modified installation identity is rejected");
    ok &= expect(context_exact, L"authenticated V2 context preserves identifiers");
    ok &= expect(transaction_rejected, L"modified transaction ID rejected without context");
    ok &= expect(session_rejected, L"modified session ID rejected without context");
    ok &= expect(invalid_mac_no_context, L"invalid HMAC produces no authenticated context");
    ok &= expect(invalid_version_no_context, L"invalid protocol version produces no context");
    ok &= expect(session_status_valid, L"V1 session validator accepts authenticated STATUS");
    ok &= expect(session_bad_hmac_rejected, L"V1 session validator rejects invalid HMAC");
    ok &= expect(shared_session_fixtures, L"shared V1 session fixtures validate canonical bytes and outcomes");
    ok &= expect(kdf_vector, L"session KDF matches Python deterministic vector");
    ok &= expect(kdf_session_bound && kdf_transaction_bound && kdf_install_bound && kdf_secret_bound,
                 L"session KDF binds session, transaction, installation and secret");
    ok &= expect(kdf_bad_context_rejected, L"session KDF rejects invalid protocol context");
    ok &= expect(kdf_bad_length_rejected, L"session KDF rejects oversized context fields");

    const auto assigned = supervise_process(self, self_arguments(L"member"), 3000, true);
    ok &= expect(assigned.created && assigned.assigned && assigned.resumed &&
                 assigned.zero_active_confirmed && assigned.exit_code == 0,
                 L"suspended process assigned before execution");

    const auto descendants = supervise_process(self, self_arguments(L"spawn 1200"), 5000, true);
    ok &= expect(descendants.zero_active_confirmed && descendants.exit_code == 0,
                 L"descendants remain supervised after parent exit");
    ok &= expect(descendants.peak_active >= 2, L"job active-process accounting sees descendants");

    const auto breakaway = supervise_process(self, self_arguments(L"breakaway"), 3000, true);
    ok &= expect(breakaway.zero_active_confirmed && breakaway.exit_code == 0,
                 L"job rejects descendant breakaway");

    const auto timeout = supervise_process(self, self_arguments(L"spawn 10000"), 300, true);
    ok &= expect(timeout.timed_out && timeout.terminated && timeout.zero_active_confirmed,
                 L"timeout terminates job and confirms zero active processes");

    // Simulate launcher ordering: create broker first, then create/close the launcher job.
    std::wstring broker_command = quote_arg(self) + L" --test-child sleep 5000";
    STARTUPINFOW broker_start{}; broker_start.cb = sizeof(broker_start);
    PROCESS_INFORMATION broker{};
    const bool broker_created = CreateProcessW(self.c_str(), broker_command.data(), nullptr, nullptr,
        FALSE, CREATE_NO_WINDOW, nullptr, nullptr, &broker_start, &broker) != FALSE;
    if (!broker_created) {
        const DWORD error = GetLastError();
        log_win32_failure(L"broker_ordering_CreateProcessW", error);
    } else {
        std::wcerr << L"NATIVE_DIAGNOSTIC broker_ordering_child_pid=" << broker.dwProcessId << L"\n";
    }
    bool survives_launcher_job = false;
    if (broker_created) {
        UniqueHandle broker_process(broker.hProcess), broker_thread(broker.hThread);
        UniqueHandle launcher_job(CreateJobObjectW(nullptr, nullptr));
        if (!launcher_job) {
            const DWORD error = GetLastError();
            log_win32_failure(L"launcher_ordering_CreateJobObjectW", error);
        }
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION limits{};
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        bool job_ok = false;
        if (launcher_job) {
            job_ok = SetInformationJobObject(launcher_job.get(), JobObjectExtendedLimitInformation,
                &limits, sizeof(limits)) != FALSE;
            if (!job_ok) {
                const DWORD error = GetLastError();
                log_win32_failure(L"launcher_ordering_SetInformationJobObject", error);
            }
        }
        if (job_ok) std::wcerr << L"NATIVE_DIAGNOSTIC launcher_ordering_job_configuration=success\n";
        std::wstring launcher_command = quote_arg(self) + L" --test-child sleep 10000";
        PROCESS_INFORMATION launcher{};
        bool launcher_ok = false;
        if (job_ok) {
            launcher_ok = CreateProcessW(self.c_str(), launcher_command.data(), nullptr,
                nullptr, FALSE, CREATE_SUSPENDED | CREATE_NO_WINDOW, nullptr, nullptr,
                &broker_start, &launcher) != FALSE;
            if (!launcher_ok) {
                const DWORD error = GetLastError();
                log_win32_failure(L"launcher_ordering_CreateProcessW", error);
            } else {
                std::wcerr << L"NATIVE_DIAGNOSTIC launcher_ordering_child_pid=" << launcher.dwProcessId << L"\n";
            }
        }
        if (launcher_ok) {
            UniqueHandle launcher_process(launcher.hProcess), launcher_thread(launcher.hThread);
            launcher_ok = AssignProcessToJobObject(launcher_job.get(), launcher_process.get()) != FALSE;
            if (!launcher_ok) {
                const DWORD error = GetLastError();
                log_win32_failure(L"launcher_ordering_AssignProcessToJobObject", error);
            }
            if (launcher_ok) {
                launcher_ok = ResumeThread(launcher_thread.get()) != static_cast<DWORD>(-1);
                if (!launcher_ok) {
                    const DWORD error = GetLastError();
                    log_win32_failure(L"launcher_ordering_ResumeThread", error);
                }
            }
            launcher_job.reset();
            if (!launcher_ok) TerminateProcess(launcher_process.get(), ERROR_PROCESS_ABORTED);
            const DWORD launcher_wait = WaitForSingleObject(launcher_process.get(), 2000);
            survives_launcher_job = launcher_ok && launcher_wait == WAIT_OBJECT_0 &&
                WaitForSingleObject(broker_process.get(), 0) == WAIT_TIMEOUT;
            if (launcher_wait == WAIT_TIMEOUT) {
                TerminateProcess(launcher_process.get(), ERROR_TIMEOUT);
                WaitForSingleObject(launcher_process.get(), 2000);
            }
            if (WaitForSingleObject(broker_process.get(), 0) == WAIT_TIMEOUT) {
                TerminateProcess(broker_process.get(), ERROR_CANCELLED);
                WaitForSingleObject(broker_process.get(), 2000);
            }
        } else if (launcher.hProcess) {
            TerminateProcess(launcher.hProcess, ERROR_PROCESS_ABORTED);
            WaitForSingleObject(launcher.hProcess, 2000);
            CloseHandle(launcher.hThread);
            CloseHandle(launcher.hProcess);
        }
        if (WaitForSingleObject(broker_process.get(), 0) == WAIT_TIMEOUT) {
            TerminateProcess(broker_process.get(), ERROR_CANCELLED);
            WaitForSingleObject(broker_process.get(), 2000);
        }
    }
    ok &= expect(survives_launcher_job,
                 L"prestarted process survives launcher-owned kill-on-close job");

    // Restricted STARTUPINFOEX handle list: one pipe handle is inherited, an unrelated
    // inheritable event handle is explicitly excluded.
    HANDLE pipe_read = nullptr, pipe_write = nullptr;
    SECURITY_ATTRIBUTES inheritable{sizeof(inheritable), nullptr, TRUE};
    UniqueHandle unrelated(CreateEventW(&inheritable, TRUE, FALSE, nullptr));
    bool handle_isolation = false;
    const BOOL pipe_created = unrelated ? CreatePipe(&pipe_read, &pipe_write, &inheritable, 0) : FALSE;
    if (unrelated && !pipe_created) {
        const DWORD error = GetLastError();
        log_win32_failure(L"restricted_handle_CreatePipe", error);
    }
    if (unrelated && pipe_created) {
        UniqueHandle read_handle(pipe_read), write_handle(pipe_write);
        if (!SetHandleInformation(write_handle.get(), HANDLE_FLAG_INHERIT, 0)) {
            const DWORD error = GetLastError();
            log_win32_failure(L"restricted_handle_SetHandleInformation", error);
        } else {
            std::wcerr << L"NATIVE_DIAGNOSTIC restricted_handle_parent_write_noninheritable=success\n";
        }
        SIZE_T attribute_size = 0;
        InitializeProcThreadAttributeList(nullptr, 1, 0, &attribute_size);
        std::vector<unsigned char> attribute_storage(attribute_size);
        auto* attributes = reinterpret_cast<LPPROC_THREAD_ATTRIBUTE_LIST>(attribute_storage.data());
        if (InitializeProcThreadAttributeList(attributes, 1, 0, &attribute_size)) {
            HANDLE allowed[] = {read_handle.get()};
            const bool attribute_ok = UpdateProcThreadAttribute(attributes, 0,
                PROC_THREAD_ATTRIBUTE_HANDLE_LIST, allowed, sizeof(allowed), nullptr, nullptr) != FALSE;
            if (!attribute_ok) {
                const DWORD error = GetLastError();
                log_win32_failure(L"UpdateProcThreadAttribute_handle_list", error);
            } else {
                std::wcerr << L"NATIVE_DIAGNOSTIC restricted_handle_allowlist_count=1\n";
            }
            STARTUPINFOEXW startup_ex{}; startup_ex.StartupInfo.cb = sizeof(startup_ex);
            startup_ex.lpAttributeList = attributes;
            PROCESS_INFORMATION child{};
            std::wstring handles_command = quote_arg(self) + L" --test-child handles " +
                std::to_wstring(reinterpret_cast<ULONG_PTR>(read_handle.get())) + L" " +
                std::to_wstring(reinterpret_cast<ULONG_PTR>(unrelated.get()));
            if (attribute_ok && CreateProcessW(self.c_str(), handles_command.data(), nullptr, nullptr,
                TRUE, EXTENDED_STARTUPINFO_PRESENT | CREATE_NO_WINDOW, nullptr, nullptr,
                &startup_ex.StartupInfo, &child)) {
                std::wcerr << L"NATIVE_DIAGNOSTIC restricted_handle_child_pid=" << child.dwProcessId << L"\n";
                UniqueHandle child_process(child.hProcess), child_thread(child.hThread);
                handle_isolation = WaitForSingleObject(child_process.get(), 3000) == WAIT_OBJECT_0;
                DWORD code = STILL_ACTIVE;
                handle_isolation = handle_isolation && GetExitCodeProcess(child_process.get(), &code) && code == 0;
            } else if (attribute_ok) {
                const DWORD error = GetLastError();
                log_win32_failure(L"restricted_handle_CreateProcessW", error);
            }
            DeleteProcThreadAttributeList(attributes);
        }
    }
    ok &= expect(handle_isolation, L"explicit handle list excludes unrelated inheritable handles");

    // An ancestor job still contains a process created before a child launcher job. The
    // child-side membership probe must detect that unsafe containment.
    UniqueHandle ancestor(CreateJobObjectW(nullptr, nullptr));
    bool ancestor_detected = false;
    std::wstring outside_command = quote_arg(self) + L" --test-child outside";
    PROCESS_INFORMATION ancestor_child{};
    if (ancestor && CreateProcessW(self.c_str(), outside_command.data(), nullptr, nullptr, FALSE,
        CREATE_SUSPENDED | CREATE_NO_WINDOW, nullptr, nullptr, &broker_start, &ancestor_child)) {
        UniqueHandle process(ancestor_child.hProcess), thread(ancestor_child.hThread);
        if (AssignProcessToJobObject(ancestor.get(), process.get())) {
            ResumeThread(thread.get());
            ancestor_detected = WaitForSingleObject(process.get(), 3000) == WAIT_OBJECT_0;
            DWORD code = STILL_ACTIVE;
            ancestor_detected = ancestor_detected && GetExitCodeProcess(process.get(), &code) && code == 96;
        }
    }
    ok &= expect(ancestor_detected, L"ancestor job containment is detected and refused");

    const auto package_path = fixture_dir / L"native-release-package.bin";
    const auto envelope_path = fixture_dir / L"native-release-envelope-windows-x86_64-v2.json";
    auto document = read_bytes(envelope_path);
    char release_id[160]{};
    char reason[160]{};
    const int authorized = aitutor_authorize_release_v2(
        document.data(), document.size(), package_path.string().c_str(), "windows", "x86_64", "online",
        "all",
        release_id, sizeof(release_id), reason, sizeof(reason));
    ok &= expect(authorized == AITUTOR_AUTHORIZED && release_id[0] != L'\0',
                 L"native Ed25519 envelope and package verification");

    auto bad_signature_json = Json::parse(std::string(document.begin(), document.end()));
    std::string bad_signature = bad_signature_json.at("signature").get<std::string>();
    bad_signature[0] = bad_signature[0] == 'A' ? 'B' : 'A';
    bad_signature_json["signature"] = bad_signature;
    const std::string bad_signature_document = bad_signature_json.dump(-1, ' ', false,
        Json::error_handler_t::strict);
    ok &= expect(aitutor_authorize_release_v2(
        reinterpret_cast<const unsigned char*>(bad_signature_document.data()), bad_signature_document.size(),
        package_path.string().c_str(), "windows", "x86_64", "online", "all", release_id,
        sizeof(release_id), reason, sizeof(reason)) == AITUTOR_INVALID_SIGNATURE,
        L"modified detached signature is refused");

    auto modified = document;
    const std::string old_version = "1.2.3";
    const std::string new_version = "1.2.4";
    auto version_at = std::search(modified.begin(), modified.end(), old_version.begin(), old_version.end());
    if (version_at != modified.end()) std::copy(new_version.begin(), new_version.end(), version_at);
    const int modified_envelope_status = aitutor_authorize_release_v2(
        modified.data(), modified.size(), package_path.string().c_str(), "windows", "x86_64", "online", "all",
        release_id, sizeof(release_id), reason, sizeof(reason));
    ok &= expect(modified_envelope_status == AITUTOR_INVALID_SIGNATURE &&
                 std::string(reason) == "invalid_signature", L"modified signed envelope is refused");

    ok &= expect(aitutor_authorize_release_v2(document.data(), document.size(), package_path.string().c_str(),
                 "windows", "arm64", "online", "all", release_id, sizeof(release_id), reason, sizeof(reason))
                 == AITUTOR_TARGET_MISMATCH, L"wrong architecture is refused");

    const auto revoked_doc = read_bytes(fixture_dir / L"native-release-envelope-revoked-v2.json");
    ok &= expect(aitutor_authorize_release_v2(revoked_doc.data(), revoked_doc.size(), package_path.string().c_str(),
                 "windows", "x86_64", "online", "all", release_id, sizeof(release_id), reason, sizeof(reason))
                 == AITUTOR_REVOKED_KEY, L"revoked native key is refused");

    const auto unknown_doc = read_bytes(fixture_dir / L"native-release-envelope-unknown-v2.json");
    ok &= expect(aitutor_authorize_release_v2(unknown_doc.data(), unknown_doc.size(), package_path.string().c_str(),
                 "windows", "x86_64", "online", "all", release_id, sizeof(release_id), reason, sizeof(reason))
                 == AITUTOR_UNKNOWN_KEY, L"unknown native key is refused");

    auto modified_package = fixture_dir / L"native-release-modified.tmp";
    {
        std::ofstream output(modified_package, std::ios::binary | std::ios::trunc);
        output << "changed package";
    }
    ok &= expect(aitutor_authorize_release_v2(document.data(), document.size(), modified_package.string().c_str(),
                 "windows", "x86_64", "online", "all", release_id, sizeof(release_id), reason, sizeof(reason))
                 == AITUTOR_PACKAGE_MISMATCH, L"modified package is refused");
    DeleteFileW(modified_package.c_str());

    const auto lifecycle_root = std::filesystem::temp_directory_path() /
        (L"mitra-native-pending-" + std::to_wstring(GetCurrentProcessId()));
    std::error_code cleanup_error;
    std::filesystem::remove_all(lifecycle_root, cleanup_error);
    const auto test_install = lifecycle_root / L"install";
    const auto test_data = lifecycle_root / L"data";
    const auto test_cache = test_data / L"cache" / L"updates";
    const std::string test_install_id = "ad8ef0a8-8372-4409-9fb5-abbfecdb2407";
    bool sidecar_authorized = false;
    bool sidecar_bad_signature = false;
    bool sidecar_invalid_version = false;
    bool sidecar_invalid_release_id = false;
    bool sidecar_unknown_key = false;
    bool sidecar_revoked_key = false;
    bool sidecar_wrong_target = false;
    bool sidecar_wrong_platform = false;
    bool sidecar_wrong_architecture = false;
    bool sidecar_wrong_variant = false;
    bool sidecar_wrong_channel = false;
    bool sidecar_tampered_package = false;
    bool sidecar_hard_link_package = false;
    bool sidecar_symlink_package = false;
    bool sidecar_symlink = false;
    bool package_symlink_available = false;
    bool sidecar_symlink_available = false;
    bool sidecar_traversal = false;
    bool sidecar_hard_link = false;
    try {
        std::filesystem::create_directories(test_install / L"config");
        std::filesystem::create_directories(test_data / L"config");
        std::filesystem::create_directories(test_cache);
        {
            std::ofstream identity(test_data / L"config" / L"update-installation-id", std::ios::binary);
            identity << test_install_id << "\n";
            std::ofstream build(test_install / L"config" / L"build.json", std::ios::binary);
            build << R"({"app_version":"1.0.0","update_channel":"all","install_variant":"online","platform":"windows","architecture":"x86_64"})";
        }
        const auto base_signed = Json::parse(std::string(document.begin(), document.end()));
        const auto write_pending = [&](const Json& signed_doc) {
            // The updater contract authorizes a single pending sidecar in this cache.
            // Keep each case isolated so an earlier refusal cannot make a later case
            // pass merely because the cache is ambiguous.
            for (const auto& existing : std::filesystem::directory_iterator(test_cache)) {
                const auto name = existing.path().filename().native();
                constexpr wchar_t suffix[] = L".release.json";
                if (name.size() >= std::size(suffix) - 1 &&
                    name.compare(name.size() - (std::size(suffix) - 1),
                                 std::size(suffix) - 1, suffix) == 0) {
                    std::filesystem::remove(existing.path());
                }
            }
            const Json& signed_envelope = signed_doc.at("envelope");
            const auto filename = immutable_package_name(signed_envelope,
                signed_doc.at("signature").get<std::string>());
            const auto package = test_cache / utf8_to_wide(filename);
            std::filesystem::copy_file(package_path, package,
                std::filesystem::copy_options::overwrite_existing);
            const auto sidecar = test_cache / (utf8_to_wide(filename + ".release.json"));
            const Json pending = {{"installation_id", test_install_id}, {"package_file", filename},
                                  {"schema_version", 1}, {"signed_release", signed_doc}};
            std::ofstream output(sidecar, std::ios::binary | std::ios::trunc);
            output << pending.dump(-1, ' ', false, Json::error_handler_t::strict);
            output.close();
            return std::pair<std::filesystem::path, std::filesystem::path>{sidecar, package};
        };
        const auto authorize_pending = [&](const std::filesystem::path& sidecar) {
            const auto bytes = read_bytes(sidecar);
            return authorize_pending_sidecar(sidecar, test_install, test_data, test_install_id,
                sha256_text(std::string(bytes.begin(), bytes.end())));
        };
        auto [valid_sidecar, valid_package] = write_pending(base_signed);
        auto authorization = authorize_pending(valid_sidecar);
        sidecar_authorized = authorization.status == AITUTOR_AUTHORIZED &&
                             authorization.release_id == "native-test-release-windows-x86_64-2026";

        auto bad_signature_doc = base_signed;
        auto bad_signature = bad_signature_doc["signature"].get<std::string>();
        bad_signature[0] = bad_signature[0] == 'A' ? 'B' : 'A';
        bad_signature_doc["signature"] = bad_signature;
        auto [bad_signature_sidecar, unused_bad_signature_package] = write_pending(bad_signature_doc);
        (void)unused_bad_signature_package;
        sidecar_bad_signature = authorize_pending(bad_signature_sidecar).status == AITUTOR_INVALID_SIGNATURE;

        auto invalid_version_doc = base_signed;
        invalid_version_doc["envelope"]["version"] = "not-semver";
        auto [invalid_version_sidecar, unused_invalid_version_package] = write_pending(invalid_version_doc);
        (void)unused_invalid_version_package;
        sidecar_invalid_version = authorize_pending(invalid_version_sidecar).status == AITUTOR_INVALID_DOCUMENT;
        auto invalid_release_id_doc = base_signed;
        invalid_release_id_doc["envelope"]["release_id"] = "../unsafe";
        auto [invalid_release_id_sidecar, unused_invalid_release_package] = write_pending(invalid_release_id_doc);
        (void)unused_invalid_release_package;
        sidecar_invalid_release_id = authorize_pending(invalid_release_id_sidecar).status == AITUTOR_INVALID_DOCUMENT;

        for (const auto& [filename, expected_status] :
             std::array<std::pair<const wchar_t*, int>, 2>{
                 std::pair{L"native-release-envelope-unknown-v2.json", AITUTOR_UNKNOWN_KEY},
                 std::pair{L"native-release-envelope-revoked-v2.json", AITUTOR_REVOKED_KEY}}) {
            const auto alternate_bytes = read_bytes(fixture_dir / filename);
            const auto alternate = Json::parse(std::string(alternate_bytes.begin(), alternate_bytes.end()));
            auto [alternate_sidecar, unused_package] = write_pending(alternate);
            (void)unused_package;
            const int status = authorize_pending(alternate_sidecar).status;
            if (expected_status == AITUTOR_UNKNOWN_KEY) sidecar_unknown_key = status == expected_status;
            else sidecar_revoked_key = status == expected_status;
        }

        // Start the identity-binding cases with their own sole, valid pending sidecar.
        const auto fresh_valid_pending = write_pending(base_signed);
        valid_sidecar = fresh_valid_pending.first;
        valid_package = fresh_valid_pending.second;

        {
            std::ofstream build(test_install / L"config" / L"build.json", std::ios::binary | std::ios::trunc);
            build << R"({"app_version":"1.0.0","update_channel":"all","install_variant":"online","platform":"windows","architecture":"arm64"})";
        }
        sidecar_wrong_target = authorize_pending(valid_sidecar).status == AITUTOR_TARGET_MISMATCH;
        {
            std::ofstream build(test_install / L"config" / L"build.json", std::ios::binary | std::ios::trunc);
            build << R"({"app_version":"1.0.0","update_channel":"all","install_variant":"online","platform":"windows","architecture":"x86_64"})";
        }

        const auto verify_build_identity = [&](const std::string& platform, const std::string& architecture,
                                               const std::string& variant, const std::string& channel) {
            std::ofstream build(test_install / L"config" / L"build.json", std::ios::binary | std::ios::trunc);
            build << Json({{"app_version", "1.0.0"}, {"update_channel", channel},
                           {"install_variant", variant}, {"platform", platform},
                           {"architecture", architecture}}).dump();
            build.close();
            return authorize_pending(valid_sidecar).status == AITUTOR_TARGET_MISMATCH;
        };
        sidecar_wrong_platform = verify_build_identity("macos", "x86_64", "standard", "all");
        sidecar_wrong_architecture = verify_build_identity("windows", "arm64", "online", "all");
        sidecar_wrong_variant = verify_build_identity("windows", "x86_64", "lite", "all");
        sidecar_wrong_channel = verify_build_identity("windows", "x86_64", "online", "pilot");
        verify_build_identity("windows", "x86_64", "online", "all");

        {
            std::ofstream tampered(valid_package, std::ios::binary | std::ios::trunc);
            tampered << "tampered native package";
        }
        sidecar_tampered_package = authorize_pending(valid_sidecar).status == AITUTOR_PACKAGE_MISMATCH;

        auto [linked_package_sidecar, linked_package] = write_pending(base_signed);
        const auto external_package_link = lifecycle_root / L"package-hardlink.bin";
        std::filesystem::create_hard_link(linked_package, external_package_link);
        sidecar_hard_link_package = authorize_pending(linked_package_sidecar).status == AITUTOR_PACKAGE_MISMATCH;

        auto [symlink_package_sidecar, symlink_package] = write_pending(base_signed);
        const auto external_package_target = lifecycle_root / L"package-symlink-target.bin";
        std::filesystem::rename(symlink_package, external_package_target);
        std::error_code symlink_error;
        std::filesystem::create_symlink(external_package_target, symlink_package, symlink_error);
        if (!symlink_error) {
            package_symlink_available = true;
            sidecar_symlink_package = authorize_pending(symlink_package_sidecar).status == AITUTOR_PACKAGE_MISMATCH;
            std::filesystem::remove(symlink_package);
            std::filesystem::rename(external_package_target, symlink_package);
        }

        auto [symlink_sidecar_source, unused_symlink_sidecar_package] = write_pending(base_signed);
        (void)unused_symlink_sidecar_package;
        const auto external_sidecar_target = lifecycle_root / L"sidecar-symlink-target.json";
        std::filesystem::rename(symlink_sidecar_source, external_sidecar_target);
        const auto sidecar_link = test_cache / L"pending-link.release.json";
        std::filesystem::create_symlink(external_sidecar_target, sidecar_link, symlink_error);
        if (!symlink_error) {
            sidecar_symlink_available = true;
            sidecar_symlink = authorize_pending(sidecar_link).status != AITUTOR_AUTHORIZED;
            std::filesystem::remove(sidecar_link);
            std::filesystem::rename(external_sidecar_target, symlink_sidecar_source);
        }

        auto traversal = Json::parse(std::string(document.begin(), document.end()));
        for (const auto& existing : std::filesystem::directory_iterator(test_cache)) {
            const auto name = existing.path().filename().native();
            constexpr wchar_t suffix[] = L".release.json";
            if (name.size() >= std::size(suffix) - 1 &&
                name.compare(name.size() - (std::size(suffix) - 1),
                             std::size(suffix) - 1, suffix) == 0) {
                std::filesystem::remove(existing.path());
            }
        }
        const auto traversal_file = immutable_package_name(traversal.at("envelope"),
            traversal.at("signature").get<std::string>());
        const auto traversal_sidecar = test_cache / (utf8_to_wide(traversal_file + ".release.json"));
        Json traversal_pending = {{"installation_id", test_install_id},
                                  {"package_file", "../" + traversal_file},
                                  {"schema_version", 1}, {"signed_release", traversal}};
        std::ofstream traversal_out(traversal_sidecar, std::ios::binary | std::ios::trunc);
        traversal_out << traversal_pending.dump(-1, ' ', false, Json::error_handler_t::strict);
        traversal_out.close();
        sidecar_traversal = authorize_pending(traversal_sidecar).reason ==
            "pending_package_name_mismatch";

        auto [hardlink_sidecar, unused_hardlink_package] = write_pending(base_signed);
        (void)unused_hardlink_package;
        const auto hardlink = lifecycle_root / L"sidecar-hardlink";
        std::filesystem::create_hard_link(hardlink_sidecar, hardlink);
        sidecar_hard_link = authorize_pending(hardlink_sidecar).reason == "unsafe_pending_sidecar";
    } catch (...) {
        sidecar_authorized = sidecar_bad_signature = sidecar_unknown_key = sidecar_revoked_key = false;
    }
    ok &= expect(sidecar_authorized, L"native pending sidecar and test-signed release are authorized");
    ok &= expect(sidecar_bad_signature, L"pending sidecar with invalid signature is refused");
    ok &= expect(sidecar_invalid_version && sidecar_invalid_release_id,
                 L"pending release version and release ID are strictly validated");
    ok &= expect(sidecar_unknown_key, L"pending sidecar with unknown signing key is refused");
    ok &= expect(sidecar_revoked_key, L"pending sidecar with revoked signing key is refused");
    ok &= expect(sidecar_wrong_target && sidecar_wrong_platform && sidecar_wrong_architecture &&
                 sidecar_wrong_variant && sidecar_wrong_channel,
                 L"pending release platform, architecture, variant and channel are independently bound");
    ok &= expect(sidecar_tampered_package, L"pending package tampering is refused by native authorization");
    ok &= expect(sidecar_hard_link_package, L"hard-linked pending package is refused");
    if (package_symlink_available) {
        ok &= expect(sidecar_symlink_package, L"symlinked pending package is refused");
    } else {
        std::wcout << L"SKIP symlinked pending package (Windows symlink capability unavailable)\n";
    }
    if (sidecar_symlink_available) {
        ok &= expect(sidecar_symlink, L"symlinked pending sidecar is refused");
    } else {
        std::wcout << L"SKIP symlinked pending sidecar (Windows symlink capability unavailable)\n";
    }
    ok &= expect(sidecar_traversal, L"pending package path traversal is refused");
    ok &= expect(sidecar_hard_link, L"hard-linked pending sidecar is refused");
    std::filesystem::remove_all(lifecycle_root, cleanup_error);

    const auto refused = supervise_process(
        self, L"--supervise-install --envelope invalid --signature invalid --package missing.exe",
        2000, true);
    ok &= expect(refused.zero_active_confirmed && refused.exit_code == 20,
                 L"missing production trust rejects invalid authorization before installation");

    wchar_t temp_directory[MAX_PATH + 1]{};
    wchar_t journal_path[MAX_PATH + 1]{};
    bool journal_preserved = false;
    if (GetTempPathW(MAX_PATH, temp_directory) != 0 &&
        GetTempFileNameW(temp_directory, L"atu", 0, journal_path) != 0) {
        const char journal_bytes[] = "unresolved-stage2a-record";
        UniqueHandle journal(CreateFileW(journal_path, GENERIC_WRITE, 0, nullptr,
                                         CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr));
        DWORD written = 0;
        constexpr DWORD journal_size = static_cast<DWORD>(sizeof(journal_bytes) - 1);
        if (journal && WriteFile(journal.get(), journal_bytes, journal_size,
                                 &written, nullptr) && written == journal_size) {
            journal.reset();
            const auto unresolved = supervise_process(
                self, L"--supervise-install --recovery-journal " + quote_arg(journal_path) +
                      L" --envelope invalid --signature invalid",
                2000, true);
            char reread[64]{};
            DWORD read = 0;
            UniqueHandle check(CreateFileW(journal_path, GENERIC_READ, FILE_SHARE_READ,
                                           nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr));
            journal_preserved = unresolved.exit_code == 20 && check &&
                ReadFile(check.get(), reread, static_cast<DWORD>(sizeof(reread)), &read, nullptr) &&
                read == journal_size &&
                std::string(reread, read) == journal_bytes;
            check.reset();
        }
        journal.reset();
        DeleteFileW(journal_path);
    }
    ok &= expect(journal_preserved, L"unresolved recovery journal remains untouched on refusal");

    const auto lifecycle_id = std::string("a48ef0a8-8372-4409-9fb5-abbfecdb2407");
    const auto lifecycle_base = std::filesystem::temp_directory_path() /
        (L"mitra-update-lifecycle-" + std::to_wstring(GetCurrentProcessId()));
    const auto lifecycle_test_root = lifecycle_base / L"app";
    const auto lifecycle_backup = lifecycle_base /
        (L".app.aitutor-update-backup-" + utf8_to_wide(lifecycle_id));
    const auto lifecycle_staged = lifecycle_base / (L".app.restore-" + utf8_to_wide(lifecycle_id));
    const auto lifecycle_displaced = lifecycle_base / (L".app.failed-" + utf8_to_wide(lifecycle_id));
    const auto lifecycle_data = lifecycle_base / L"student-data";
    std::error_code lifecycle_error;
    std::filesystem::remove_all(lifecycle_base, lifecycle_error);
    lifecycle_error.clear();
    std::filesystem::create_directories(lifecycle_test_root / L"launcher", lifecycle_error);
    std::filesystem::create_directories(lifecycle_test_root / L"config", lifecycle_error);
    std::filesystem::create_directories(lifecycle_data, lifecycle_error);
    bool lifecycle_backup_ok = !lifecycle_error;
    if (lifecycle_backup_ok) {
        std::ofstream(lifecycle_test_root / L"launcher" / L"aitutor_launcher.py", std::ios::binary) << "previous-launcher";
        std::ofstream(lifecycle_test_root / L"config" / L"build.json", std::ios::binary)
            << R"({"app_version":"1.0.0"})";
        std::ofstream(lifecycle_data / L"student-profile.json", std::ios::binary) << "keep-student-data";
        std::string original_digest;
        lifecycle_milestone(L"test_first_backup_copy_start");
        lifecycle_backup_ok = copy_application_tree(lifecycle_test_root, lifecycle_backup, &original_digest);
        lifecycle_milestone(L"test_first_backup_copy_returned");
        if (lifecycle_backup_ok) {
            std::ofstream(lifecycle_test_root / L"launcher" / L"aitutor_launcher.py", std::ios::binary | std::ios::trunc)
                << "partially-installed-launcher";
            lifecycle_backup_ok = MoveFileExW(lifecycle_test_root.c_str(), lifecycle_displaced.c_str(), MOVEFILE_WRITE_THROUGH) != 0 &&
                copy_application_tree(lifecycle_backup, lifecycle_staged, &original_digest) &&
                restore_application_tree(lifecycle_backup, lifecycle_test_root, original_digest, lifecycle_id);
            std::string restored_digest;
            lifecycle_backup_ok = lifecycle_backup_ok && tree_digest(lifecycle_test_root, &restored_digest) &&
                restored_digest == original_digest &&
                read_bytes(lifecycle_data / L"student-profile.json") ==
                    std::vector<unsigned char>({'k','e','e','p','-','s','t','u','d','e','n','t','-','d','a','t','a'});
        }
    }
    ok &= expect(lifecycle_backup_ok, L"interrupted install restores verified app backup and preserves student data");
    const auto lifecycle_install_id = std::string("bd8ef0a8-8372-4409-9fb5-abbfecdb2407");
    const auto success_transaction_id = std::string("cd8ef0a8-8372-4409-9fb5-abbfecdb2407");
    const auto tx_root = lifecycle_base / L"transaction-app";
    const auto tx_data = lifecycle_base / L"transaction-data";
    const auto tx_cache = tx_data / L"cache" / L"updates";
    std::filesystem::create_directories(tx_root / L"launcher", lifecycle_error);
    std::filesystem::create_directories(tx_root / L"config", lifecycle_error);
    std::filesystem::create_directories(tx_cache, lifecycle_error);
    std::filesystem::create_directories(tx_data / L"student", lifecycle_error);
    std::ofstream(tx_root / L"launcher" / L"app.txt", std::ios::binary) << "old-app";
    std::ofstream(tx_root / L"config" / L"build.json", std::ios::binary) << R"({"app_version":"1.0.0"})";
    std::ofstream(tx_data / L"student" / L"profile.json", std::ios::binary) << "student-profile-preserved";
    const auto tx_sidecar = tx_cache / L"release.release.json";
    const auto tx_package = tx_cache / L"release.exe";
    std::ofstream(tx_sidecar, std::ios::binary) << "sidecar";
    std::ofstream(tx_package, std::ios::binary) << "signed-package-placeholder";
    int successful_restarts = 0;
    UpdateTransactionHooks successful_hooks;
    successful_hooks.install = [&]() {
        std::ofstream(tx_root / L"launcher" / L"app.txt", std::ios::binary | std::ios::trunc) << "new-app";
        std::ofstream(tx_root / L"config" / L"build.json", std::ios::binary | std::ios::trunc)
            << R"({"app_version":"2.0.0"})";
        return true;
    };
    successful_hooks.verify = [&]() {
        std::vector<unsigned char> build;
        return read_regular_file(tx_root / L"config" / L"build.json", 1024, &build) &&
            std::string(build.begin(), build.end()) == R"({"app_version":"2.0.0"})";
    };
    successful_hooks.launch_and_check_health = [&]() { ++successful_restarts; return true; };
    const bool install_success = execute_update_transaction(tx_root, tx_data, lifecycle_install_id,
        success_transaction_id, tx_sidecar, tx_package, std::string(64, 'a'), "1.0.0", "2.0.0",
        successful_hooks) && successful_restarts == 1 && !std::filesystem::exists(tx_cache / L"transaction.json") &&
        !std::filesystem::exists(tx_sidecar) && !std::filesystem::exists(tx_package);
    ok &= expect(install_success, L"authorized transaction installs, verifies, restarts, and finalizes");
    std::vector<unsigned char> student_profile;
    const bool student_data_preserved = read_regular_file(
        tx_data / L"student" / L"profile.json", 1024, &student_profile) &&
        std::string(student_profile.begin(), student_profile.end()) == "student-profile-preserved";
    ok &= expect(student_data_preserved, L"transaction leaves per-user student data outside the app tree");

    const auto rollback_root = lifecycle_base / L"rollback-app";
    const auto rollback_data = lifecycle_base / L"rollback-data";
    const auto rollback_cache = rollback_data / L"cache" / L"updates";
    const auto rollback_txid = std::string("dd8ef0a8-8372-4409-9fb5-abbfecdb2407");
    std::filesystem::create_directories(rollback_root / L"launcher", lifecycle_error);
    std::filesystem::create_directories(rollback_root / L"config", lifecycle_error);
    std::filesystem::create_directories(rollback_cache, lifecycle_error);
    std::ofstream(rollback_root / L"launcher" / L"app.txt", std::ios::binary) << "old-app";
    std::ofstream(rollback_root / L"config" / L"build.json", std::ios::binary) << R"({"app_version":"1.0.0"})";
    const auto rollback_sidecar = rollback_cache / L"release.release.json";
    const auto rollback_package = rollback_cache / L"release.exe";
    std::ofstream(rollback_sidecar, std::ios::binary) << "sidecar";
    std::ofstream(rollback_package, std::ios::binary) << "signed-package-placeholder";
    int rollback_launches = 0;
    UpdateTransactionHooks rollback_hooks;
    rollback_hooks.install = [&]() {
        std::ofstream(rollback_root / L"launcher" / L"app.txt", std::ios::binary | std::ios::trunc) << "partial-install";
        return false;
    };
    rollback_hooks.verify = []() { return false; };
    rollback_hooks.launch_and_check_health = [&]() {
        ++rollback_launches;
        std::vector<unsigned char> old_file;
        return read_regular_file(rollback_root / L"launcher" / L"app.txt", 1024, &old_file) &&
            std::string(old_file.begin(), old_file.end()) == "old-app";
    };
    std::vector<unsigned char> rolled_back_file;
    const bool install_rollback = execute_update_transaction(rollback_root, rollback_data, lifecycle_install_id,
        rollback_txid, rollback_sidecar, rollback_package, std::string(64, 'b'), "1.0.0", "2.0.0",
        rollback_hooks) && rollback_launches == 1 &&
        read_regular_file(rollback_root / L"launcher" / L"app.txt", 1024, &rolled_back_file) &&
        std::string(rolled_back_file.begin(), rolled_back_file.end()) == "old-app";
    ok &= expect(install_rollback, L"failed installation restores the prior version and restarts it");

    const auto health_root = lifecycle_base / L"health-rollback-app";
    const auto health_data = lifecycle_base / L"health-rollback-data";
    const auto health_cache = health_data / L"cache" / L"updates";
    std::filesystem::create_directories(health_root / L"launcher", lifecycle_error);
    std::filesystem::create_directories(health_root / L"config", lifecycle_error);
    std::filesystem::create_directories(health_cache, lifecycle_error);
    std::ofstream(health_root / L"launcher" / L"app.txt", std::ios::binary) << "old-app";
    std::ofstream(health_root / L"config" / L"build.json", std::ios::binary) << R"({"app_version":"1.0.0"})";
    const auto health_sidecar = health_cache / L"release.release.json";
    const auto health_package = health_cache / L"release.exe";
    std::ofstream(health_sidecar, std::ios::binary) << "sidecar";
    std::ofstream(health_package, std::ios::binary) << "signed-package-placeholder";
    int health_launches = 0;
    UpdateTransactionHooks health_hooks;
    health_hooks.install = [&]() {
        std::ofstream(health_root / L"launcher" / L"app.txt", std::ios::binary | std::ios::trunc) << "new-app";
        return true;
    };
    health_hooks.verify = []() { return true; };
    health_hooks.launch_and_check_health = [&]() {
        ++health_launches;
        if (health_launches == 1) return false;
        std::vector<unsigned char> old_file;
        return read_regular_file(health_root / L"launcher" / L"app.txt", 1024, &old_file) &&
            std::string(old_file.begin(), old_file.end()) == "old-app";
    };
    const bool health_rollback = execute_update_transaction(health_root, health_data, lifecycle_install_id,
        "ed8ef0a8-8372-4409-9fb5-abbfecdb2407", health_sidecar, health_package,
        std::string(64, 'c'), "1.0.0", "2.0.0", health_hooks) && health_launches == 2;
    ok &= expect(health_rollback, L"failed restart health check rolls back and retries prior version");
    const bool health_valid = valid_application_health(200, R"({"status":"ok","version":"1.0.0+build"})") &&
        !valid_application_health(503, R"({"status":"ok","version":"1.0.0"})") &&
        !valid_application_health(200, R"({"status":"starting"})") &&
        !valid_application_health(200, "not-json");
    ok &= expect(health_valid, L"restart health requires a successful versioned application response");
    DWORD child_exit = ERROR_GEN_FAILURE;
    const bool restart_process = run_and_wait(self, L"--test-child sleep 10", 5000, &child_exit) && child_exit == 0;
    ok &= expect(restart_process, L"supervisor can launch and wait for the restarted application process");
    std::filesystem::remove_all(lifecycle_base, lifecycle_error);

    std::wcout << (ok ? L"NATIVE_TESTS_PASSED\n" : L"NATIVE_TESTS_FAILED\n");
    return ok ? 0 : 1;
}
#endif

void print_unavailable() {
    std::wcout << L"{\"status\":\"recovery_unavailable\","
                  L"\"reason\":\"production_release_trust_not_configured\","
                  L"\"application_modified\":false}\n";
}

}  // namespace

int wmain(int argc, wchar_t** argv) {
    if (argc >= 2 && std::wstring(argv[1]) == L"--broker") return broker_mode(argc, argv);
    if (argc == 8 && std::wstring(argv[1]) == L"--verify-release") {
        std::ifstream input(std::filesystem::path(argv[2]), std::ios::binary);
        auto document = std::vector<unsigned char>(std::istreambuf_iterator<char>(input),
                                                   std::istreambuf_iterator<char>());
        if (!input.is_open() || document.empty()) return AITUTOR_INVALID_DOCUMENT;
        const auto package_path = wide_to_utf8(argv[3]);
        const auto platform = wide_to_utf8(argv[4]);
        const auto architecture = wide_to_utf8(argv[5]);
        const auto variant = wide_to_utf8(argv[6]);
        const auto channel = wide_to_utf8(argv[7]);
        char release_id[160]{}, reason[160]{};
        const int status = aitutor_authorize_release_v2(document.data(), document.size(), package_path.c_str(),
            platform.c_str(), architecture.c_str(), variant.c_str(), channel.c_str(), release_id,
            sizeof(release_id), reason, sizeof(reason));
        std::cout << "{\"status\":" << status << ",\"reason\":\"" << reason << "\"}\n";
        return status;
    }
#if defined(AITUTOR_SUPERVISOR_TEST_BUILD)
    if (argc >= 2 && std::wstring(argv[1]) == L"--test-child") return child_mode(argc, argv);
    if (argc >= 2 && std::wstring(argv[1]) == L"--run-native-tests") {
        const auto fixture_dir = argc >= 3 ? std::filesystem::path(argv[2]) :
            std::filesystem::path(L"packaging/installer/tests/fixtures");
        return run_native_tests(fixture_dir);
    }
#endif
    if (argc >= 2 && std::wstring(argv[1]) == L"--supervise-install") {
        // Ownership is checked before any transaction or authorization access. Production
        // trust remains unconfigured, so this path still refuses installation.
        if (argc != 8) return 20;
        std::string installation_id = wide_to_utf8(argv[3]);
        InstallationLock installation_lock;
        if (!installation_lock.acquire(argv[2], argv[4], installation_id)) return 20;
        print_unavailable();
        return 20;
    }
    print_unavailable();
    return 20;
}
