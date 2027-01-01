"""CR-C3 exit gate: the audit chain is verified on the production read path.

Proves: a valid chain verifies; an altered entry fails with an error naming the
broken link; a removed entry fails; and verification runs when records are read
(``get_audit_events``, which backs the compliance CSV export) and through the
customer-runnable ``--verify-audit-log`` command.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from backend.security import audit_verify_cli
from backend.security.audit_logger import AuditChainError, AuditLogger


def _logger(tmp_path: Path, *, replica: bool = True) -> AuditLogger:
    return AuditLogger(
        {
            "log_dir": str(tmp_path / "ordinary"),
            "immutable_replica_dir": str(tmp_path / "replica"),
            "immutable_replica_enabled": replica,
            "immutable_hmac_secret": "test-key",
        },
        auto_start=False,
    )


def _write_three(logger: AuditLogger) -> list[str]:
    return [
        logger.log_audit_event("data_access", user_id="u1", action=f"read-{index}")
        for index in range(3)
    ]


def _lines(path: str) -> list[str]:
    return Path(path).read_text(encoding="utf-8").splitlines(keepends=True)


def _rewrite(path: str, lines: list[str]) -> None:
    Path(path).write_text("".join(lines), encoding="utf-8")


def test_valid_chain_verifies_and_reads(tmp_path):
    logger = _logger(tmp_path)
    ids = _write_three(logger)

    assert len(logger.verify_replica_chain()) == 3
    assert [event["id"] for event in logger.get_audit_events()] == ids
    summary = logger.verify_all()
    assert summary["verified"] is True
    assert summary["records_verified"] == 3
    assert summary["replica_entries_verified"] == 3


def test_altered_replica_entry_names_the_broken_link(tmp_path):
    logger = _logger(tmp_path)
    ids = _write_three(logger)
    lines = _lines(logger._immutable_log_file_path())
    lines[1] = lines[1].replace("read-1", "read-X")
    _rewrite(logger._immutable_log_file_path(), lines)

    with pytest.raises(AuditChainError) as excinfo:
        logger.verify_replica_chain()
    error = excinfo.value
    assert (error.line, error.event_id, error.reason) == (
        2,
        ids[1],
        "event_hash_mismatch",
    )
    assert "line 2" in str(error) and ids[1] in str(error)


def test_removed_replica_entry_fails_verification(tmp_path):
    logger = _logger(tmp_path)
    ids = _write_three(logger)
    lines = _lines(logger._immutable_log_file_path())
    del lines[1]
    _rewrite(logger._immutable_log_file_path(), lines)

    with pytest.raises(AuditChainError) as excinfo:
        logger.verify_replica_chain()
    assert excinfo.value.reason == "previous_hash_mismatch"
    assert excinfo.value.line == 2
    assert excinfo.value.event_id == ids[2]


def test_forged_replica_hash_fails_verification(tmp_path):
    logger = _logger(tmp_path)
    _write_three(logger)
    lines = _lines(logger._immutable_log_file_path())
    entry = json.loads(lines[2])
    entry["replica_hash"] = "0" * 64
    lines[2] = json.dumps(entry) + "\n"
    _rewrite(logger._immutable_log_file_path(), lines)

    with pytest.raises(AuditChainError, match="replica_hash_mismatch"):
        logger.verify_replica_chain()


def test_truncated_final_record_fails_verification(tmp_path):
    logger = _logger(tmp_path)
    _write_three(logger)
    path = logger._immutable_log_file_path()
    _rewrite(path, _lines(path)[:-1] + [_lines(path)[-1].rstrip("\n")[:-5]])
    with pytest.raises(AuditChainError) as excinfo:
        logger.verify_replica_chain()
    assert excinfo.value.reason == "incomplete_record"


def test_read_path_rejects_altered_ordinary_record(tmp_path):
    logger = _logger(tmp_path)
    ids = _write_three(logger)
    lines = _lines(logger.current_log_file)
    lines[0] = lines[0].replace("read-0", "read-X")
    _rewrite(logger.current_log_file, lines)

    with pytest.raises(AuditChainError) as excinfo:
        logger.get_audit_events()
    assert (excinfo.value.line, excinfo.value.event_id) == (1, ids[0])
    assert excinfo.value.reason == "event_hash_mismatch"


def test_read_path_rejects_record_missing_from_verified_chain(tmp_path):
    """A rehashed ordinary record that the chain never saw is an injection."""
    logger = _logger(tmp_path)
    _write_three(logger)
    forged = {
        "id": "forged",
        "timestamp": "2026-12-10T00:00:00+00:00",
        "event_type": "data_access",
        "status": "success",
    }
    forged["hash"] = AuditLogger._hash_json(forged)
    with open(logger.current_log_file, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(forged) + "\n")

    with pytest.raises(AuditChainError) as excinfo:
        logger.get_audit_events()
    assert excinfo.value.reason == "event_not_in_verified_chain"
    assert excinfo.value.event_id == "forged"


def test_read_path_rejects_tampered_chain_before_returning_records(tmp_path):
    logger = _logger(tmp_path)
    _write_three(logger)
    lines = _lines(logger._immutable_log_file_path())
    del lines[0]
    _rewrite(logger._immutable_log_file_path(), lines)

    with pytest.raises(AuditChainError, match="previous_hash_mismatch"):
        logger.get_audit_events()
    with pytest.raises(AuditChainError):
        logger.export_to_csv(str(tmp_path / "export.csv"))
    assert not (tmp_path / "export.csv").exists()


def test_read_path_without_replica_still_detects_alteration(tmp_path):
    logger = _logger(tmp_path, replica=False)
    _write_three(logger)
    lines = _lines(logger.current_log_file)
    lines[2] = lines[2].replace("read-2", "read-X")
    _rewrite(logger.current_log_file, lines)
    with pytest.raises(AuditChainError, match="event_hash_mismatch"):
        logger.get_audit_events()


def test_unreadable_record_is_an_error_not_an_empty_result(tmp_path):
    logger = _logger(tmp_path, replica=False)
    _write_three(logger)
    with open(logger.current_log_file, "a", encoding="utf-8") as stream:
        stream.write("{not json\n")
    with pytest.raises(AuditChainError, match="invalid_record"):
        logger.get_audit_events()


def test_cli_reports_verified_log(tmp_path):
    logger = _logger(tmp_path)
    _write_three(logger)
    out, err = io.StringIO(), io.StringIO()
    status = audit_verify_cli.run(
        [audit_verify_cli.FLAG], logger_factory=lambda: logger, stdout=out, stderr=err
    )
    assert status == audit_verify_cli.EXIT_VERIFIED
    assert json.loads(out.getvalue())["records_verified"] == 3
    assert err.getvalue() == ""


def test_cli_names_the_broken_link(tmp_path):
    logger = _logger(tmp_path)
    ids = _write_three(logger)
    lines = _lines(logger._immutable_log_file_path())
    lines[1] = lines[1].replace("read-1", "read-X")
    _rewrite(logger._immutable_log_file_path(), lines)
    out, err = io.StringIO(), io.StringIO()

    status = audit_verify_cli.run(
        [], logger_factory=lambda: logger, stdout=out, stderr=err
    )

    assert status == audit_verify_cli.EXIT_BROKEN
    report = json.loads(out.getvalue())
    assert report == {
        "verified": False,
        "file": logger._immutable_log_file_path(),
        "line": 2,
        "event_id": ids[1],
        "reason": "event_hash_mismatch",
    }
    assert "line 2" in err.getvalue()


def test_cli_rejects_unknown_arguments(tmp_path):
    err = io.StringIO()
    status = audit_verify_cli.run(["--bogus"], stdout=io.StringIO(), stderr=err)
    assert status == audit_verify_cli.EXIT_UNAVAILABLE
    assert "usage" in err.getvalue()


@pytest.mark.parametrize("flag, replica", [("0", False), ("1", True)])
def test_cli_and_runtime_share_one_audit_configuration(
    tmp_path, monkeypatch, flag, replica
):
    """The verify command opens the same directories the runtime writes to."""
    from app import owned_audit_logger_config

    monkeypatch.setenv("DLE_EXPERIMENTAL_EGRESS_AUDIT", flag)
    config = owned_audit_logger_config(tmp_path)
    assert config["log_dir"] == str(tmp_path / "logs" / "audit")
    assert config["immutable_replica_dir"] == str(tmp_path / "logs" / "audit_immutable")
    assert config.get("immutable_replica_enabled", False) is replica


def _write_synthetic_chain(logger: AuditLogger, count: int) -> tuple[str, list[str]]:
    """Write ``count`` valid chained replica entries without per-line fsync overhead."""
    path = Path(logger._immutable_log_file_path())
    path.parent.mkdir(parents=True, exist_ok=True)
    previous = ""
    ids: list[str] = []
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for index in range(count):
            event_id = f"evt-{index:05d}"
            event = {
                "id": event_id,
                "timestamp": "2026-12-31T00:00:00+00:00",
                "event_type": "data_access",
                "status": "success",
                "user_id": "u1",
                "action": f"read-{index}",
            }
            event_hash = AuditLogger._hash_json(event)
            event_with_hash = {**event, "hash": event_hash}
            ts = "2026-12-31T00:00:00+00:00"
            replica_hash = logger._compute_immutable_replica_hash(
                event_hash, previous, ts
            )
            record = {
                "replica_timestamp": ts,
                "event_id": event_id,
                "event_hash": event_hash,
                "previous_replica_hash": previous,
                "replica_hash": replica_hash,
                "event": event_with_hash,
            }
            stream.write(json.dumps(record) + "\n")
            previous = replica_hash
            ids.append(event_id)
    return str(path), ids


def test_signed_daily_checkpoint_verifies_and_detects_tampering(tmp_path):
    logger = _logger(tmp_path)
    _write_three(logger)

    checkpoint = logger.write_daily_checkpoint()
    assert checkpoint["schema"] == "dle.audit-checkpoint.v1"
    assert checkpoint["entry_count"] == 3
    assert len(checkpoint["tail_hash"]) == 64
    assert len(checkpoint["signature"]) == 64

    result = logger.verify_daily_checkpoint()
    assert result["verified"] is True
    assert result["checkpoint_entry_count"] == 3
    assert result["replica_entry_count"] == 3
    assert logger.verify_all()["checkpoints_verified"] == 1

    # Appending after a checkpoint still verifies against the anchored prefix.
    logger.log_audit_event("data_access", user_id="u1", action="read-3")
    after_append = logger.verify_daily_checkpoint()
    assert after_append["checkpoint_entry_count"] == 3
    assert after_append["replica_entry_count"] == 4
    with pytest.raises(AuditChainError, match="checkpoint_count_mismatch"):
        logger.verify_daily_checkpoint(strict_exact_count=True)

    # Corrupt checkpoint signature must fail closed.
    cp_path = Path(logger._daily_checkpoint_path())
    tampered_cp = json.loads(cp_path.read_text(encoding="utf-8"))
    tampered_cp["signature"] = "f" * 64
    cp_path.write_text(json.dumps(tampered_cp), encoding="utf-8")
    with pytest.raises(AuditChainError, match="checkpoint_signature_invalid"):
        logger.verify_daily_checkpoint()

    # Truncating the replica below the checkpoint entry count must fail closed.
    logger.write_daily_checkpoint()
    replica_lines = _lines(logger._immutable_log_file_path())
    _rewrite(logger._immutable_log_file_path(), replica_lines[:-2])
    with pytest.raises(AuditChainError, match="checkpoint_count_mismatch"):
        logger.verify_daily_checkpoint()

    # Rebuilding a valid chain of the same length with different content fails tail anchor.
    rebuilt_logger = _logger(tmp_path / "rebuilt")
    _write_synthetic_chain(rebuilt_logger, 4)
    cp_path.write_text(
        Path(logger._daily_checkpoint_path()).read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    _rewrite(
        logger._immutable_log_file_path(),
        _lines(rebuilt_logger._immutable_log_file_path()),
    )
    with pytest.raises(AuditChainError, match="checkpoint_tail_hash_mismatch"):
        logger.verify_daily_checkpoint()


def test_ten_thousand_entry_chain_linear_verification_and_tamper_detection(tmp_path):
    import time

    small_logger = _logger(tmp_path / "small")
    _write_synthetic_chain(small_logger, 1_000)
    t0 = time.perf_counter()
    assert len(small_logger.verify_replica_chain()) == 1_000
    t_1k = max(time.perf_counter() - t0, 1e-6)

    large_logger = _logger(tmp_path / "large")
    replica_path, ids = _write_synthetic_chain(large_logger, 10_000)
    checkpoint = large_logger.write_daily_checkpoint()
    assert checkpoint["entry_count"] == 10_000

    t1 = time.perf_counter()
    cp_check = large_logger.verify_daily_checkpoint(strict_exact_count=True)
    t_10k = time.perf_counter() - t1

    assert cp_check["verified"] is True
    assert cp_check["replica_entry_count"] == 10_000
    # Guard against O(n^2) regression (10x input must stay well under 50x time).
    assert t_10k / t_1k < 50.0, f"Non-linear scaling: 1k={t_1k:.4f}s, 10k={t_10k:.4f}s"

    # Tamper entry #5000 (middle) and confirm exact broken link reported.
    lines = _lines(replica_path)
    lines[4_999] = lines[4_999].replace("read-4999", "read-TAMPERED")
    _rewrite(replica_path, lines)

    with pytest.raises(AuditChainError) as excinfo:
        large_logger.verify_daily_checkpoint()
    assert (excinfo.value.line, excinfo.value.event_id, excinfo.value.reason) == (
        5_000,
        ids[4_999],
        "event_hash_mismatch",
    )
