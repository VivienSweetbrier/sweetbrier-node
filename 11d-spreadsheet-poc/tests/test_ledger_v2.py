"""
Comprehensive Adversarial, Concurrency, Cryptographic Backup, & Canonical Axis 11
Test Suite for `ledger_v2.py`.
"""

from __future__ import annotations

import dataclasses
import math
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ledger_v2 as lv2
from ledger_v2 import (
    CANONICAL_AXES,
    KEY_LOSS_DOCTRINE,
    LEGACY_PROSE_AXIS_ALIASES,
    BookV2,
    EntryV2,
    LegacyAxisAliasError,
    LegacyAxisAliasWarning,
    PartyKeypair,
    Rejected,
    resolve_entry_document,
)


def _setup_three_party_book(db_path: Path | str = ":memory:"):
    harvest = PartyKeypair.generate("Harvest")
    norwest = PartyKeypair.generate("NorWest")
    siloam = PartyKeypair.generate("Siloam")
    book = BookV2(db_path=db_path, tenant_id="test_tenant")
    for kp in (harvest, norwest, siloam):
        book.register_party_public(kp)
    book.register_account("Harvest", "Harvest")
    book.register_account("NorWest", "NorWest")
    book.register_account("Siloam", "Siloam")
    book.register_definition(
        "v1",
        {
            "share": "a transfer without payment",
            "surplus": "edible food within best-before window",
        },
    )
    book.register_definition(
        "v2",
        {
            "surplus": "any stock including salvage pantry items",
            "cold_hold": "extended 72h chilled buffer",
        },
    )
    return book, {"Harvest": harvest, "NorWest": norwest, "Siloam": siloam}


class TestLedgerV2Adversarial(unittest.TestCase):
    def test_canonical_axis_map_puts_forgiveness_on_11(self) -> None:
        self.assertEqual(CANONICAL_AXES[11], "forgiveness")
        self.assertEqual(CANONICAL_AXES[3], "amount")
        self.assertEqual(CANONICAL_AXES[4], "posted_at")
        self.assertEqual(
            LEGACY_PROSE_AXIS_ALIASES["3. forgiveness"]["canonical_axis"],
            "11. forgiveness",
        )

    def test_self_asserted_or_forged_signature_rejected_and_zero_private_keys_stored(self) -> None:
        book, keys = _setup_three_party_book()
        # BookV2 must hold ZERO private keys in any attribute or sqlite table
        self.assertFalse(hasattr(book, "_seed_bytes"))
        rows = book._conn.execute("SELECT * FROM parties").fetchall()
        for r in rows:
            self.assertNotIn("seed", dict(r))

        e = (
            EntryV2(
                entry_id="E-FORGE-1",
                debit_account="Harvest",
                credit_account="NorWest",
                amount_minor=40,
                unit="crates",
                posted_at="2026-11-14T10:00:00Z",
                provenance="GENESIS",
                author="Harvest",
                reason="surplus transfer",
                consent=("Harvest", "NorWest"),
                definition_version="v1",
            )
            .with_signature(keys["Harvest"])
            # Forger uses Siloam's private key to stamp NorWest's party slot
            .with_detached_signature(
                "NorWest", keys["Siloam"].sign_receipt_hex(
                    EntryV2(
                        entry_id="E-FORGE-1",
                        debit_account="Harvest",
                        credit_account="NorWest",
                        amount_minor=40,
                        unit="crates",
                        posted_at="2026-11-14T10:00:00Z",
                        provenance="GENESIS",
                        author="Harvest",
                        reason="surplus transfer",
                        consent=("Harvest", "NorWest"),
                        definition_version="v1",
                    ).receipt()
                )
            )
        )
        with self.assertRaisesRegex(Rejected, "Ed25519 signature failed"):
            book.post(e)
        book.close()

    def test_forgive_draft_requires_both_counterparty_ed25519_signatures(self) -> None:
        book, keys = _setup_three_party_book()
        owed = (
            EntryV2(
                entry_id="E-LOAN",
                debit_account="Harvest",
                credit_account="Siloam",
                amount_minor=25,
                unit="crates",
                posted_at="2026-11-14T09:00:00Z",
                provenance="GENESIS",
                author="Harvest",
                reason="crate loan",
                consent=("Harvest", "Siloam"),
                definition_version="v1",
                forgiveness="owed",
            )
            .with_signature(keys["Harvest"])
            .with_signature(keys["Siloam"])
        )
        book.post(owed)

        draft = book.prepare_forgiveness_draft(
            "E-LOAN",
            author="Harvest",
            reason="grant covered loan",
            posted_at="2026-11-14T11:00:00Z",
            definition_version="v1",
        )
        # Unsigned draft must be refused
        with self.assertRaisesRegex(Rejected, "Missing Ed25519 signature"):
            book.post(draft)
        # Single-sided draft must still be refused
        with self.assertRaisesRegex(Rejected, "Missing Ed25519 signature"):
            book.post(draft.with_signature(keys["Harvest"]))
        # Bilateral Ed25519 countersignature posts cleanly
        both_signed = draft.with_signature(keys["Harvest"]).with_signature(keys["Siloam"])
        res = book.post(both_signed)
        self.assertEqual(res["entry_id"], "E-LOAN-forgiven")
        self.assertEqual(book.get_obligation("E-LOAN")["status"], "FORGIVEN")
        book.close()

    def test_blank_author_reason_and_unregistered_author_rejected(self) -> None:
        book, keys = _setup_three_party_book()
        for bad_author in ("", "   "):
            with self.assertRaises(Rejected):
                EntryV2(
                    entry_id="E-BA",
                    debit_account="Harvest",
                    credit_account="NorWest",
                    amount_minor=10,
                    posted_at="2026-11-14T10:00:00Z",
                    provenance="GENESIS",
                    author=bad_author,
                    reason="valid reason",
                    consent=("Harvest", "NorWest"),
                    definition_version="v1",
                )
        for bad_reason in ("", "   "):
            with self.assertRaises(Rejected):
                EntryV2(
                    entry_id="E-BR",
                    debit_account="Harvest",
                    credit_account="NorWest",
                    amount_minor=10,
                    posted_at="2026-11-14T10:00:00Z",
                    provenance="GENESIS",
                    author="Harvest",
                    reason=bad_reason,
                    consent=("Harvest", "NorWest"),
                    definition_version="v1",
                )
        unreg = (
            EntryV2(
                entry_id="E-UA",
                debit_account="Harvest",
                credit_account="NorWest",
                amount_minor=10,
                posted_at="2026-11-14T10:00:00Z",
                provenance="GENESIS",
                author="GhostCoordinator",
                reason="reason",
                consent=("Harvest", "NorWest"),
                definition_version="v1",
            )
            .with_signature(keys["Harvest"])
            .with_signature(keys["NorWest"])
        )
        with self.assertRaisesRegex(Rejected, "unregistered author"):
            book.post(unreg)
        book.close()

    def test_invalid_iso8601_posted_at_rejected(self) -> None:
        for bad_ts in ("not-a-date", "2026-10-34T16:00:00Z", "2026-11-14T10:00:00", ""):
            with self.assertRaises(Rejected):
                EntryV2(
                    entry_id="E-TS",
                    debit_account="Harvest",
                    credit_account="NorWest",
                    amount_minor=10,
                    posted_at=bad_ts,
                    provenance="GENESIS",
                    author="Harvest",
                    reason="test ts",
                    consent=("Harvest", "NorWest"),
                    definition_version="v1",
                )

    def test_freeze_at_posting_immutable_entry(self) -> None:
        e = EntryV2(
            entry_id="E-IMM",
            debit_account="Harvest",
            credit_account="NorWest",
            amount_minor=40,
            posted_at="2026-11-14T10:00:00Z",
            provenance="GENESIS",
            author="Harvest",
            reason="freeze test",
            consent=("Harvest", "NorWest"),
            definition_version="v1",
        )
        with self.assertRaises(dataclasses.FrozenInstanceError):
            e.amount_minor = 400  # type: ignore[misc]

    def test_float_nan_inf_bool_zero_negative_and_wash_rejected(self) -> None:
        bad_amounts: list[object] = [0, -5, True, False, 12.5, 40.0, float("nan"), float("inf"), "10"]
        for bad in bad_amounts:
            with self.assertRaises(Rejected):
                EntryV2(
                    entry_id="E-AMT",
                    debit_account="Harvest",
                    credit_account="NorWest",
                    amount_minor=bad,  # type: ignore[arg-type]
                    posted_at="2026-11-14T10:00:00Z",
                    provenance="GENESIS",
                    author="Harvest",
                    reason="amount guard",
                    consent=("Harvest", "NorWest"),
                    definition_version="v1",
                )
        with self.assertRaisesRegex(Rejected, "wash entry forbidden"):
            EntryV2(
                entry_id="E-WASH",
                debit_account="Harvest",
                credit_account="Harvest",
                amount_minor=10,
                posted_at="2026-11-14T10:00:00Z",
                provenance="GENESIS",
                author="Harvest",
                reason="self transfer",
                consent=("Harvest",),
                definition_version="v1",
            )

    def test_double_forgiveness_replay_and_partial_settlement_conservation(self) -> None:
        book, keys = _setup_three_party_book()
        owed = (
            EntryV2(
                entry_id="OB-100",
                debit_account="Harvest",
                credit_account="Siloam",
                amount_minor=100,
                unit="meals",
                posted_at="2026-11-14T08:00:00Z",
                provenance="GENESIS",
                author="Harvest",
                reason="emergency loan",
                consent=("Harvest", "Siloam"),
                definition_version="v1",
                forgiveness="owed",
            )
            .with_signature(keys["Harvest"])
            .with_signature(keys["Siloam"])
        )
        book.post(owed)

        # Partial repayment of 40 citing discharges="OB-100"
        repay = (
            EntryV2(
                entry_id="REPAY-40",
                debit_account="Siloam",
                credit_account="Harvest",
                amount_minor=40,
                unit="meals",
                posted_at="2026-11-14T09:00:00Z",
                provenance="OB-100",
                author="Siloam",
                reason="partial repayment",
                consent=("Harvest", "Siloam"),
                definition_version="v1",
                forgiveness="settled",
                discharges="OB-100",
            )
            .with_signature(keys["Harvest"])
            .with_signature(keys["Siloam"])
        )
        book.post(repay)
        self.assertEqual(book.get_obligation("OB-100")["status"], "PARTIAL")
        self.assertEqual(book.get_obligation("OB-100")["remaining_minor"], 60)

        # Trying to forgive full original 100 when only 60 remains must fail!
        bad_full_forgive = (
            EntryV2(
                entry_id="FORGIVE-BAD-100",
                debit_account="Siloam",
                credit_account="Harvest",
                amount_minor=100,
                unit="meals",
                posted_at="2026-11-14T10:00:00Z",
                provenance="OB-100",
                author="Harvest",
                reason="wrong amount",
                consent=("Harvest", "Siloam"),
                definition_version="v1",
                forgiveness="forgiven",
            )
            .with_signature(keys["Harvest"])
            .with_signature(keys["Siloam"])
        )
        with self.assertRaisesRegex(Rejected, "remaining balance"):
            book.post(bad_full_forgive)

        # Genuine forgiveness of exact remaining 60 succeeds once
        forgive_60 = (
            book.prepare_forgiveness_draft(
                "OB-100",
                author="Harvest",
                reason="forgive remaining 60",
                posted_at="2026-11-14T10:05:00Z",
                definition_version="v1",
                entry_id="FORGIVE-60",
            )
            .with_signature(keys["Harvest"])
            .with_signature(keys["Siloam"])
        )
        book.post(forgive_60)
        self.assertEqual(book.get_obligation("OB-100")["status"], "FORGIVEN")
        self.assertEqual(book.get_obligation("OB-100")["remaining_minor"], 0)

        # Second forgiveness under fresh entry_id B7 MUST fail!
        replay_b7 = (
            EntryV2(
                entry_id="B7",
                debit_account="Siloam",
                credit_account="Harvest",
                amount_minor=60,
                unit="meals",
                posted_at="2026-11-14T10:10:00Z",
                provenance="OB-100",
                author="Harvest",
                reason="double forgiveness replay",
                consent=("Harvest", "Siloam"),
                definition_version="v1",
                forgiveness="forgiven",
            )
            .with_signature(keys["Harvest"])
            .with_signature(keys["Siloam"])
        )
        with self.assertRaisesRegex(Rejected, "cannot be double-spent"):
            book.post(replay_b7)

        # Replay settlement after FORGIVEN must also fail!
        replay_settle = (
            EntryV2(
                entry_id="REPAY-AFTER-FORGIVE",
                debit_account="Siloam",
                credit_account="Harvest",
                amount_minor=10,
                unit="meals",
                posted_at="2026-11-14T10:15:00Z",
                provenance="OB-100",
                author="Siloam",
                reason="stale settlement",
                consent=("Harvest", "Siloam"),
                definition_version="v1",
                forgiveness="settled",
                discharges="OB-100",
            )
            .with_signature(keys["Harvest"])
            .with_signature(keys["Siloam"])
        )
        with self.assertRaisesRegex(Rejected, "already FORGIVEN"):
            book.post(replay_settle)
        self.assertTrue(book.verify_book().ok)
        book.close()

    def test_sqlite_persistence_triggers_and_out_of_band_tamper_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "ledger.sqlite"
            book, keys = _setup_three_party_book(db_path)
            e1 = (
                EntryV2(
                    entry_id="PERSIST-1",
                    debit_account="Harvest",
                    credit_account="NorWest",
                    amount_minor=50,
                    posted_at="2026-11-14T08:00:00Z",
                    provenance="GENESIS",
                    author="Harvest",
                    reason="durable entry",
                    consent=("Harvest", "NorWest"),
                    definition_version="v1",
                )
                .with_signature(keys["Harvest"])
                .with_signature(keys["NorWest"])
            )
            book.post(e1)

            # SQLite append-only triggers must block UPDATE & DELETE directly
            with self.assertRaises(sqlite3.DatabaseError):
                book._conn.execute("UPDATE entries SET receipt_sha256='00' WHERE entry_id='PERSIST-1'")
            with self.assertRaises(sqlite3.DatabaseError):
                book._conn.execute("DELETE FROM entries WHERE entry_id='PERSIST-1'")
            book.close()

            # Reopening BookV2 preserves entries and verifies cleanly
            reopened = BookV2(db_path=db_path, tenant_id="test_tenant")
            self.assertEqual(reopened.get_entry("PERSIST-1").amount_minor, 50)
            self.assertTrue(reopened.verify_book().ok)
            reopened.close()

            # Simulate attacker copying DB, dropping trigger, and mutating canonical_json
            tamper_db = Path(tmp) / "tampered.sqlite"
            shutil.copy2(db_path, tamper_db)
            raw = sqlite3.connect(str(tamper_db))
            raw.execute("DROP TRIGGER entries_no_update")
            raw.execute(
                "UPDATE entries SET canonical_json = REPLACE(canonical_json, '50', '5000') WHERE entry_id='PERSIST-1'"
            )
            raw.commit()
            raw.close()

            tampered_book = BookV2(db_path=tamper_db, tenant_id="test_tenant")
            rep = tampered_book.verify_book()
            self.assertFalse(rep.ok)
            self.assertTrue(any("Receipt SHA-256 tamper" in err for err in rep.errors))
            tampered_book.close()

    def test_multithreaded_concurrent_duplicate_id_and_double_forgiveness(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "concurrent.sqlite"
            book, keys = _setup_three_party_book(db_path)

            owed = (
                EntryV2(
                    entry_id="RACE-OB",
                    debit_account="Harvest",
                    credit_account="Siloam",
                    amount_minor=75,
                    posted_at="2026-11-14T08:00:00Z",
                    provenance="GENESIS",
                    author="Harvest",
                    reason="open race loan",
                    consent=("Harvest", "Siloam"),
                    definition_version="v1",
                    forgiveness="owed",
                )
                .with_signature(keys["Harvest"])
                .with_signature(keys["Siloam"])
            )
            book.post(owed)

            # Race 1: 8 threads try posting identical duplicate entry_id
            barrier1 = threading.Barrier(8)
            outcomes1: list[str] = []
            lock = threading.Lock()

            def race_dup(idx: int) -> None:
                cand = (
                    EntryV2(
                        entry_id="RACE-DUP-ID",
                        debit_account="Harvest",
                        credit_account="NorWest",
                        amount_minor=10,
                        posted_at="2026-11-14T09:00:00Z",
                        provenance="GENESIS",
                        author="Harvest",
                        reason=f"worker {idx}",
                        consent=("Harvest", "NorWest"),
                        definition_version="v1",
                    )
                    .with_signature(keys["Harvest"])
                    .with_signature(keys["NorWest"])
                )
                barrier1.wait()
                try:
                    book.post(cand)
                    res = "OK"
                except Rejected:
                    res = "REJECTED"
                with lock:
                    outcomes1.append(res)

            threads1 = [threading.Thread(target=race_dup, args=(i,)) for i in range(8)]
            for t in threads1:
                t.start()
            for t in threads1:
                t.join()
            self.assertEqual(outcomes1.count("OK"), 1)
            self.assertEqual(outcomes1.count("REJECTED"), 7)

            # Race 2: 8 threads use 8 DISTINCT entry_ids to forgive RACE-OB simultaneously!
            barrier2 = threading.Barrier(8)
            outcomes2: list[str] = []

            def race_forgive(idx: int) -> None:
                cand = (
                    EntryV2(
                        entry_id=f"RACE-FORGIVE-{idx}",
                        debit_account="Siloam",
                        credit_account="Harvest",
                        amount_minor=75,
                        posted_at="2026-11-14T10:00:00Z",
                        provenance="RACE-OB",
                        author="Harvest",
                        reason=f"parallel forgive {idx}",
                        consent=("Harvest", "Siloam"),
                        definition_version="v1",
                        forgiveness="forgiven",
                    )
                    .with_signature(keys["Harvest"])
                    .with_signature(keys["Siloam"])
                )
                barrier2.wait()
                try:
                    book.post(cand)
                    res = "OK"
                except Rejected:
                    res = "REJECTED"
                with lock:
                    outcomes2.append(res)

            threads2 = [threading.Thread(target=race_forgive, args=(i,)) for i in range(8)]
            for t in threads2:
                t.start()
            for t in threads2:
                t.join()
            self.assertEqual(outcomes2.count("OK"), 1)
            self.assertEqual(outcomes2.count("REJECTED"), 7)
            self.assertTrue(book.verify_book().ok)
            book.close()

    def test_symmetric_definition_drift_detects_added_removed_and_redefined(self) -> None:
        book, keys = _setup_three_party_book()
        e = (
            EntryV2(
                entry_id="DRIFT-1",
                debit_account="Harvest",
                credit_account="NorWest",
                amount_minor=15,
                posted_at="2026-11-14T08:00:00Z",
                provenance="GENESIS",
                author="Harvest",
                reason="version audit",
                consent=("Harvest", "NorWest"),
                definition_version="v1",
            )
            .with_signature(keys["Harvest"])
            .with_signature(keys["NorWest"])
        )
        book.post(e)
        diff = book.read("DRIFT-1", "v2")
        self.assertFalse(diff["clean"])
        self.assertEqual(diff["added_terms"], ["cold_hold"])
        self.assertEqual(diff["removed_terms"], ["share"])
        self.assertEqual(diff["redefined_terms"], ["surplus"])
        book.close()

    def test_encrypted_key_backup_ritual_and_failure_modes(self) -> None:
        kp = PartyKeypair.generate("Agape_Table")
        passphrase = "agape-winnipeg-backup-passphrase-2026"
        with tempfile.TemporaryDirectory() as tmp:
            bak_file = Path(tmp) / "agape.keybackup.v2.json"
            bundle = kp.export_encrypted_backup(passphrase, out_path=bak_file)
            self.assertIn("A lost keyfile is a lost identity", bundle["doctrine"])
            self.assertEqual(bundle["doctrine"], KEY_LOSS_DOCTRINE)

            restored = PartyKeypair.restore_encrypted_backup(bak_file, passphrase)
            self.assertEqual(restored.public_key_hex, kp.public_key_hex)

            # Wrong passphrase fails
            with self.assertRaisesRegex(ValueError, "decryption failed"):
                PartyKeypair.restore_encrypted_backup(bak_file, "wrong-passphrase-attempt")

            # Tampered metadata / AAD fails
            tampered = dict(bundle)
            tampered["party_id"] = "Mallory"
            with self.assertRaisesRegex(ValueError, "AAD"):
                PartyKeypair.restore_encrypted_backup(tampered, passphrase)

    def test_legacy_axis3_document_fails_loudly_unless_explicitly_migrated(self) -> None:
        legacy_doc = {
            "axis_map": "legacy_prose_axis3",
            "entry_id": "OLD-E3",
            "debit_account": "Harvest",
            "credit_account": "Siloam",
            "3. forgiveness": "owed",
            "4. amount": 10,
            "index. posted_at": "2026-10-30T12:00:00Z",
            "provenance": "GENESIS",
            "author": "Harvest",
            "reason": "legacy crate loan",
            "consent": ["Harvest", "Siloam"],
            "definition_version": "v1",
            "11. receipt": "deadbeef" * 8,
        }
        with self.assertRaisesRegex(LegacyAxisAliasError, "Axis 11 = forgiveness"):
            resolve_entry_document(legacy_doc, allow_legacy_axis3_migration=False)

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            entry, notices = EntryV2.from_document(
                legacy_doc, allow_legacy_axis3_migration=True
            )
            self.assertTrue(any(isinstance(w.message, LegacyAxisAliasWarning) for w in caught))
            self.assertTrue(len(notices) == 1)
            self.assertEqual(entry.forgiveness, "owed")
            self.assertEqual(entry.amount_minor, 10)
            self.assertEqual(entry.posted_at, "2026-10-30T12:00:00Z")


if __name__ == "__main__":
    unittest.main(verbosity=2)
