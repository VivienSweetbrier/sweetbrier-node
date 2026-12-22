#!/usr/bin/env python3
"""
Sweetbrier Post-Quantum Eleven-Entry Bookkeeping (`pq_ledger_v2.py`).

Attestation: probabilistic_structural (Box Verified under Sweetbrier Master DAG)

Upgrades `ledger_v2.py` (`BookV2`) and `nf11_francotrope.py` to Post-Quantum Infrastructure
WITHOUT mutating a single line of `ledger_v2.py` (Node 2 Reversibility & Zero Breaking Change):

  1. Axis 9 Pinned Algorithm Versioning (`A = A` Cryptographic Agility):
       - Historical entries pinned to `classical-ed25519-v2` (or legacy dictionaries
         without a `crypto_suite` key) replay under `Ed25519` cleanly forever.
       - New entries pinned to an Axis 9 dictionary declaring
         `"crypto_suite": "hybrid-ed25519-slhdsa-sha2-128f-v1"` MUST carry valid
         signatures under BOTH:
           (a) Classical `Ed25519` (RFC 8032, 64 bytes), AND
           (b) Post-Quantum Stateless Hash-Based `SLH-DSA-SHA2-128f` (NIST FIPS 205,
               17,088 bytes, relying strictly on SHA-256 preimage/second-preimage security).
       - Downgrade or signature-stripping attacks (presenting only Ed25519 on a
         post-quantum Axis 9 definition_version) are deterministically refused.

  2. Clean Append-Only Post-Quantum Key Rotation / Binding (`PQKeyBinding`):
       - Existing `BookV2` parties bind a 32-byte `SLH-DSA-SHA2-128f` public key to their
         existing `party_id` via a dual-signed `PQKeyBinding` certificate stored in an
         append-only SQLite table (`pq_party_bindings` with `BEFORE UPDATE/DELETE` triggers).
       - Zero historical entries are altered or re-keyed in place.

  3. Party-Held Encrypted Post-Quantum Backup Ritual (`Scrypt + AES-256-GCM`):
       - Encrypts the 80-byte hybrid seed (`32B Ed25519 || 48B SLH-DSA-SHA2-128f`) locally
         with mandatory round-trip self-verification before writing (`BookV2` holds 0 private keys).
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sqlite3
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple, Union

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

import ledger_v2 as lv2
from ledger_v2 import (
    GENESIS_CHAIN_HASH,
    KEY_LOSS_DOCTRINE,
    EntryV2,
    PartyKeypair,
    Rejected,
    VerificationReport,
    _canonical_json_dumps,
    _now_utc_iso,
    _require_non_empty_str,
    _sha256_hex,
    verify_ed25519_receipt_signature,
)
import pq_slh_dsa_fips205 as slh

PQ_SCHEMA_VERSION = "sweetbrier.11d.pq.v1"
PQ_BACKUP_SCHEMA_VERSION = "sweetbrier.keybackup.pq.v1"

SUITE_CLASSICAL_ED25519 = "classical-ed25519-v2"
SUITE_HYBRID_PQ_V1 = "hybrid-ed25519-slhdsa-sha2-128f-v1"
SUPPORTED_CRYPTO_SUITES = (SUITE_CLASSICAL_ED25519, SUITE_HYBRID_PQ_V1)

PQ_RECEIPT_CTX = b"SWEETBRIER_11D_PQ_V1"
PQ_BINDING_CTX = b"SWEETBRIER_11D_PQ_BIND_V1"
ED25519_BINDING_DOMAIN = b"SWEETBRIER_PQ_BIND_V1|"


def verify_slh_dsa_receipt_signature(
    slh_public_key_hex: str, receipt_sha256: str, pq_signature_hex: str
) -> bool:
    """Verify detached NIST FIPS 205 `SLH-DSA-SHA2-128f` signature over `receipt_sha256`."""
    try:
        pk_bytes = bytes.fromhex(slh_public_key_hex)
        sig_bytes = bytes.fromhex(pq_signature_hex)
        if len(pk_bytes) != slh.PK_BYTES or len(sig_bytes) != slh.SIG_BYTES:
            return False
        if not isinstance(receipt_sha256, str) or len(receipt_sha256) != 64:
            return False
        bytes.fromhex(receipt_sha256)
        return slh.slh_verify(
            receipt_sha256.encode("ascii"), sig_bytes, pk_bytes, ctx_bytes=PQ_RECEIPT_CTX
        )
    except ValueError:
        return False


@dataclass(frozen=True, slots=True)
class HybridPartyKeypair:
    """
    Party-held local Hybrid Classical + Post-Quantum keypair:
      - Classical: `Ed25519` (32B seed, 32B public key)
      - Post-Quantum: `SLH-DSA-SHA2-128f` (NIST FIPS 205, 48B seed, 32B public key)

    Never passed into or stored inside `PostQuantumBook`.
    """

    party_id: str
    classical: PartyKeypair
    _pq_seed_48: bytes = field(repr=False)
    pq_keypair: slh.SlhDsaKeypair = field(repr=False)

    @classmethod
    def generate(
        cls,
        party_id: str,
        *,
        ed25519_keypair: Optional[PartyKeypair] = None,
        pq_seed_48: Optional[bytes] = None,
    ) -> "HybridPartyKeypair":
        pid = _require_non_empty_str(party_id, "party_id")
        ed_kp = ed25519_keypair if ed25519_keypair is not None else PartyKeypair.generate(pid)
        if ed_kp.party_id != pid:
            raise ValueError("ed25519_keypair.party_id does not match party_id")
        seed48 = bytes(pq_seed_48) if pq_seed_48 is not None else os.urandom(48)
        if len(seed48) != 48:
            raise ValueError("pq_seed_48 must be 48 bytes")
        pq_kp = slh.SlhDsaKeypair.generate(seed48)
        return cls(party_id=pid, classical=ed_kp, _pq_seed_48=seed48, pq_keypair=pq_kp)

    @property
    def ed25519_public_key_hex(self) -> str:
        return self.classical.public_key_hex

    @property
    def slh_dsa_public_key_hex(self) -> str:
        return self.pq_keypair.public_key_hex

    def sign_ed25519_receipt_hex(self, receipt_sha256: str) -> str:
        return self.classical.sign_receipt_hex(receipt_sha256)

    def sign_pq_receipt_hex(self, receipt_sha256: str) -> str:
        if not isinstance(receipt_sha256, str) or len(receipt_sha256) != 64:
            raise ValueError("receipt_sha256 must be a 64-char SHA-256 hex digest")
        bytes.fromhex(receipt_sha256)
        sig = self.pq_keypair.sign(
            receipt_sha256.encode("ascii"), ctx_bytes=PQ_RECEIPT_CTX, deterministic=True
        )
        return sig.hex()

    def create_key_binding(self, bound_at: Optional[str] = None) -> "PQKeyBinding":
        """Create a dual-signed (`Ed25519` + `SLH-DSA-SHA2-128f`) binding certificate."""
        ts = bound_at or _now_utc_iso()
        unsigned = PQKeyBinding(
            party_id=self.party_id,
            ed25519_public_key_hex=self.ed25519_public_key_hex,
            slh_dsa_public_key_hex=self.slh_dsa_public_key_hex,
            pq_algorithm=slh.ALG_NAME,
            bound_at=ts,
            ed25519_sig_hex="00" * 64,
            slh_dsa_sig_hex="00" * slh.SIG_BYTES,
        )
        digest = unsigned.binding_digest_sha256()
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        ed_priv = Ed25519PrivateKey.from_private_bytes(self.classical._seed_bytes)
        ed_sig = ed_priv.sign(ED25519_BINDING_DOMAIN + digest.encode("ascii")).hex()
        pq_sig = self.pq_keypair.sign(
            digest.encode("ascii"), ctx_bytes=PQ_BINDING_CTX, deterministic=True
        ).hex()
        return replace(unsigned, ed25519_sig_hex=ed_sig, slh_dsa_sig_hex=pq_sig)

    def export_encrypted_pq_backup(
        self, passphrase: str, out_path: Optional[Union[str, Path]] = None
    ) -> Dict[str, Any]:
        """Encrypt both classical (32B) and FIPS 205 post-quantum (48B) seeds locally."""
        if not isinstance(passphrase, str) or len(passphrase.strip()) < 12:
            raise ValueError("Backup passphrase must be at least 12 non-whitespace characters")
        salt = os.urandom(16)
        nonce = os.urandom(12)
        n_cost, r_cost, p_cost = 2**14, 8, 1
        kek = Scrypt(salt=salt, length=32, n=n_cost, r=r_cost, p=p_cost).derive(
            passphrase.encode("utf-8")
        )
        aad_obj = {
            "schema": PQ_BACKUP_SCHEMA_VERSION,
            "party_id": self.party_id,
            "ed25519_public_key_hex": self.ed25519_public_key_hex,
            "slh_dsa_public_key_hex": self.slh_dsa_public_key_hex,
            "pq_algorithm": slh.ALG_NAME,
            "doctrine": KEY_LOSS_DOCTRINE,
        }
        aad_json = _canonical_json_dumps(aad_obj)
        combined_seed_80 = self.classical._seed_bytes + self._pq_seed_48
        ciphertext = AESGCM(kek).encrypt(nonce, combined_seed_80, aad_json.encode("utf-8"))

        bundle: Dict[str, Any] = {
            "schema": PQ_BACKUP_SCHEMA_VERSION,
            "algorithm": "Scrypt-AES256-GCM+Ed25519+SLH-DSA-SHA2-128f",
            "kdf_params": {"n": n_cost, "r": r_cost, "p": p_cost, "length": 32},
            "party_id": self.party_id,
            "ed25519_public_key_hex": self.ed25519_public_key_hex,
            "slh_dsa_public_key_hex": self.slh_dsa_public_key_hex,
            "pq_algorithm": slh.ALG_NAME,
            "salt_b64": base64.b64encode(salt).decode("ascii"),
            "nonce_b64": base64.b64encode(nonce).decode("ascii"),
            "ciphertext_b64": base64.b64encode(ciphertext).decode("ascii"),
            "aad_json": aad_json,
            "doctrine": KEY_LOSS_DOCTRINE,
            "created_at": _now_utc_iso(),
        }

        # Mandatory trial restore + signature verification gate
        restored = self.restore_encrypted_pq_backup(bundle, passphrase)
        if restored.slh_dsa_public_key_hex != self.slh_dsa_public_key_hex:
            raise RuntimeError("PQ backup self-verification mismatch")

        if out_path is not None:
            p = Path(out_path)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(bundle, indent=2), encoding="utf-8")
        return bundle

    @classmethod
    def restore_encrypted_pq_backup(
        cls, bundle_or_path: Union[Mapping[str, Any], str, Path], passphrase: str
    ) -> "HybridPartyKeypair":
        if isinstance(bundle_or_path, (str, Path)) and not str(bundle_or_path).lstrip().startswith("{"):
            bundle = json.loads(Path(bundle_or_path).read_text(encoding="utf-8"))
        elif isinstance(bundle_or_path, str):
            bundle = json.loads(bundle_or_path)
        else:
            bundle = dict(bundle_or_path)

        if bundle.get("schema") != PQ_BACKUP_SCHEMA_VERSION:
            raise ValueError(f"Unsupported PQ backup schema: {bundle.get('schema')!r}")

        expected_aad = _canonical_json_dumps(
            {
                "schema": PQ_BACKUP_SCHEMA_VERSION,
                "party_id": bundle["party_id"],
                "ed25519_public_key_hex": bundle["ed25519_public_key_hex"],
                "slh_dsa_public_key_hex": bundle["slh_dsa_public_key_hex"],
                "pq_algorithm": bundle["pq_algorithm"],
                "doctrine": bundle["doctrine"],
            }
        )
        if bundle.get("aad_json") != expected_aad:
            raise ValueError("Tampered PQ backup metadata (AAD mismatch)")

        params = bundle["kdf_params"]
        kek = Scrypt(
            salt=base64.b64decode(bundle["salt_b64"]),
            length=int(params["length"]),
            n=int(params["n"]),
            r=int(params["r"]),
            p=int(params["p"]),
        ).derive(passphrase.encode("utf-8"))
        try:
            seed80 = AESGCM(kek).decrypt(
                base64.b64decode(bundle["nonce_b64"]),
                base64.b64decode(bundle["ciphertext_b64"]),
                bundle["aad_json"].encode("utf-8"),
            )
        except InvalidTag as exc:
            raise ValueError("PQ backup decryption failed (wrong passphrase or tampered ciphertext)") from exc

        if len(seed80) != 80:
            raise ValueError("Corrupted PQ seed payload length")
        ed_kp = PartyKeypair(
            party_id=bundle["party_id"],
            _seed_bytes=seed80[:32],
            public_key_hex=bundle["ed25519_public_key_hex"],
        )
        restored = cls.generate(
            bundle["party_id"], ed25519_keypair=ed_kp, pq_seed_48=seed80[32:80]
        )
        if restored.slh_dsa_public_key_hex != bundle["slh_dsa_public_key_hex"]:
            raise ValueError("Restored SLH-DSA public key does not match backup header")
        return restored


@dataclass(frozen=True, slots=True)
class PQKeyBinding:
    """
    Append-only dual-signed certificate binding a party's classical `Ed25519` identity
    to its post-quantum `SLH-DSA-SHA2-128f` public key.
    """

    party_id: str
    ed25519_public_key_hex: str
    slh_dsa_public_key_hex: str
    pq_algorithm: str
    bound_at: str
    ed25519_sig_hex: str
    slh_dsa_sig_hex: str

    def payload_dict(self) -> Dict[str, str]:
        return {
            "schema": "sweetbrier.pq.binding.v1",
            "party_id": self.party_id,
            "ed25519_public_key_hex": self.ed25519_public_key_hex.lower(),
            "slh_dsa_public_key_hex": self.slh_dsa_public_key_hex.lower(),
            "pq_algorithm": self.pq_algorithm,
            "bound_at": self.bound_at,
        }

    def binding_digest_sha256(self) -> str:
        return _sha256_hex(_canonical_json_dumps(self.payload_dict()))

    def verify_dual_signatures(self) -> bool:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

        if self.pq_algorithm != slh.ALG_NAME:
            return False
        digest = self.binding_digest_sha256()
        try:
            ed_pub = bytes.fromhex(self.ed25519_public_key_hex)
            ed_sig = bytes.fromhex(self.ed25519_sig_hex)
            pq_pub = bytes.fromhex(self.slh_dsa_public_key_hex)
            pq_sig = bytes.fromhex(self.slh_dsa_sig_hex)
            if len(ed_pub) != 32 or len(ed_sig) != 64:
                return False
            if len(pq_pub) != slh.PK_BYTES or len(pq_sig) != slh.SIG_BYTES:
                return False
            Ed25519PublicKey.from_public_bytes(ed_pub).verify(
                ed_sig, ED25519_BINDING_DOMAIN + digest.encode("ascii")
            )
        except (ValueError, InvalidSignature):
            return False

        return slh.slh_verify(
            digest.encode("ascii"), pq_sig, pq_pub, ctx_bytes=PQ_BINDING_CTX
        )


@dataclass(frozen=True, slots=True)
class PostQuantumEntry:
    """
    Immutable wrapper pairing a canonical `EntryV2` with detached NIST FIPS 205
    `SLH-DSA-SHA2-128f` signatures (`pq_signatures`).
    """

    entry: EntryV2
    pq_signatures: Tuple[Tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.entry, EntryV2):
            raise Rejected("PostQuantumEntry.entry must be an EntryV2 instance")
        raw = dict(self.pq_signatures) if isinstance(self.pq_signatures, Mapping) else self.pq_signatures
        cleaned: Dict[str, str] = {}
        for k, v in raw:
            pk = _require_non_empty_str(k, "pq_signatures party_id")
            sv = _require_non_empty_str(v, f"pq_signatures[{pk}]").lower()
            cleaned[pk] = sv
        object.__setattr__(self, "pq_signatures", tuple(sorted(cleaned.items())))

    def pq_signatures_dict(self) -> Dict[str, str]:
        return dict(self.pq_signatures)

    def with_hybrid_signature(self, hybrid_kp: HybridPartyKeypair) -> "PostQuantumEntry":
        """Sign `entry.receipt()` with BOTH `Ed25519` and `SLH-DSA-SHA2-128f`."""
        receipt_hex = self.entry.receipt()
        updated_entry = self.entry.with_signature(hybrid_kp.classical)
        pq_sigs = self.pq_signatures_dict()
        pq_sigs[hybrid_kp.party_id] = hybrid_kp.sign_pq_receipt_hex(receipt_hex)
        return PostQuantumEntry(entry=updated_entry, pq_signatures=tuple(sorted(pq_sigs.items())))


@dataclass(frozen=True, slots=True)
class PQVerificationReport:
    ok: bool
    base_report: VerificationReport
    pq_entries_verified: int
    classical_entries_verified: int
    head_pq_seal_hash: str
    errors: Tuple[str, ...] = ()


class PostQuantumBook(lv2.BookV2):
    """
    Append-only Eleven-Entry Book with Axis 9 Cryptographic Agility & Hybrid
    `Ed25519` + `NIST FIPS 205 SLH-DSA-SHA2-128f` Post-Quantum Enforcement.
    """

    def __init__(
        self,
        db_path: Union[str, Path] = ":memory:",
        tenant_id: str = "default",
    ) -> None:
        super().__init__(db_path=db_path, tenant_id=tenant_id)
        self._init_pq_tables()

    def _init_pq_tables(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            cur.executescript(
                """
                CREATE TABLE IF NOT EXISTS pq_party_bindings (
                    tenant_id TEXT NOT NULL,
                    party_id TEXT NOT NULL,
                    ed25519_public_key_hex TEXT NOT NULL,
                    slh_dsa_public_key_hex TEXT NOT NULL,
                    pq_algorithm TEXT NOT NULL,
                    bound_at TEXT NOT NULL,
                    binding_digest_sha256 TEXT NOT NULL,
                    ed25519_sig_hex TEXT NOT NULL,
                    slh_dsa_sig_hex TEXT NOT NULL,
                    PRIMARY KEY (tenant_id, party_id)
                );

                CREATE TABLE IF NOT EXISTS pq_entry_seals (
                    tenant_id TEXT NOT NULL,
                    seq_no INTEGER NOT NULL,
                    entry_id TEXT NOT NULL,
                    crypto_suite TEXT NOT NULL,
                    pq_signatures_json TEXT NOT NULL,
                    pq_sigs_sha256 TEXT NOT NULL,
                    prev_pq_seal_hash TEXT NOT NULL,
                    pq_seal_hash TEXT NOT NULL,
                    PRIMARY KEY (tenant_id, seq_no),
                    UNIQUE (tenant_id, entry_id)
                );

                CREATE TRIGGER IF NOT EXISTS pq_bindings_no_update
                BEFORE UPDATE ON pq_party_bindings
                BEGIN
                    SELECT RAISE(ABORT, 'append-only pq_party_bindings: UPDATE forbidden');
                END;

                CREATE TRIGGER IF NOT EXISTS pq_bindings_no_delete
                BEFORE DELETE ON pq_party_bindings
                BEGIN
                    SELECT RAISE(ABORT, 'append-only pq_party_bindings: DELETE forbidden');
                END;

                CREATE TRIGGER IF NOT EXISTS pq_seals_no_update
                BEFORE UPDATE ON pq_entry_seals
                BEGIN
                    SELECT RAISE(ABORT, 'append-only pq_entry_seals: UPDATE forbidden');
                END;

                CREATE TRIGGER IF NOT EXISTS pq_seals_no_delete
                BEFORE DELETE ON pq_entry_seals
                BEGIN
                    SELECT RAISE(ABORT, 'append-only pq_entry_seals: DELETE forbidden');
                END;
                """
            )

    def register_pq_binding(self, binding: PQKeyBinding) -> Dict[str, Any]:
        """
        Verify and append a dual-signed post-quantum key binding for an existing party.
        Historical classical entries by that party remain untouched and valid.
        """
        if not isinstance(binding, PQKeyBinding):
            raise Rejected("Expected a PQKeyBinding instance")
        if not binding.verify_dual_signatures():
            raise Rejected(
                f"PQKeyBinding dual-signature verification failed for party '{binding.party_id}'"
            )
        with self._lock:
            self._begin_immediate()
            try:
                cur = self._conn.cursor()
                p_row = cur.execute(
                    "SELECT public_key_hex FROM parties WHERE tenant_id=? AND party_id=?",
                    (self.tenant_id, binding.party_id),
                ).fetchone()
                if p_row is None:
                    raise Rejected(
                        f"Cannot bind PQ key for unregistered classical party '{binding.party_id}'"
                    )
                if p_row["public_key_hex"] != binding.ed25519_public_key_hex.lower():
                    raise Rejected(
                        f"PQKeyBinding Ed25519 key mismatch against registered party '{binding.party_id}'"
                    )
                existing = cur.execute(
                    "SELECT slh_dsa_public_key_hex FROM pq_party_bindings WHERE tenant_id=? AND party_id=?",
                    (self.tenant_id, binding.party_id),
                ).fetchone()
                if existing is not None:
                    if existing["slh_dsa_public_key_hex"] != binding.slh_dsa_public_key_hex.lower():
                        raise Rejected(
                            f"Party '{binding.party_id}' already has a pinned SLH-DSA key; in-place overwrite forbidden"
                        )
                    self._conn.execute("COMMIT;")
                    return binding.payload_dict()

                cur.execute(
                    """
                    INSERT INTO pq_party_bindings(
                        tenant_id, party_id, ed25519_public_key_hex,
                        slh_dsa_public_key_hex, pq_algorithm, bound_at,
                        binding_digest_sha256, ed25519_sig_hex, slh_dsa_sig_hex
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        self.tenant_id,
                        binding.party_id,
                        binding.ed25519_public_key_hex.lower(),
                        binding.slh_dsa_public_key_hex.lower(),
                        binding.pq_algorithm,
                        binding.bound_at,
                        binding.binding_digest_sha256(),
                        binding.ed25519_sig_hex.lower(),
                        binding.slh_dsa_sig_hex.lower(),
                    ),
                )
                self._conn.execute("COMMIT;")
                return binding.payload_dict()
            except Exception:
                self._rollback_quietly()
                raise

    def register_hybrid_party_public(self, hybrid_kp: HybridPartyKeypair) -> Dict[str, Any]:
        """Register both classical `Ed25519` and dual-signed `SLH-DSA-SHA2-128f` public keys."""
        self.register_party_public(hybrid_kp.classical)
        return self.register_pq_binding(hybrid_kp.create_key_binding())

    def _resolve_definition_crypto_suite(self, cur: sqlite3.Cursor, version_id: str) -> str:
        row = cur.execute(
            "SELECT terms_json FROM definitions WHERE tenant_id=? AND version_id=?",
            (self.tenant_id, version_id),
        ).fetchone()
        if row is None:
            raise Rejected(
                f"Axis 9 definition_version '{version_id}' is not registered; unpinned meanings refused"
            )
        terms = json.loads(row["terms_json"])
        suite = terms.get("crypto_suite", SUITE_CLASSICAL_ED25519)
        if suite not in SUPPORTED_CRYPTO_SUITES:
            raise Rejected(
                f"Axis 9 definition_version '{version_id}' declares unsupported crypto_suite {suite!r}"
            )
        return suite

    @staticmethod
    def _compute_pq_seal_hash(
        prev_pq_seal: str, seq_no: int, base_chain_hash: str, crypto_suite: str, pq_sigs_sha: str
    ) -> str:
        return _sha256_hex(f"{prev_pq_seal}|{seq_no}|{base_chain_hash}|{crypto_suite}|{pq_sigs_sha}")

    def post(self, entry_or_pq: Union[EntryV2, PostQuantumEntry]) -> Dict[str, Any]:
        """
        Atomically validate and post either a legacy `EntryV2` (allowed ONLY if its
        Axis 9 `definition_version` pins `classical-ed25519-v2`) or a `PostQuantumEntry`
        carrying hybrid `Ed25519 + SLH-DSA-SHA2-128f` signatures.
        """
        if isinstance(entry_or_pq, PostQuantumEntry):
            pq_entry = entry_or_pq
        elif isinstance(entry_or_pq, EntryV2):
            pq_entry = PostQuantumEntry(entry=entry_or_pq, pq_signatures=())
        else:
            raise Rejected("Expected EntryV2 or PostQuantumEntry")

        e = pq_entry.entry
        pq_sigs = pq_entry.pq_signatures_dict()

        with self._lock:
            # First inspect Axis 9 suite & PQ signatures before committing base entry
            cur = self._conn.cursor()
            suite = self._resolve_definition_crypto_suite(cur, e.definition_version)

            if suite == SUITE_HYBRID_PQ_V1:
                deb_row = cur.execute(
                    "SELECT owner_party_id FROM accounts WHERE tenant_id=? AND account_id=?",
                    (self.tenant_id, e.debit_account),
                ).fetchone()
                cred_row = cur.execute(
                    "SELECT owner_party_id FROM accounts WHERE tenant_id=? AND account_id=?",
                    (self.tenant_id, e.credit_account),
                ).fetchone()
                if deb_row is None or cred_row is None:
                    raise Rejected(
                        f"Axes 1 & 2 unknown account: debit={e.debit_account!r}, credit={e.credit_account!r}"
                    )
                needed = {deb_row["owner_party_id"], cred_row["owner_party_id"]}
                required_signers = needed | set(e.consent) | {e.author}
                receipt_hex = e.receipt()

                for pid in sorted(required_signers):
                    b_row = cur.execute(
                        "SELECT slh_dsa_public_key_hex FROM pq_party_bindings WHERE tenant_id=? AND party_id=?",
                        (self.tenant_id, pid),
                    ).fetchone()
                    if b_row is None:
                        raise Rejected(
                            f"Axis 9 suite '{SUITE_HYBRID_PQ_V1}' requires PQKeyBinding for party '{pid}'"
                        )
                    sig_hex = pq_sigs.get(pid)
                    if not sig_hex:
                        raise Rejected(
                            f"Missing NIST FIPS 205 SLH-DSA-SHA2-128f signature for required party '{pid}' "
                            f"(downgrade / strip refused under '{e.definition_version}')"
                        )
                    if not verify_slh_dsa_receipt_signature(
                        b_row["slh_dsa_public_key_hex"], receipt_hex, sig_hex
                    ):
                        raise Rejected(
                            f"NIST FIPS 205 SLH-DSA-SHA2-128f signature verification failed for '{pid}'"
                        )
            elif pq_sigs:
                # Even on a classical definition, if optional PQ signatures are attached, verify them!
                receipt_hex = e.receipt()
                for pid, sig_hex in pq_sigs.items():
                    b_row = cur.execute(
                        "SELECT slh_dsa_public_key_hex FROM pq_party_bindings WHERE tenant_id=? AND party_id=?",
                        (self.tenant_id, pid),
                    ).fetchone()
                    if b_row is None or not verify_slh_dsa_receipt_signature(
                        b_row["slh_dsa_public_key_hex"], receipt_hex, sig_hex
                    ):
                        raise Rejected(f"Invalid optional SLH-DSA signature from '{pid}'")

            # Delegate all 11 classical axes + Ed25519 + obligation checks to BookV2.post()
            base_res = super().post(e)
            seq_no = int(base_res["seq_no"])
            base_chain_hash = str(base_res["chain_hash"])

            self._begin_immediate()
            try:
                cur2 = self._conn.cursor()
                prev_row = cur2.execute(
                    "SELECT pq_seal_hash FROM pq_entry_seals WHERE tenant_id=? AND seq_no=?",
                    (self.tenant_id, seq_no - 1),
                ).fetchone()
                if seq_no == 1:
                    prev_pq_seal = GENESIS_CHAIN_HASH
                elif prev_row is not None:
                    prev_pq_seal = prev_row["pq_seal_hash"]
                else:
                    # Seamless upgrade from a pre-existing BookV2 DB that had historical rows 1..seq_no-1
                    prev_chain_row = cur2.execute(
                        "SELECT chain_hash FROM entries WHERE tenant_id=? AND seq_no=?",
                        (self.tenant_id, seq_no - 1),
                    ).fetchone()
                    prev_pq_seal = prev_chain_row["chain_hash"]

                pq_sigs_json = _canonical_json_dumps(pq_sigs)
                pq_sigs_sha = _sha256_hex(pq_sigs_json)
                pq_seal = self._compute_pq_seal_hash(
                    prev_pq_seal, seq_no, base_chain_hash, suite, pq_sigs_sha
                )
                cur2.execute(
                    """
                    INSERT INTO pq_entry_seals(
                        tenant_id, seq_no, entry_id, crypto_suite,
                        pq_signatures_json, pq_sigs_sha256, prev_pq_seal_hash, pq_seal_hash
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        self.tenant_id,
                        seq_no,
                        e.entry_id,
                        suite,
                        pq_sigs_json,
                        pq_sigs_sha,
                        prev_pq_seal,
                        pq_seal,
                    ),
                )
                self._conn.execute("COMMIT;")
            except Exception:
                self._rollback_quietly()
                raise

            return {
                **base_res,
                "crypto_suite": suite,
                "pq_algorithm": slh.ALG_NAME if suite == SUITE_HYBRID_PQ_V1 else "none",
                "pq_seal_hash": pq_seal,
            }

    def verify_pq_book(self) -> PQVerificationReport:
        """
        Replay the entire book from `GENESIS`, verifying:
          1. All 11 canonical axes, obligations, hash chains & Ed25519 signatures (`verify_book()`),
          2. Every registered `PQKeyBinding` dual-signature certificate, and
          3. Every entry's Axis 9 cryptographic suite policy & NIST FIPS 205 `SLH-DSA-SHA2-128f` signatures.
        """
        base_rep = self.verify_book()
        errors: List[str] = list(base_rep.errors)
        pq_verified = 0
        classical_verified = 0
        head_pq_seal = GENESIS_CHAIN_HASH

        with self._lock:
            cur = self._conn.cursor()
            # 1. Audit all PQKeyBindings
            b_rows = cur.execute(
                "SELECT * FROM pq_party_bindings WHERE tenant_id=? ORDER BY party_id ASC",
                (self.tenant_id,),
            ).fetchall()
            bindings_map: Dict[str, str] = {}
            for br in b_rows:
                b_obj = PQKeyBinding(
                    party_id=br["party_id"],
                    ed25519_public_key_hex=br["ed25519_public_key_hex"],
                    slh_dsa_public_key_hex=br["slh_dsa_public_key_hex"],
                    pq_algorithm=br["pq_algorithm"],
                    bound_at=br["bound_at"],
                    ed25519_sig_hex=br["ed25519_sig_hex"],
                    slh_dsa_sig_hex=br["slh_dsa_sig_hex"],
                )
                if not b_obj.verify_dual_signatures():
                    errors.append(f"Corrupted PQKeyBinding dual signature for '{br['party_id']}'")
                bindings_map[br["party_id"]] = br["slh_dsa_public_key_hex"]

            # 2. Replay all entries & PQ seals
            e_rows = cur.execute(
                "SELECT * FROM entries WHERE tenant_id=? ORDER BY seq_no ASC",
                (self.tenant_id,),
            ).fetchall()

            for er in e_rows:
                seq = int(er["seq_no"])
                eid = er["entry_id"]
                payload = json.loads(er["canonical_json"])
                def_ver = payload["definition_version"]
                try:
                    suite = self._resolve_definition_crypto_suite(cur, def_ver)
                except Rejected as exc:
                    errors.append(f"seq {seq} ({eid}): {exc}")
                    continue

                seal_row = cur.execute(
                    "SELECT * FROM pq_entry_seals WHERE tenant_id=? AND seq_no=?",
                    (self.tenant_id, seq),
                ).fetchone()

                if seal_row is None:
                    # Pre-upgrade classical row in an upgraded DB
                    if suite == SUITE_HYBRID_PQ_V1:
                        errors.append(
                            f"seq {seq} ({eid}): missing pq_entry_seals row for hybrid PQ suite"
                        )
                    else:
                        classical_verified += 1
                        head_pq_seal = er["chain_hash"]
                    continue

                pq_sigs = json.loads(seal_row["pq_signatures_json"])
                exp_sigs_sha = _sha256_hex(_canonical_json_dumps(pq_sigs))
                exp_seal = self._compute_pq_seal_hash(
                    seal_row["prev_pq_seal_hash"],
                    seq,
                    er["chain_hash"],
                    seal_row["crypto_suite"],
                    exp_sigs_sha,
                )
                if seal_row["pq_seal_hash"] != exp_seal:
                    errors.append(f"seq {seq} ({eid}): pq_seal_hash mismatch")
                if seq > 1 and seal_row["prev_pq_seal_hash"] != head_pq_seal:
                    errors.append(f"seq {seq} ({eid}): broken prev_pq_seal_hash chain")
                head_pq_seal = seal_row["pq_seal_hash"]

                if suite == SUITE_HYBRID_PQ_V1:
                    deb_owner = cur.execute(
                        "SELECT owner_party_id FROM accounts WHERE tenant_id=? AND account_id=?",
                        (self.tenant_id, payload["debit_account"]),
                    ).fetchone()["owner_party_id"]
                    cred_owner = cur.execute(
                        "SELECT owner_party_id FROM accounts WHERE tenant_id=? AND account_id=?",
                        (self.tenant_id, payload["credit_account"]),
                    ).fetchone()["owner_party_id"]
                    req_signers = {deb_owner, cred_owner} | set(payload["consent"]) | {payload["author"]}
                    for pid in sorted(req_signers):
                        pq_pk = bindings_map.get(pid)
                        sig_hex = pq_sigs.get(pid)
                        if not pq_pk or not sig_hex:
                            errors.append(
                                f"seq {seq} ({eid}): missing SLH-DSA signature/binding for '{pid}'"
                            )
                        elif not verify_slh_dsa_receipt_signature(
                            pq_pk, er["receipt_sha256"], sig_hex
                        ):
                            errors.append(
                                f"seq {seq} ({eid}): invalid SLH-DSA-SHA2-128f signature from '{pid}'"
                            )
                    pq_verified += 1
                else:
                    classical_verified += 1

        return PQVerificationReport(
            ok=(base_rep.ok and len(errors) == 0),
            base_report=base_rep,
            pq_entries_verified=pq_verified,
            classical_entries_verified=classical_verified,
            head_pq_seal_hash=head_pq_seal,
            errors=tuple(errors),
        )
