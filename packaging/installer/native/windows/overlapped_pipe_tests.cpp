#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <algorithm>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <functional>
#include <iostream>
#include <memory>
#include <mutex>
#include <new>
#include <process.h>
#include <string>
#include <utility>
#include <vector>

namespace {

class OwnedOperation : public std::enable_shared_from_this<OwnedOperation> {
public:
    enum class StartResult { immediate, pending, failed };
    OwnedOperation(HANDLE pipe, DWORD bytes) : buffer_(bytes) {
        if (!DuplicateHandle(GetCurrentProcess(), pipe, GetCurrentProcess(), &pipe_, 0, FALSE,
                             DUPLICATE_SAME_ACCESS)) return;
        event_ = CreateEventW(nullptr, TRUE, FALSE, nullptr);
        if (!event_) return;
        ov_.hEvent = event_;
        valid_ = true;
    }
    ~OwnedOperation() {
        if (event_) CloseHandle(event_);
        if (pipe_) CloseHandle(pipe_);
    }
    OwnedOperation(const OwnedOperation&) = delete;
    OwnedOperation& operator=(const OwnedOperation&) = delete;

    StartResult start_read() {
        if (!valid_) return start_result_ = StartResult::failed;
        if (!retain()) return start_result_ = StartResult::failed;
        DWORD transferred = 0;
        if (ReadFile(pipe_, buffer_.data(), static_cast<DWORD>(buffer_.size()), &transferred, &ov_)) {
            state_ = State::complete; transferred_ = transferred; last_error_ = ERROR_SUCCESS;
            release_retention_after_completion();
            return start_result_ = StartResult::immediate;
        }
        last_error_ = GetLastError();
        if (last_error_ == ERROR_IO_PENDING) { state_ = State::pending; return start_result_ = StartResult::pending; }
        if (last_error_ == ERROR_BROKEN_PIPE) state_ = State::disconnected;
        else state_ = State::failed;
        release_retention_after_completion();
        return start_result_ = StartResult::failed;
    }
    StartResult start_write(const unsigned char* data, DWORD count) {
        if (!valid_ || count > buffer_.size()) return start_result_ = StartResult::failed;
        if (!retain()) return start_result_ = StartResult::failed;
        std::copy(data, data + count, buffer_.begin());
        DWORD transferred = 0;
        if (WriteFile(pipe_, buffer_.data(), count, &transferred, &ov_)) {
            state_ = State::complete; transferred_ = transferred; last_error_ = ERROR_SUCCESS;
            release_retention_after_completion();
            return start_result_ = StartResult::immediate;
        }
        last_error_ = GetLastError();
        if (last_error_ == ERROR_IO_PENDING) { state_ = State::pending; return start_result_ = StartResult::pending; }
        if (last_error_ == ERROR_BROKEN_PIPE || last_error_ == ERROR_NO_DATA) state_ = State::disconnected;
        else state_ = State::failed;
        release_retention_after_completion();
        return start_result_ = StartResult::failed;
    }
    bool wait(DWORD timeout_ms) {
        if (state_ == State::complete) return true;
        if (state_ != State::pending) return false;
        const DWORD result = WaitForSingleObject(event_, timeout_ms);
        if (result == WAIT_OBJECT_0) {
            DWORD transferred = 0;
            if (GetOverlappedResult(pipe_, &ov_, &transferred, FALSE)) {
                transferred_ = transferred;
                last_error_ = ERROR_SUCCESS;
                state_ = State::complete;
                release_retention_after_completion();
                return true;
            }
            last_error_ = GetLastError();
            if (last_error_ == ERROR_IO_INCOMPLETE) { retain(); return false; }
            if (last_error_ == ERROR_OPERATION_ABORTED) state_ = State::cancelled;
            else if (is_disconnect_error(last_error_)) state_ = State::disconnected;
            else state_ = State::failed;
            release_retention_after_completion();
            return false;
        }
        if (result != WAIT_TIMEOUT) { retain(); return false; }
        return cancel_and_drain();
    }
    bool cancel_and_drain() {
        return cancel_and_drain_with_wait(2000, [](HANDLE event, DWORD timeout) {
            return WaitForSingleObject(event, timeout);
        });
    }
    bool cancel_and_drain_with_wait(DWORD cleanup_timeout_ms,
                                    const std::function<DWORD(HANDLE, DWORD)>& wait_event) {
        if (state_ == State::complete) return true;
        if (state_ != State::pending) return false;
        if (!CancelIoEx(pipe_, &ov_)) {
            const DWORD error = GetLastError();
            if (error != ERROR_NOT_FOUND) { retain(); return false; }
        }
        const DWORD cancelled = wait_event(event_, cleanup_timeout_ms);
        if (cancelled != WAIT_OBJECT_0) { retain(); return false; }
        DWORD transferred = 0;
        if (GetOverlappedResult(pipe_, &ov_, &transferred, FALSE)) {
            transferred_ = transferred; last_error_ = ERROR_SUCCESS; state_ = State::complete;
            release_retention_after_completion();
            return true; // completion raced cancellation
        }
        last_error_ = GetLastError();
        if (last_error_ == ERROR_OPERATION_ABORTED) {
            state_ = State::cancelled;
            release_retention_after_completion();
            return false;
        }
        if (last_error_ == ERROR_IO_INCOMPLETE) { retain(); return false; }
        if (is_disconnect_error(last_error_)) {
            state_ = State::disconnected;
            release_retention_after_completion();
            return false;
        }
        state_ = State::failed;
        release_retention_after_completion();
        return false;
    }
    bool pending() const { return state_ == State::pending; }
    DWORD transferred() const { return transferred_; }
    const unsigned char* data() const { return buffer_.data(); }
    bool complete() const { return state_ == State::complete; }
    bool cancelled() const { return state_ == State::cancelled; }
    bool disconnected() const { return state_ == State::disconnected; }
    bool terminal() const { return state_ == State::complete || state_ == State::cancelled ||
                                   state_ == State::disconnected || state_ == State::failed; }
    bool cleanup_permitted() const { return terminal(); }
    bool resources_valid() const {
        DWORD flags = 0;
        return valid_ && pipe_ && event_ && ov_.hEvent == event_ && !buffer_.empty() &&
               buffer_.data() && GetHandleInformation(pipe_, &flags) &&
               GetHandleInformation(event_, &flags);
    }
    const OVERLAPPED* overlapped_address() const { return &ov_; }
    const unsigned char* buffer_address() const { return buffer_.data(); }
    HANDLE pipe_handle() const { return pipe_; }
    HANDLE event_handle() const { return event_; }
    static std::size_t retained_count() {
        std::lock_guard<std::mutex> lock(retained_mutex());
        return retained().size();
    }
    bool release_retention_after_completion() {
        if (!terminal()) return false;
        std::lock_guard<std::mutex> lock(retained_mutex());
        if (retained_) {
            auto& items = retained();
            items.erase(std::remove_if(items.begin(), items.end(), [this](const auto& item) {
                return item.get() == this;
            }), items.end());
            retained_ = false;
        }
        return true;
    }
    StartResult start_result() const { return start_result_; }
    DWORD last_error() const { return last_error_; }
private:
    static bool is_disconnect_error(DWORD error) {
        return error == ERROR_BROKEN_PIPE || error == ERROR_NO_DATA ||
               error == ERROR_PIPE_NOT_CONNECTED;
    }
    enum class State { created, pending, complete, cancelled, disconnected, failed };
    bool retain() {
        // Self-own before issuing I/O, and keep ownership until completion is confirmed.
        try {
            std::lock_guard<std::mutex> lock(retained_mutex());
            if (!retained_) {
                auto& items = retained();
                items.push_back(shared_from_this());
                retained_ = true;
            }
            return true;
        } catch (...) {
            return false;
        }
    }
    static std::vector<std::shared_ptr<OwnedOperation>>& retained() {
        static auto* items = new std::vector<std::shared_ptr<OwnedOperation>>(); return *items;
    }
    static std::mutex& retained_mutex() { static auto* mutex = new std::mutex(); return *mutex; }
    HANDLE pipe_ = nullptr, event_ = nullptr;
    OVERLAPPED ov_{};
    std::vector<unsigned char> buffer_ = std::vector<unsigned char>(4096);
    State state_ = State::created;
    DWORD transferred_ = 0;
    DWORD last_error_ = ERROR_SUCCESS;
    StartResult start_result_ = StartResult::failed;
    bool valid_ = false;
    bool retained_ = false;
};

class OwnedConnect : public std::enable_shared_from_this<OwnedConnect> {
public:
    enum class StartResult { immediate, pending, failed };
    explicit OwnedConnect(HANDLE server) {
        if (!DuplicateHandle(GetCurrentProcess(), server, GetCurrentProcess(), &pipe_, 0, FALSE,
                             DUPLICATE_SAME_ACCESS)) return;
        event_ = CreateEventW(nullptr, TRUE, FALSE, nullptr);
        if (!event_) return;
        ov_.hEvent = event_;
        valid_ = true;
    }
    ~OwnedConnect() {
        if (event_) CloseHandle(event_);
        if (pipe_) CloseHandle(pipe_);
    }
    OwnedConnect(const OwnedConnect&) = delete;
    OwnedConnect& operator=(const OwnedConnect&) = delete;

    StartResult start() {
        if (!valid_ || !retain()) return start_result_ = StartResult::failed;
        const BOOL result = ConnectNamedPipe(pipe_, &ov_);
        if (result) {
            state_ = State::complete;
            connected_ = true;
            release_retention_after_completion();
            return start_result_ = StartResult::immediate;
        }
        last_error_ = GetLastError();
        if (last_error_ == ERROR_PIPE_CONNECTED) {
            state_ = State::complete;
            connected_ = true;
            release_retention_after_completion();
            return start_result_ = StartResult::immediate;
        }
        if (last_error_ == ERROR_IO_PENDING) {
            state_ = State::pending;
            return start_result_ = StartResult::pending;
        }
        state_ = State::failed;
        release_retention_after_completion();
        return start_result_ = StartResult::failed;
    }

    bool wait(DWORD timeout_ms) {
        if (state_ == State::complete) return connected_;
        if (state_ != State::pending) return false;
        const DWORD wait_result = WaitForSingleObject(event_, timeout_ms);
        if (wait_result == WAIT_TIMEOUT) return cancel_and_drain();
        if (wait_result != WAIT_OBJECT_0) { retain(); return false; }
        return observe_completion();
    }

    bool cancel_and_drain() {
        if (state_ == State::complete) return connected_;
        if (state_ != State::pending) return false;
        if (!CancelIoEx(pipe_, &ov_) && GetLastError() != ERROR_NOT_FOUND) {
            retain();
            return false;
        }
        const DWORD wait_result = WaitForSingleObject(event_, 2000);
        if (wait_result != WAIT_OBJECT_0) { retain(); return false; }
        return observe_completion();
    }

    bool connected() const { return state_ == State::complete && connected_; }
    bool pending() const { return state_ == State::pending; }
    HANDLE pipe_handle() const { return pipe_; }
    HANDLE event_handle() const { return event_; }
    static std::size_t retained_count() {
        std::lock_guard<std::mutex> lock(retained_mutex());
        return retained().size();
    }

private:
    enum class State { created, pending, complete, cancelled, failed };

    bool observe_completion() {
        DWORD ignored = 0;
        if (GetOverlappedResult(pipe_, &ov_, &ignored, FALSE)) {
            state_ = State::complete;
            connected_ = true;
            last_error_ = ERROR_SUCCESS;
            release_retention_after_completion();
            return true;
        }
        last_error_ = GetLastError();
        if (last_error_ == ERROR_IO_INCOMPLETE) { retain(); return false; }
        state_ = last_error_ == ERROR_OPERATION_ABORTED ? State::cancelled : State::failed;
        release_retention_after_completion();
        return false;
    }

    bool retain() {
        try {
            std::lock_guard<std::mutex> lock(retained_mutex());
            if (!retained_) {
                auto& items = retained();
                items.push_back(shared_from_this());
                retained_ = true;
            }
            return true;
        } catch (...) {
            return false;
        }
    }
    bool release_retention_after_completion() {
        if (state_ == State::pending) return false;
        std::lock_guard<std::mutex> lock(retained_mutex());
        if (retained_) {
            auto& items = retained();
            items.erase(std::remove_if(items.begin(), items.end(), [this](const auto& item) {
                return item.get() == this;
            }), items.end());
            retained_ = false;
        }
        return true;
    }
    static std::vector<std::shared_ptr<OwnedConnect>>& retained() {
        static auto* items = new std::vector<std::shared_ptr<OwnedConnect>>();
        return *items;
    }
    static std::mutex& retained_mutex() { static auto* mutex = new std::mutex(); return *mutex; }

    HANDLE pipe_ = nullptr;
    HANDLE event_ = nullptr;
    OVERLAPPED ov_{};
    State state_ = State::created;
    StartResult start_result_ = StartResult::failed;
    DWORD last_error_ = ERROR_SUCCESS;
    bool valid_ = false;
    bool connected_ = false;
    bool retained_ = false;
};

void log_win32_failure(const char* stage, DWORD error) {
    char* message = nullptr;
    const DWORD count = FormatMessageA(FORMAT_MESSAGE_ALLOCATE_BUFFER | FORMAT_MESSAGE_FROM_SYSTEM |
        FORMAT_MESSAGE_IGNORE_INSERTS, nullptr, error, 0, reinterpret_cast<char*>(&message), 0, nullptr);
    std::cerr << "NATIVE_DIAGNOSTIC stage=" << stage << " win32_error=" << error << " message=\""
              << (count && message ? message : "message unavailable") << "\"\n";
    if (message) LocalFree(message);
}

bool check(bool ok, const char* name) { std::cout << (ok ? "PASS " : "FAIL ") << name << "\n"; return ok; }

bool write_fixture_bytes(HANDLE pipe, const unsigned char* bytes, DWORD count) {
    auto operation = std::make_shared<OwnedOperation>(pipe, count);
    const auto started = operation->start_write(bytes, count);
    if (started == OwnedOperation::StartResult::failed) return false;
    if (started == OwnedOperation::StartResult::pending && !operation->wait(2000)) return false;
    return operation->complete() && operation->transferred() == count;
}

bool read_fixture_bytes(HANDLE pipe, unsigned char* bytes, DWORD count) {
    auto operation = std::make_shared<OwnedOperation>(pipe, count);
    const auto started = operation->start_read();
    if (started == OwnedOperation::StartResult::failed) return false;
    if (started == OwnedOperation::StartResult::pending && !operation->wait(2000)) return false;
    if (!operation->complete() || operation->transferred() != count) return false;
    std::copy(operation->data(), operation->data() + count, bytes);
    return true;
}

bool connect_fixture_pipe(const std::wstring& name, HANDLE& server, HANDLE& client,
                          DWORD client_flags = 0) {
    server = CreateNamedPipeW(name.c_str(), PIPE_ACCESS_DUPLEX | FILE_FLAG_OVERLAPPED,
        PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT | PIPE_REJECT_REMOTE_CLIENTS,
        1, 4096, 4096, 0, nullptr);
    if (server == INVALID_HANDLE_VALUE) {
        const DWORD error = GetLastError();
        log_win32_failure("CreateNamedPipeW", error);
        return false;
    }
    client = CreateFileW(name.c_str(), GENERIC_READ | GENERIC_WRITE, 0, nullptr, OPEN_EXISTING,
                         client_flags, nullptr);
    if (client == INVALID_HANDLE_VALUE) {
        const DWORD error = GetLastError();
        log_win32_failure("CreateFileW_pipe_client", error);
        CloseHandle(server); server = INVALID_HANDLE_VALUE; return false;
    }
    const std::size_t retained_before = OwnedConnect::retained_count();
    auto connect = std::make_shared<OwnedConnect>(server);
    const HANDLE operation_pipe = connect->pipe_handle();
    const HANDLE operation_event = connect->event_handle();
    std::weak_ptr<OwnedConnect> weak_connect = connect;
    const auto started = connect->start();
    const bool retained_during_pending = started != OwnedConnect::StartResult::pending ||
        OwnedConnect::retained_count() == retained_before + 1;
    const bool ok = started == OwnedConnect::StartResult::immediate ? connect->connected() :
                    started == OwnedConnect::StartResult::pending && connect->wait(2000) && connect->connected();
    const bool ownership_after_result = connect->pending() ?
        OwnedConnect::retained_count() == retained_before + 1 :
        OwnedConnect::retained_count() == retained_before;
    connect.reset();
    DWORD handle_flags = 0;
    const bool operation_resources_released = weak_connect.expired() &&
        !GetHandleInformation(operation_pipe, &handle_flags) &&
        !GetHandleInformation(operation_event, &handle_flags);
    if (!ok) { CloseHandle(client); CloseHandle(server); client = server = INVALID_HANDLE_VALUE; }
    return ok && retained_during_pending && ownership_after_result && operation_resources_released;
}

bool pending_read_peer_disconnect_is_drained() {
    const std::wstring name = L"\\\\.\\pipe\\mitra-overlapped-disconnect-read-" +
                              std::to_wstring(GetCurrentProcessId());
    HANDLE server = INVALID_HANDLE_VALUE, client = INVALID_HANDLE_VALUE;
    if (!connect_fixture_pipe(name, server, client)) return false;

    auto read = std::make_shared<OwnedOperation>(server, 4096);
    const auto started = read->start_read();
    const bool pending = started == OwnedOperation::StartResult::pending &&
                         read->last_error() == ERROR_IO_PENDING && read->pending();
    const BOOL disconnected = DisconnectNamedPipe(server);
    const DWORD disconnect_error = disconnected ? ERROR_SUCCESS : GetLastError();
    if (pending) read->wait(2000);
    const bool drained = pending && read->terminal() && !read->pending();
    // A peer disconnect should complete the read with a documented disconnect status;
    // cancellation and unrelated I/O errors are not treated as equivalent.
    const bool expected_disconnect = read->disconnected() &&
        (read->last_error() == ERROR_BROKEN_PIPE || read->last_error() == ERROR_NO_DATA ||
         read->last_error() == ERROR_PIPE_NOT_CONNECTED);
    if (!expected_disconnect)
        std::cerr << "read completion classification: cancelled=" << read->cancelled()
                  << " disconnected=" << read->disconnected()
                  << " terminal=" << read->terminal()
                  << " completion_error=" << read->last_error() << "\n";
    if (!disconnected && disconnect_error != ERROR_PIPE_NOT_CONNECTED)
        std::cerr << "read disconnect API error=" << disconnect_error << "\n";
    CloseHandle(client);
    CloseHandle(server);
    return pending && drained && expected_disconnect &&
           (disconnected || disconnect_error == ERROR_PIPE_NOT_CONNECTED);
}

bool pending_write_peer_disconnect_is_drained() {
    const std::wstring name = L"\\\\.\\pipe\\mitra-overlapped-disconnect-write-" +
                              std::to_wstring(GetCurrentProcessId());
    HANDLE server = INVALID_HANDLE_VALUE, client = INVALID_HANDLE_VALUE;
    if (!connect_fixture_pipe(name, server, client)) return false;

    // The client is deliberately not reading. A write many times larger than the
    // configured pipe buffer must first be observed pending before disconnect.
    constexpr DWORD payload_size = 4 * 1024 * 1024;
    auto write = std::make_shared<OwnedOperation>(server, payload_size);
    std::vector<unsigned char> payload(payload_size, 0x6b);
    const auto started = write->start_write(payload.data(), payload_size);
    const bool pending = started == OwnedOperation::StartResult::pending &&
                         write->last_error() == ERROR_IO_PENDING && write->pending();
    const BOOL disconnected = DisconnectNamedPipe(server);
    const DWORD disconnect_error = disconnected ? ERROR_SUCCESS : GetLastError();
    const bool drained = pending && !write->wait(2000) && write->terminal();
    const bool expected_disconnect = write->disconnected() &&
        (write->last_error() == ERROR_BROKEN_PIPE || write->last_error() == ERROR_NO_DATA ||
         write->last_error() == ERROR_PIPE_NOT_CONNECTED);
    if (!expected_disconnect)
        std::cerr << "write completion classification: cancelled=" << write->cancelled()
                  << " disconnected=" << write->disconnected()
                  << " terminal=" << write->terminal()
                  << " completion_error=" << write->last_error() << "\n";
    if (!disconnected && disconnect_error != ERROR_PIPE_NOT_CONNECTED)
        std::cerr << "write disconnect API error=" << disconnect_error << "\n";
    CloseHandle(client);
    CloseHandle(server);
    return pending && drained && expected_disconnect &&
           (disconnected || disconnect_error == ERROR_PIPE_NOT_CONNECTED);
}

struct RacePeerContext {
    HANDLE gate = nullptr;
    HANDLE client = nullptr;
    HANDLE server = nullptr;
    std::atomic<bool> write_ok{false};
};

struct RetainedRacePeer {
    HANDLE thread = nullptr;
    std::shared_ptr<RacePeerContext> context;
};

std::vector<RetainedRacePeer>& retained_race_peers() {
    static auto* workers = new std::vector<RetainedRacePeer>();
    return *workers;
}

std::mutex& retained_race_peers_mutex() {
    static auto* mutex = new std::mutex();
    return *mutex;
}

bool reserve_race_peer_retention_slot() {
    try {
        std::lock_guard<std::mutex> lock(retained_race_peers_mutex());
        auto& workers = retained_race_peers();
        workers.reserve(workers.size() + 1);
        return true;
    } catch (...) {
        return false;
    }
}

bool retain_race_peer(HANDLE thread, const std::shared_ptr<RacePeerContext>& context) {
    try {
        std::lock_guard<std::mutex> lock(retained_race_peers_mutex());
        retained_race_peers().push_back({thread, context});
        return true;
    } catch (...) {
        return false;
    }
}

unsigned __stdcall race_peer_writer(void* raw_context) {
    std::unique_ptr<std::shared_ptr<RacePeerContext>> startup(
        static_cast<std::shared_ptr<RacePeerContext>*>(raw_context));
    const auto context = *startup;
    if (WaitForSingleObject(context->gate, 2000) != WAIT_OBJECT_0) return 1;
    const unsigned char bytes[] = {4, 3, 2, 1};
    auto write = std::make_shared<OwnedOperation>(context->client, sizeof(bytes));
    const auto started = write->start_write(bytes, sizeof(bytes));
    const bool done = started == OwnedOperation::StartResult::immediate ||
                      (started == OwnedOperation::StartResult::pending && write->wait(2000));
    const bool success = done && write->complete() && write->transferred() == sizeof(bytes);
    context->write_ok.store(success, std::memory_order_release);
    return success ? 0 : 2;
}

int peer_child_main(const wchar_t* pipe_name, const wchar_t* gate_name) {
    HANDLE client = CreateFileW(pipe_name, GENERIC_READ | GENERIC_WRITE, 0, nullptr,
                                OPEN_EXISTING, 0, nullptr);
    if (client == INVALID_HANDLE_VALUE) return 10;
    HANDLE gate = OpenEventW(SYNCHRONIZE, FALSE, gate_name);
    if (!gate) { CloseHandle(client); return 11; }

    const unsigned char ready = 0x51;
    unsigned char arm = 0;
    const unsigned char armed = 0x53;
    DWORD transferred = 0;
    const bool sent_ready = WriteFile(client, &ready, 1, &transferred, nullptr) && transferred == 1;
    transferred = 0;
    const bool received_arm = sent_ready && ReadFile(client, &arm, 1, &transferred, nullptr) &&
                              transferred == 1 && arm == 0x52;
    transferred = 0;
    const bool sent_armed = received_arm && WriteFile(client, &armed, 1, &transferred, nullptr) &&
                            transferred == 1;
    // The parent terminates this child after receiving ARMED. This finite event wait
    // keeps the peer endpoint open without relying on a timing delay.
    const DWORD released = sent_armed ? WaitForSingleObject(gate, 30000) : WAIT_FAILED;
    CloseHandle(gate);
    CloseHandle(client);
    return sent_armed && released == WAIT_OBJECT_0 ? 0 : 12;
}

bool pending_read_completes_after_peer_process_termination() {
    const std::wstring suffix = std::to_wstring(GetCurrentProcessId()) + L"-" +
                                std::to_wstring(GetTickCount());
    const std::wstring pipe_name = L"\\\\.\\pipe\\mitra-overlapped-child-peer-" + suffix;
    const std::wstring gate_name = L"Local\\mitra-overlapped-child-gate-" + suffix;
    HANDLE server = CreateNamedPipeW(pipe_name.c_str(), PIPE_ACCESS_DUPLEX | FILE_FLAG_OVERLAPPED,
        PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT | PIPE_REJECT_REMOTE_CLIENTS,
        1, 4096, 4096, 0, nullptr);
    if (server == INVALID_HANDLE_VALUE) return false;
    HANDLE gate = CreateEventW(nullptr, TRUE, FALSE, gate_name.c_str());
    if (!gate) { CloseHandle(server); return false; }

    wchar_t executable[MAX_PATH]{};
    const DWORD path_length = GetModuleFileNameW(nullptr, executable, MAX_PATH);
    if (path_length == 0 || path_length >= MAX_PATH) {
        CloseHandle(gate); CloseHandle(server); return false;
    }
    std::wstring command = L"\"" + std::wstring(executable, path_length) + L"\" --peer-child \"" +
                           pipe_name + L"\" \"" + gate_name + L"\"";
    PROCESS_INFORMATION child{};
    STARTUPINFOW startup{};
    startup.cb = sizeof(startup);
    if (!CreateProcessW(executable, &command[0], nullptr, nullptr, FALSE, 0, nullptr, nullptr,
                        &startup, &child)) {
        const DWORD error = GetLastError();
        log_win32_failure("peer_CreateProcessW", error);
        CloseHandle(gate); CloseHandle(server); return false;
    }

    auto connection = std::make_shared<OwnedConnect>(server);
    const auto connect_started = connection->start();
    const bool connected = connect_started == OwnedConnect::StartResult::immediate ? connection->connected() :
                           connect_started == OwnedConnect::StartResult::pending &&
                               connection->wait(2000) && connection->connected();

    bool protocol_ready = false;
    if (connected) {
        unsigned char marker = 0;
        const unsigned char arm = 0x52;
        unsigned char armed = 0;
        protocol_ready = read_fixture_bytes(server, &marker, 1) && marker == 0x51 &&
                         write_fixture_bytes(server, &arm, 1) &&
                         read_fixture_bytes(server, &armed, 1) && armed == 0x53;
    }

    std::shared_ptr<OwnedOperation> read;
    bool was_pending = false;
    if (protocol_ready) {
        read = std::make_shared<OwnedOperation>(server, 4096);
        was_pending = read->start_read() == OwnedOperation::StartResult::pending &&
                      read->last_error() == ERROR_IO_PENDING && read->pending();
    }

    bool terminated = false;
    if (was_pending && TerminateProcess(child.hProcess, 0x149))
        terminated = WaitForSingleObject(child.hProcess, 2000) == WAIT_OBJECT_0;
    if (!terminated) {
        // A failed test setup must still stop its child and drain any parent I/O safely.
        TerminateProcess(child.hProcess, 0x14a);
        const DWORD stopped = WaitForSingleObject(child.hProcess, 2000);
        terminated = stopped == WAIT_OBJECT_0;
    }

    bool completion_confirmed = false;
    bool expected_disconnect = false;
    if (read && was_pending && terminated) {
        read->wait(2000);
        completion_confirmed = read->terminal() && !read->pending();
        expected_disconnect = read->disconnected() &&
            (read->last_error() == ERROR_BROKEN_PIPE || read->last_error() == ERROR_NO_DATA ||
             read->last_error() == ERROR_PIPE_NOT_CONNECTED);
        if (!expected_disconnect)
            std::cerr << "child termination read classification: cancelled=" << read->cancelled()
                      << " disconnected=" << read->disconnected()
                      << " terminal=" << read->terminal()
                      << " completion_error=" << read->last_error() << "\n";
    } else if (read && read->pending()) {
        // If the peer could not be stopped, request cancellation but let OwnedOperation
        // retain every resource unless cancellation completion is confirmed.
        read->cancel_and_drain();
    }

    DWORD child_exit = STILL_ACTIVE;
    if (terminated) GetExitCodeProcess(child.hProcess, &child_exit);
    if (!terminated) {
        static auto* retained_processes = new std::vector<std::pair<HANDLE, HANDLE>>();
        retained_processes->emplace_back(child.hProcess, child.hThread);
    } else {
        CloseHandle(child.hThread);
        CloseHandle(child.hProcess);
    }
    SetEvent(gate);
    CloseHandle(gate);
    if (server != INVALID_HANDLE_VALUE) CloseHandle(server);
    return connected && protocol_ready && was_pending && terminated && child_exit != STILL_ACTIVE &&
           completion_confirmed && expected_disconnect;
}

bool unconfirmed_cancellation_retains_operation_resources() {
    const std::wstring name = L"\\\\.\\pipe\\mitra-overlapped-retention-" +
                              std::to_wstring(GetCurrentProcessId());
    HANDLE server = INVALID_HANDLE_VALUE, client = INVALID_HANDLE_VALUE;
    if (!connect_fixture_pipe(name, server, client)) return false;

    const std::size_t retained_before = OwnedOperation::retained_count();
    auto operation = std::make_shared<OwnedOperation>(server, 4096);
    const bool started_pending = operation->start_read() == OwnedOperation::StartResult::pending &&
                                 operation->last_error() == ERROR_IO_PENDING && operation->pending();
    const OVERLAPPED* const original_overlapped = operation->overlapped_address();
    const unsigned char* const original_buffer = operation->buffer_address();
    const HANDLE original_pipe = operation->pipe_handle();
    const HANDLE original_event = operation->event_handle();
    std::weak_ptr<OwnedOperation> weak_operation = operation;

    bool forced_wait_called = false;
    const bool drain_result = operation->cancel_and_drain_with_wait(1,
        [&forced_wait_called](HANDLE event, DWORD timeout) {
            forced_wait_called = true;
            // This test seam simulates only that completion could not be observed
            // before the cleanup deadline. It does not report or fabricate I/O success.
            return event && timeout == 1 ? WAIT_TIMEOUT : WAIT_FAILED;
        });
    const bool retained_after_deadline = !drain_result && forced_wait_called &&
        operation->pending() && !operation->cleanup_permitted() &&
        !operation->release_retention_after_completion() &&
        OwnedOperation::retained_count() == retained_before + 1;

    operation.reset();
    auto retained_owner = weak_operation.lock();
    DWORD handle_flags = 0;
    const bool resources_still_owned = retained_owner &&
        retained_owner->overlapped_address() == original_overlapped &&
        retained_owner->buffer_address() == original_buffer &&
        retained_owner->pipe_handle() == original_pipe &&
        retained_owner->event_handle() == original_event && retained_owner->resources_valid() &&
        GetHandleInformation(original_pipe, &handle_flags) &&
        GetHandleInformation(original_event, &handle_flags);

    // Now use the real event and GetOverlappedResult path. Cleanup remains prohibited
    // unless this second call conclusively observes completion or cancellation.
    const bool final_result = retained_owner && !retained_owner->cancel_and_drain();
    const bool cancellation_confirmed = retained_owner && retained_owner->cancelled() &&
        retained_owner->last_error() == ERROR_OPERATION_ABORTED &&
        retained_owner->cleanup_permitted();
    const bool retention_released = retained_owner &&
        retained_owner->release_retention_after_completion() &&
        OwnedOperation::retained_count() == retained_before;
    retained_owner.reset();
    const bool operation_destroyed = weak_operation.expired();
    const bool operation_handles_closed =
        !GetHandleInformation(original_pipe, &handle_flags) &&
        !GetHandleInformation(original_event, &handle_flags);

    CloseHandle(client);
    CloseHandle(server);
    return started_pending && retained_after_deadline && resources_still_owned &&
           final_result && cancellation_confirmed && retention_released &&
           operation_destroyed && operation_handles_closed;
}

bool timeout_cancels_pending_read() {
    const std::wstring name = L"\\\\.\\pipe\\mitra-overlapped-fixture-" + std::to_wstring(GetCurrentProcessId());
    HANDLE server = INVALID_HANDLE_VALUE, client = INVALID_HANDLE_VALUE;
    if (!connect_fixture_pipe(name, server, client)) return false;
    auto op = std::make_shared<OwnedOperation>(server, 4096);
    const bool was_pending = op->start_read() == OwnedOperation::StartResult::pending && op->pending();
    const bool completed = op->wait(25);
    const bool result = was_pending && !completed && op->cancelled() && op->terminal();
    CloseHandle(client); CloseHandle(server);
    return result;
}

bool blocked_write_times_out_and_cancellation_completes() {
    const std::wstring name = L"\\\\.\\pipe\\mitra-overlapped-blocked-write-" + std::to_wstring(GetCurrentProcessId());
    HANDLE server = INVALID_HANDLE_VALUE, client = INVALID_HANDLE_VALUE;
    if (!connect_fixture_pipe(name, server, client, FILE_FLAG_OVERLAPPED)) return false;

    constexpr DWORD payload_size = 4 * 1024 * 1024;
    auto write = std::make_shared<OwnedOperation>(client, payload_size);
    std::vector<unsigned char> payload(payload_size, 0x5a);
    const auto outcome = write->start_write(payload.data(), payload_size);
    const bool was_pending = outcome == OwnedOperation::StartResult::pending &&
        write->last_error() == ERROR_IO_PENDING && write->pending();
    // The server deliberately does not read. A four-megabyte write cannot fit in the
    // configured 4096-byte pipe buffer, so this exercises a genuinely pending write.
    const bool completed = write->wait(100);
    const bool cancelled = !completed && write->cancelled() && !write->pending();
    CloseHandle(client); CloseHandle(server);
    return was_pending && cancelled;
}

bool completion_cancellation_race_is_drained() {
    const std::wstring name = L"\\\\.\\pipe\\mitra-overlapped-race-" + std::to_wstring(GetCurrentProcessId());
    HANDLE server = INVALID_HANDLE_VALUE, client = INVALID_HANDLE_VALUE;
    if (!connect_fixture_pipe(name, server, client, FILE_FLAG_OVERLAPPED)) return false;
    HANDLE gate = CreateEventW(nullptr, TRUE, FALSE, nullptr);
    if (!gate) { CloseHandle(client); CloseHandle(server); return false; }
    auto context = std::make_shared<RacePeerContext>();
    context->gate = gate;
    context->client = client;
    context->server = server;
    if (!reserve_race_peer_retention_slot()) {
        CloseHandle(gate); CloseHandle(client); CloseHandle(server); return false;
    }
    auto* startup_context = new (std::nothrow) std::shared_ptr<RacePeerContext>(context);
    if (!startup_context) { CloseHandle(gate); CloseHandle(client); CloseHandle(server); return false; }
    unsigned thread_id = 0;
    const std::uintptr_t raw_thread = _beginthreadex(nullptr, 0, race_peer_writer, startup_context, 0, &thread_id);
    if (raw_thread == 0) {
        delete startup_context;
        CloseHandle(gate); CloseHandle(client); CloseHandle(server);
        return false;
    }
    HANDLE peer_thread = reinterpret_cast<HANDLE>(raw_thread);
    auto read = std::make_shared<OwnedOperation>(server, 4);
    const bool read_pending = read->start_read() == OwnedOperation::StartResult::pending &&
                              read->last_error() == ERROR_IO_PENDING;
    // Release peer completion and cancellation from the same synchronization event.
    const bool gate_released = SetEvent(gate) != FALSE;
    if (read_pending) read->cancel_and_drain();
    const DWORD peer_wait = WaitForSingleObject(peer_thread, 10000);
    const bool peer_finished = peer_wait == WAIT_OBJECT_0;
    DWORD peer_exit = STILL_ACTIVE;
    if (peer_finished) GetExitCodeThread(peer_thread, &peer_exit);
    if (peer_finished) {
        CloseHandle(peer_thread);
        CloseHandle(gate);
        CloseHandle(client);
        CloseHandle(server);
    } else {
        // Keep the worker handle and every handle it may still use. Do not detach or
        // close resources after the finite deadline if worker completion is unknown.
        retain_race_peer(peer_thread, context);
    }
    const bool confirmed = (read->complete() && read->transferred() == 4) || read->cancelled();
    return read_pending && gate_released && peer_finished && peer_exit == 0 && confirmed &&
           (context->write_ok.load(std::memory_order_acquire) || read->cancelled());
}

bool successful_overlapped_exchange() {
    const std::wstring name = L"\\\\.\\pipe\\mitra-overlapped-exchange-" + std::to_wstring(GetCurrentProcessId());
    HANDLE server = INVALID_HANDLE_VALUE, client = INVALID_HANDLE_VALUE;
    if (!connect_fixture_pipe(name, server, client, FILE_FLAG_OVERLAPPED)) return false;
    const std::size_t retained_before = OwnedOperation::retained_count();
    auto read = std::make_shared<OwnedOperation>(server, 4);
    auto write = std::make_shared<OwnedOperation>(client, 4);
    const HANDLE read_pipe = read->pipe_handle(), read_event = read->event_handle();
    const HANDLE write_pipe = write->pipe_handle(), write_event = write->event_handle();
    std::weak_ptr<OwnedOperation> weak_read = read, weak_write = write;
    const unsigned char bytes[] = {1, 2, 3, 4};
    const auto read_start = read->start_read();
    const bool read_registered = read_start != OwnedOperation::StartResult::pending ||
        OwnedOperation::retained_count() == retained_before + 1;
    const auto write_start = write->start_write(bytes, sizeof(bytes));
    const std::size_t pending_count = static_cast<std::size_t>(read_start == OwnedOperation::StartResult::pending) +
                                      static_cast<std::size_t>(write_start == OwnedOperation::StartResult::pending);
    const bool write_registered = write_start != OwnedOperation::StartResult::pending ||
        OwnedOperation::retained_count() == retained_before + pending_count;
    const bool write_done = write_start == OwnedOperation::StartResult::immediate ? write->complete() :
                            write_start == OwnedOperation::StartResult::pending && write->wait(2000) && write->complete();
    const bool write_released = write_done && OwnedOperation::retained_count() ==
        retained_before + static_cast<std::size_t>(read_start == OwnedOperation::StartResult::pending);
    const bool read_done = read_start == OwnedOperation::StartResult::immediate ? read->complete() :
                           read_start == OwnedOperation::StartResult::pending && read->wait(2000) && read->complete();
    const bool both_released = read_done && OwnedOperation::retained_count() == retained_before;
    const bool bytes_match = read->transferred() == sizeof(bytes) && write->transferred() == sizeof(bytes);
    read.reset();
    write.reset();
    DWORD flags = 0;
    const bool resources_released = weak_read.expired() && weak_write.expired() &&
        !GetHandleInformation(read_pipe, &flags) && !GetHandleInformation(read_event, &flags) &&
        !GetHandleInformation(write_pipe, &flags) && !GetHandleInformation(write_event, &flags);
    CloseHandle(client); CloseHandle(server);
    return read_registered && write_registered && write_done && write_released &&
           read_done && both_released && bytes_match && resources_released;
}

bool immediate_overlapped_write_is_reported_exactly() {
    const std::wstring name = L"\\\\.\\pipe\\mitra-overlapped-immediate-" + std::to_wstring(GetCurrentProcessId());
    HANDLE server = INVALID_HANDLE_VALUE, client = INVALID_HANDLE_VALUE;
    if (!connect_fixture_pipe(name, server, client, FILE_FLAG_OVERLAPPED)) return false;
    const std::size_t retained_before = OwnedOperation::retained_count();
    auto write = std::make_shared<OwnedOperation>(client, 4);
    const unsigned char bytes[] = {9, 8, 7, 6};
    const HANDLE operation_pipe = write->pipe_handle();
    const HANDLE operation_event = write->event_handle();
    std::weak_ptr<OwnedOperation> weak_write = write;
    const auto outcome = write->start_write(bytes, sizeof(bytes));
    const bool retained_while_pending = outcome != OwnedOperation::StartResult::pending ||
        OwnedOperation::retained_count() == retained_before + 1;
    const bool completed = outcome == OwnedOperation::StartResult::immediate ? write->complete() :
                           outcome == OwnedOperation::StartResult::pending && write->wait(2000) && write->complete();
    const bool exact = retained_while_pending && completed && write->last_error() == ERROR_SUCCESS &&
        write->transferred() == sizeof(bytes) && OwnedOperation::retained_count() == retained_before;
    write.reset();
    DWORD flags = 0;
    const bool operation_resources_released = weak_write.expired() &&
        !GetHandleInformation(operation_pipe, &flags) && !GetHandleInformation(operation_event, &flags);
    CloseHandle(client); CloseHandle(server);
    return exact && operation_resources_released;
}

bool pending_read_reports_io_pending_and_completes() {
    const std::wstring name = L"\\\\.\\pipe\\mitra-overlapped-pending-" + std::to_wstring(GetCurrentProcessId());
    HANDLE server = INVALID_HANDLE_VALUE, client = INVALID_HANDLE_VALUE;
    if (!connect_fixture_pipe(name, server, client)) return false;
    auto read = std::make_shared<OwnedOperation>(server, 4);
    const auto outcome = read->start_read();
    const bool pending_exact = outcome == OwnedOperation::StartResult::pending && read->last_error() == ERROR_IO_PENDING;
    const unsigned char bytes[] = {1, 3, 5, 7};
    DWORD sent = 0;
    const bool wrote = WriteFile(client, bytes, sizeof(bytes), &sent, nullptr) && sent == sizeof(bytes);
    const bool read_completed = outcome == OwnedOperation::StartResult::pending && read->wait(2000);
    const bool completed = pending_exact && wrote && read_completed && read->complete() && read->transferred() == sizeof(bytes);
    CloseHandle(client); CloseHandle(server);
    return completed;
}

} // namespace

int wmain(int argc, wchar_t* argv[]) {
    if (argc == 4 && std::wstring(argv[1]) == L"--peer-child")
        return peer_child_main(argv[2], argv[3]);
    std::cout << std::unitbuf << "NATIVE_DIAGNOSTIC suite_start executable=overlapped_pipe_tests parent_pid="
              << GetCurrentProcessId() << "\n";
    bool ok = check(immediate_overlapped_write_is_reported_exactly(), "immediate overlapped write result and byte count");
    ok &= check(pending_read_reports_io_pending_and_completes(), "ERROR_IO_PENDING read completes asynchronously");
    ok &= check(successful_overlapped_exchange(), "overlapped read/write completes");
    ok &= check(timeout_cancels_pending_read(), "pending read cancellation drains before cleanup");
    ok &= check(blocked_write_times_out_and_cancellation_completes(), "blocked write timeout and cancellation completion");
    ok &= check(completion_cancellation_race_is_drained(), "normal completion/cancellation race is drained");
    ok &= check(pending_read_peer_disconnect_is_drained(), "pending read completes with peer-disconnect status");
    ok &= check(pending_write_peer_disconnect_is_drained(), "pending write completes with peer-disconnect status");
    ok &= check(pending_read_completes_after_peer_process_termination(), "pending read completes after child peer process termination");
    ok &= check(unconfirmed_cancellation_retains_operation_resources(), "unconfirmed cancellation retains resources until completion is observed");
    return ok ? 0 : 1;
}
