from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "launcher"))
import aitutor_supervisor_broker as broker
import aitutor_downloader

SESSION_SECRET = b"issue149-v1-test-secret-32-byte!"
INSTALL_UUID = "ad8ef0a8-8372-4409-9fb5-abbfecdb2407"
TRANSACTION_UUID = "a48ef0a8-8372-4409-9fb5-abbfecdb2407"
SESSION_ID = "0123456789abcdef0123456789abcdef"
SESSION_FIXTURE_PATH = Path(__file__).parent / "fixtures" / "supervisor_session_v1.json"


def test_shared_v1_fixture_secret_matches_native_hmac_key_size() -> None:
    import json

    fixture = json.loads(SESSION_FIXTURE_PATH.read_text(encoding="utf-8"))
    secret = bytes.fromhex(fixture["secret_hex"])
    assert len(fixture["secret_hex"]) == 64
    assert len(secret) == 32
    assert secret == SESSION_SECRET


def test_session_validator_shared_v1_fixtures() -> None:
    import hashlib
    import hmac
    import json

    fixture = json.loads(SESSION_FIXTURE_PATH.read_text(encoding="utf-8"))
    secret = bytes.fromhex(fixture["secret_hex"])
    for case in fixture["cases"]:
        messages = case.get("messages", [case.get("message")])
        canonical_values = case.get("canonical_utf8", [case.get("canonical_utf8")])
        if not isinstance(canonical_values, list):
            canonical_values = [canonical_values]
        expected = case["expected_valid"]
        expected_values = expected if isinstance(expected, list) else [expected]
        validator = broker.SessionValidator(secret, fixture["installation_uuid"],
            fixture["transaction_id"], fixture["session_id"])
        for message, canonical, should_accept in zip(messages, canonical_values, expected_values):
            body = {key: value for key, value in message.items() if key != "authentication"}
            actual_canonical = broker._canonical_json(body).decode("utf-8")
            assert actual_canonical == canonical, case["name"]
            calculated_mac = hmac.new(secret, actual_canonical.encode("utf-8"), hashlib.sha256).hexdigest()
            if case["name"] != "invalid_hmac":
                assert calculated_mac == message["authentication"], case["name"]
            if should_accept:
                assert validator.accept(message) == message["type"], case["name"]
            else:
                with pytest.raises(broker.BrokerUnavailable):
                    validator.accept(message)


def test_session_kdf_is_bound_to_all_authenticated_context_fields() -> None:
    secret = bytes(range(32))
    pipe_id = "mitra-aitutor-0123456789abcdef0123456789abcdef"
    baseline = broker.derive_session_key(secret, INSTALL_UUID, TRANSACTION_UUID, SESSION_ID, 2, pipe_id)
    assert len(baseline) == 32
    assert baseline.hex() == "34d143fe476eb1a99c01d13aecd8229c033f4b30a2617d58c8a5ab187791111b"
    assert broker.derive_session_key(secret, INSTALL_UUID, TRANSACTION_UUID, SESSION_ID, 2, pipe_id) == baseline
    assert broker.derive_session_key(secret, INSTALL_UUID, TRANSACTION_UUID, "f" * 32, 2, pipe_id) != baseline
    assert broker.derive_session_key(secret, INSTALL_UUID, "b48ef0a8-8372-4409-9fb5-abbfecdb2407", SESSION_ID, 2, pipe_id) != baseline
    assert broker.derive_session_key(secret, "bd8ef0a8-8372-4409-9fb5-abbfecdb2407", TRANSACTION_UUID, SESSION_ID, 2, pipe_id) != baseline
    with pytest.raises(broker.BrokerUnavailable, match="transport identifier"):
        broker.derive_session_key(secret, INSTALL_UUID, TRANSACTION_UUID, SESSION_ID, 2, pipe_id + "x")
    assert broker.derive_session_key(bytes(reversed(range(32))), INSTALL_UUID, TRANSACTION_UUID, SESSION_ID, 2, pipe_id) != baseline


@pytest.mark.parametrize("pipe_id", ["bad", "mitra-aitutor-../x", "mitra-aitutor-" + "g" * 32,
                                      "\\\\.\\pipe\\evil", "mitra-aitutor-" + "a" * 33])
def test_pipe_identifier_validation(pipe_id: str) -> None:
    assert not broker.valid_pipe_identifier(pipe_id)
    with pytest.raises(broker.BrokerUnavailable, match="transport identifier"):
        broker.derive_session_key(bytes(range(32)), INSTALL_UUID, TRANSACTION_UUID, SESSION_ID, 2, pipe_id)


def _ready_ack(key: bytes, *, install: str = INSTALL_UUID, transaction: str = TRANSACTION_UUID,
               session: str = SESSION_ID, sequence: int = 1, version: int = 1,
               secret_override: bytes | None = None) -> dict[str, object]:
    import hashlib
    import hmac
    body: dict[str, object] = {"version": version, "type": "READY", "installation_uuid": install,
        "transaction_id": transaction, "session_id": session, "sequence": sequence}
    body["authentication"] = hmac.new(secret_override or key, broker._canonical_json(body), hashlib.sha256).hexdigest()
    return body


def test_ready_ack_accepts_exact_authenticated_binding() -> None:
    key = bytes(range(32))
    broker.validate_ready_ack(_ready_ack(key), key, INSTALL_UUID, TRANSACTION_UUID, SESSION_ID)


@pytest.mark.parametrize("changes", [
    {"install": "bd8ef0a8-8372-4409-9fb5-abbfecdb2407"},
    {"transaction": "b48ef0a8-8372-4409-9fb5-abbfecdb2407"},
    {"session": "fedcba9876543210fedcba9876543210"},
    {"sequence": 2}, {"version": 2},
])
def test_ready_ack_rejects_wrong_binding_sequence_or_version(changes: dict[str, object]) -> None:
    key = bytes(range(32))
    with pytest.raises(broker.BrokerUnavailable):
        broker.validate_ready_ack(_ready_ack(key, **changes), key, INSTALL_UUID, TRANSACTION_UUID, SESSION_ID)


def test_ready_ack_rejects_bad_hmac() -> None:
    key = bytes(range(32))
    with pytest.raises(broker.BrokerUnavailable, match="authentication failed"):
        broker.validate_ready_ack(_ready_ack(key, secret_override=b"x" * 32), key,
                                  INSTALL_UUID, TRANSACTION_UUID, SESSION_ID)


@pytest.mark.parametrize("frame", [b"\x05\x00\x00\x00{}",
    (broker.MAX_FRAME_BYTES + 1).to_bytes(4, "little") + b"x" * (broker.MAX_FRAME_BYTES + 1)])
def test_ready_ack_rejects_malformed_or_oversized_frame(frame: bytes) -> None:
    with pytest.raises(broker.BrokerUnavailable):
        broker.validate_ready_ack(broker.decode_frame(frame), bytes(range(32)),
                                  INSTALL_UUID, TRANSACTION_UUID, SESSION_ID)


def _make_status_reply(key: bytes, install: str, transaction: str, session: str,
                       sequence: int = 2, kind: str = "STATUS", bad_mac: bool = False) -> dict[str, object]:
    import hashlib
    import hmac
    body: dict[str, object] = {"version": 1, "type": kind, "installation_uuid": install,
        "transaction_id": transaction, "session_id": session, "sequence": sequence}
    body["authentication"] = hmac.new(b"x" * 32 if bad_mac else key,
        broker._canonical_json(body), hashlib.sha256).hexdigest()
    return body


def _run_mock_handoff(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *, ready_sequence: int = 1,
                      response_sequence: int = 2, response_type: str = "STATUS",
                      bad_response_mac: bool = False, response_session: str | None = None,
                      response_transaction: str | None = None, disconnect: bool = False,
                      timeout: bool = False) -> tuple[broker.SupervisorBroker, list[str]]:
    import hashlib
    import hmac
    events: list[str] = []
    package = tmp_path / "pending.release.json"
    package.write_text("{}", encoding="utf-8")
    instance = broker.SupervisorBroker.__new__(broker.SupervisorBroker)
    instance.process = type("P", (), {"poll": lambda _self: None})()
    instance._request_handle = 101; instance._response_handle = 202
    instance._token = bytes(range(32)); instance.install_root = tmp_path / "app"
    instance.installation_id = INSTALL_UUID; instance.data_dir = tmp_path / "data"
    instance.staged_executable = tmp_path / "supervisor.exe"; instance._used = False
    written: list[bytes] = []
    monkeypatch.setattr(broker, "_write_request_handle", lambda _h, data: written.append(data))
    responses: list[dict[str, object]] = []
    def read_frame(_handle: int, timeout_seconds: float = 30.0) -> dict[str, object]:
        if timeout: raise broker.BrokerUnavailable("broker pipe read timed out")
        if disconnect: raise broker.BrokerUnavailable("broker pipe disconnected")
        if not responses:
            request = broker.decode_frame(written[0])
            payload = request["payload"]
            key = broker.derive_session_key(instance._token, INSTALL_UUID, payload["transaction_id"],
                payload["session_id"], 2, payload["pipe_identifier"])
            responses.extend([_ready_ack(key, install=INSTALL_UUID, transaction=payload["transaction_id"],
                session=payload["session_id"], sequence=ready_sequence),
                _make_status_reply(key, INSTALL_UUID, response_transaction or payload["transaction_id"],
                    response_session or payload["session_id"], response_sequence, response_type, bad_response_mac)])
        return responses.pop(0)
    monkeypatch.setattr(broker, "_read_pipe_frame", read_frame)
    monkeypatch.setattr(broker, "_write_pipe_frame", lambda _h, msg: events.append(str(msg["type"])))
    original_close_request = broker.SupervisorBroker._close_request
    def close_request(self: broker.SupervisorBroker) -> None:
        events.append("request-closed"); self._request_handle = 0
    monkeypatch.setattr(broker.SupervisorBroker, "_close_request", close_request)
    def close(self: broker.SupervisorBroker) -> None:
        self._close_request(); events.append("response-closed"); self._response_handle = 0
    monkeypatch.setattr(broker.SupervisorBroker, "close", close)
    return instance, events


def test_handoff_completes_ready_status_and_closes_both_handles(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    instance, events = _run_mock_handoff(monkeypatch, tmp_path)
    instance.handoff(tmp_path / "pending.release.json")
    assert events == ["STATUS", "request-closed", "request-closed", "response-closed"]


@pytest.mark.parametrize("kwargs", [
    {"ready_sequence": 2}, {"bad_response_mac": True},
    {"response_session": "f" * 32}, {"response_transaction": "b48ef0a8-8372-4409-9fb5-abbfecdb2407"},
    {"response_sequence": 3}, {"response_type": "ERROR"}, {"disconnect": True}, {"timeout": True},
])
def test_handoff_rejects_bad_exchange_and_closes_handles(monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path, kwargs: dict[str, object]) -> None:
    instance, events = _run_mock_handoff(monkeypatch, tmp_path, **kwargs)
    with pytest.raises(broker.BrokerUnavailable):
        instance.handoff(tmp_path / "pending.release.json")
    assert "response-closed" in events


def _session_message(kind: str, sequence: int, *, secret: bytes = SESSION_SECRET) -> dict[str, object]:
    import hashlib
    import hmac

    body: dict[str, object] = {
        "version": 1, "type": kind, "installation_uuid": INSTALL_UUID,
        "transaction_id": TRANSACTION_UUID, "session_id": SESSION_ID, "sequence": sequence,
    }
    body["authentication"] = hmac.new(secret, broker._canonical_json(body), hashlib.sha256).hexdigest()
    return body


def test_session_validator_accepts_sequence_progression() -> None:
    validator = broker.SessionValidator(SESSION_SECRET, INSTALL_UUID, TRANSACTION_UUID, SESSION_ID)
    assert validator.accept(_session_message("HELLO", 1)) == "HELLO"
    assert validator.accept(_session_message("AUTHENTICATE", 2)) == "AUTHENTICATE"
    assert validator.accept(_session_message("HEARTBEAT", 3)) == "HEARTBEAT"


def test_session_validator_accepts_status_message() -> None:
    validator = broker.SessionValidator(SESSION_SECRET, INSTALL_UUID, TRANSACTION_UUID, SESSION_ID)
    assert validator.accept(_session_message("STATUS", 1)) == "STATUS"


def test_session_validator_rejects_invalid_session_id() -> None:
    with pytest.raises(broker.BrokerUnavailable, match="invalid session id"):
        broker.SessionValidator(SESSION_SECRET, INSTALL_UUID, TRANSACTION_UUID, "bad")


def test_session_validator_rejects_invalid_hmac() -> None:
    validator = broker.SessionValidator(SESSION_SECRET, INSTALL_UUID, TRANSACTION_UUID, SESSION_ID)
    message = _session_message("HELLO", 1, secret=b"wrong secret")
    with pytest.raises(broker.BrokerUnavailable, match="authentication failed"):
        validator.accept(message)


@pytest.mark.parametrize("sequence", [1, 3])
def test_session_validator_rejects_replay_or_sequence_gap(sequence: int) -> None:
    validator = broker.SessionValidator(SESSION_SECRET, INSTALL_UUID, TRANSACTION_UUID, SESSION_ID)
    validator.accept(_session_message("HELLO", 1))
    with pytest.raises(broker.BrokerUnavailable, match="sequence rejected"):
        validator.accept(_session_message("HEARTBEAT", sequence))


def test_session_validator_rejects_invalid_initial_sequence_zero() -> None:
    validator = broker.SessionValidator(SESSION_SECRET, INSTALL_UUID, TRANSACTION_UUID, SESSION_ID)
    with pytest.raises(broker.BrokerUnavailable, match="sequence rejected"):
        validator.accept(_session_message("HELLO", 0))


def test_session_validator_rejects_unknown_type() -> None:
    validator = broker.SessionValidator(SESSION_SECRET, INSTALL_UUID, TRANSACTION_UUID, SESSION_ID)
    with pytest.raises(broker.BrokerUnavailable, match="type or sequence rejected"):
        validator.accept(_session_message("NOPE", 1))


@pytest.mark.parametrize("terminal", ["COMPLETE", "ERROR"])
def test_session_validator_rejects_messages_after_terminal(terminal: str) -> None:
    validator = broker.SessionValidator(SESSION_SECRET, INSTALL_UUID, TRANSACTION_UUID, SESSION_ID)
    assert validator.accept(_session_message(terminal, 1)) == terminal
    with pytest.raises(broker.BrokerUnavailable, match="terminal"):
        validator.accept(_session_message("STATUS", 2))


def test_session_frame_fixtures_reject_malformed_and_oversized() -> None:
    valid = broker.encode_frame(_session_message("HELLO", 1))
    assert broker.decode_frame(valid)["type"] == "HELLO"
    with pytest.raises(broker.BrokerUnavailable, match="malformed broker frame"):
        broker.decode_frame(b"\x05\x00\x00\x00{}")
    oversized = (broker.MAX_FRAME_BYTES + 1).to_bytes(4, "little") + b"x" * (broker.MAX_FRAME_BYTES + 1)
    with pytest.raises(broker.BrokerUnavailable, match="malformed broker frame"):
        broker.decode_frame(oversized)


@pytest.mark.parametrize("payload", [b"\xff", b"{not-json", b"[]"])
def test_session_frame_rejects_invalid_utf8_json_or_non_object_root(payload: bytes) -> None:
    frame = len(payload).to_bytes(4, "little") + payload
    with pytest.raises(broker.BrokerUnavailable):
        broker.decode_frame(frame)


def test_ownership_protocol_authenticates_and_enforces_order_and_replay() -> None:
    token = b"t" * 32
    install_id = "ad8ef0a8-8372-4409-9fb5-abbfecdb2407"
    transaction_id = "a48ef0a8-8372-4409-9fb5-abbfecdb2407"
    protocol = broker.OwnershipProtocol(token, install_id, 412, transaction_id)
    def message(state: str, sequence: int = 0) -> bytes:
        return broker._encode_protocol_message(token, state=state, installation_id=install_id,
                                               launcher_pid=412, transaction_id=transaction_id,
                                               sequence=sequence)
    assert protocol.accept(message("LOCK_ACQUIRED")) == "LOCK_ACQUIRED"
    with pytest.raises(broker.BrokerUnavailable, match="replay or invalid transition"):
        protocol.accept(message("LOCK_ACQUIRED"))
    assert protocol.accept(message("LAUNCHER_EXITED", 1)) == "LAUNCHER_EXITED"
    assert protocol.accept(message("SUPERVISOR_AUTHORIZED", 2)) == "SUPERVISOR_AUTHORIZED"
    assert protocol.accept(message("OPERATION_COMPLETED", 3)) == "OPERATION_COMPLETED"
    with pytest.raises(broker.BrokerUnavailable):
        protocol.accept(message("FAILED", 4))


def test_ownership_protocol_rejects_tampered_message() -> None:
    token = b"t" * 32
    frame = broker._encode_protocol_message(token, state="LOCK_ACQUIRED",
        installation_id="ad8ef0a8-8372-4409-9fb5-abbfecdb2407", launcher_pid=412,
        transaction_id="a48ef0a8-8372-4409-9fb5-abbfecdb2407", sequence=0)
    tampered = frame[:-1] + bytes([frame[-1] ^ 1])
    protocol = broker.OwnershipProtocol(token, "ad8ef0a8-8372-4409-9fb5-abbfecdb2407", 412,
                                        "a48ef0a8-8372-4409-9fb5-abbfecdb2407")
    with pytest.raises(broker.BrokerUnavailable):
        protocol.accept(tampered)


def test_python_and_native_supervisor_use_the_same_fixed_update_cache(tmp_path: Path) -> None:
    assert aitutor_downloader.default_update_cache(tmp_path) == tmp_path / "cache" / "updates"


def test_staged_supervisor_is_digest_named_and_cleaned_after_exit(tmp_path: Path) -> None:
    source = tmp_path / "install" / "launcher" / broker.BROKER_NAME
    source.parent.mkdir(parents=True)
    source.write_bytes(b"trusted packaged supervisor bytes")
    data_dir = tmp_path / "user-data"

    staged, digest = broker._stage_broker_executable(source, data_dir)

    assert staged.parent == data_dir / "cache" / broker.STAGED_SUPERVISOR_DIRNAME
    assert staged.name == f"aitutor_supervisor.{digest}.exe"
    assert staged.read_bytes() == source.read_bytes()
    assert broker.cleanup_staged_brokers(data_dir) == (staged,)
    assert not staged.exists()


def test_replaced_stage_copy_is_discarded_before_it_can_be_launched(tmp_path: Path) -> None:
    source = tmp_path / "install" / "launcher" / broker.BROKER_NAME
    source.parent.mkdir(parents=True)
    source.write_bytes(b"trusted packaged supervisor bytes")
    data_dir = tmp_path / "user-data"
    staged, _ = broker._stage_broker_executable(source, data_dir)
    staged.write_bytes(b"replaced supervisor")

    repaired, digest = broker._stage_broker_executable(source, data_dir)

    assert repaired == staged
    assert broker._sha256_file(repaired) == digest
    assert repaired.read_bytes() == source.read_bytes()


def test_packaged_supervisor_source_path_rejects_symlink_replacement(tmp_path: Path) -> None:
    root = tmp_path / "install"
    launcher = root / "launcher"
    launcher.mkdir(parents=True)
    source = launcher / broker.BROKER_NAME
    source.write_bytes(b"trusted packaged supervisor bytes")
    assert broker._validated_broker_path(root) == source
    outside = tmp_path / "untrusted.exe"
    outside.write_bytes(b"untrusted replacement")
    source.unlink()
    try:
        source.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("file symlinks are unavailable on this platform")
    with pytest.raises(broker.BrokerUnavailable, match="link or reparse point"):
        broker._validated_broker_path(root)


@pytest.mark.parametrize("link_kind", ["symlink", "hardlink"])
def test_staged_supervisor_location_rejects_unsafe_path_components(
    tmp_path: Path, link_kind: str,
) -> None:
    source = tmp_path / "install" / "launcher" / broker.BROKER_NAME
    source.parent.mkdir(parents=True)
    source.write_bytes(b"trusted packaged supervisor bytes")
    data_dir = tmp_path / "user-data"
    stage_dir = data_dir / "cache" / broker.STAGED_SUPERVISOR_DIRNAME
    stage_dir.mkdir(parents=True)
    external = tmp_path / "external"
    external.mkdir()
    if link_kind == "symlink":
        try:
            stage_dir.rmdir()
            stage_dir.symlink_to(external, target_is_directory=True)
        except (OSError, NotImplementedError):
            pytest.skip("directory symlinks are unavailable on this platform")
    else:
        staged, _ = broker._stage_broker_executable(source, data_dir)
        os.link(staged, external / staged.name)
        with pytest.raises(broker.BrokerUnavailable, match="private regular file|linked"):
            broker._stage_broker_executable(source, data_dir)
        return
    with pytest.raises(broker.BrokerUnavailable, match="link or reparse point"):
        broker._stage_broker_executable(source, data_dir)
