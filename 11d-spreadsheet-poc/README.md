# Eleven-Entry Bookkeeping & Post-Quantum Migration Engine (`11d-spreadsheet-poc`)

A runnable, deterministic verification ledger whose entries only post when all **eleven canonical axes** verify cleanly — spanning the zero-dependency v1 proof of concept (`ledger.py`, `demo.py`), the production SQLite WAL + `Ed25519` engine (`ledger_v2.py`), *Norme Francotrope* delegation mandates (`nf11_francotrope.py`), and **zero-breaking-change Post-Quantum Cryptography (NIST FIPS 205 `SLH-DSA-SHA2-128f`)** (`pq_slh_dsa_fips205.py`, `pq_ledger_v2.py`).

Whitepaper: [`eleven-entry-bookkeeping-whitepaper.md`](eleven-entry-bookkeeping-whitepaper.md) ([PDF](eleven-entry-bookkeeping-whitepaper.pdf))

## Quickstart & Verification

```bash
# 1. Zero-dependency v1 proof of concept (honest entries + refused attack vectors)
python3 demo.py

# 2. Classifier -> 11D ledger demo (verdicts posted into the book; Axis 10 refusal)
python3 classifier_11d_demo.py

# 3. Production v2 + NF-11 + NIST FIPS 205 (SLH-DSA-SHA2-128f) adversarial & ACVP KAT test suite
pip install cryptography pytest
pytest tests -v
```

> **Note on dependencies & cryptographic scope:**
> - `pq_slh_dsa_fips205.py` is **100% Python standard library** (`hashlib`, `hmac`, `os`), passes official **NIST ACVP `SLH-DSA-keyGen-FIPS205` Known-Answer Tests** (`tgId=3, tcId=21`), and relies strictly on `SHA-256` hash security (no lattice or RSA/ECC assumptions).
> - `pq_slh_dsa_fips205.py` is explicitly engineered as a **pure-Python reference and verification implementation** (not constant-time C/Rust). For production high-value signing environments requiring local timing/cache side-channel hardening, swap the signing backend to a constant-time FIPS-205 module (e.g. `liboqs`) while keeping the Axis 9 envelope, downgrade refusal, and replay verifier intact.
> - `ledger_v2.py`, `nf11_francotrope.py`, and `pq_ledger_v2.py` use Python's `cryptography` library for party-held `Ed25519` keys and `Scrypt + AES-256-GCM` encrypted key backups (`BookV2` and `PostQuantumBook` hold **zero private keys**).

## Components

| File | Role |
| :--- | :--- |
| `ledger.py` & `demo.py` | v1 pure-stdlib proof of concept (keyed HMAC countersignatures, 8 attack vectors refused) |
| `classifier_11d_demo.py` | Classifier-to-11D ledger demonstration (verdicts posted into the book; BSA-R claim refused on Axis 10) |
| `ledger_v2.py` | Production SQLite WAL append-only ledger (`BEFORE UPDATE/DELETE` abort triggers, party-held `Ed25519`, `Scrypt + AES-256-GCM` backup ritual, canonical Axis 11 one-time obligation discharge) |
| `pq_slh_dsa_fips205.py` | Zero-dependency **NIST FIPS 205 `SLH-DSA-SHA2-128f`** stateless hash-based signatures (`32B` PK, `17,088B` sig, SHA-2 midstate caching) |
| `pq_ledger_v2.py` | Non-breaking PQ upgrade wrapping `ledger_v2.py`: **Axis 9 pinned crypto-suite versioning** (`classical-ed25519-v2` → `hybrid-ed25519-slhdsa-sha2-128f-v1`), append-only dual-signed `PQKeyBinding`, signature-stripping / downgrade refusal, mixed classical + PQ historical replay |
| `nf11_francotrope.py` | *Norme Francotrope* (`NF-11`): party-signed delegation chains (`Mandat`), monotonic capability attenuation, express forgiveness guards, and 4-standard accounting crosswalk (`OQLF` / `SYSCOHADA` / `NCECF-IGRF` / `PCG`) |
| `tests/` | `test_ledger_v2.py`, `test_nf11_francotrope.py`, `test_pq_ledger_v2.py` (adversarial + NIST ACVP KAT suite; optional `one-big-backend` X-Road test skips cleanly on standalone clones) |

## The Eleven Canonical Axes (`ledger_v2.py` & `pq_ledger_v2.py`)

1. **`debit_account`** — Registered account from which value or obligation leaves (`debit != credit`).
2. **`credit_account`** — Registered account at which value or obligation arrives.
3. **`amount` (`amount_minor` + `unit`)** — Strictly positive integer minor units (no floats, booleans, `NaN`, or sign flips).
4. **`posted_at`** — Timezone-aware UTC ISO-8601 timestamp.
5. **`provenance`** — Prior entry ID or `GENESIS`; must walk back acyclically to `GENESIS`.
6. **`author`** — Registered party who authored and posted the entry.
7. **`reason`** — Non-empty stated purpose, frozen at posting time.
8. **`consent`** — Bilateral counterparty consent verified via party-held `Ed25519` (and `SLH-DSA-SHA2-128f` under PQ Axis 9 suites) over `receipt_sha256`.
9. **`definition_version`** — Content-addressed terminology & cryptographic-suite registry (`A = A` lock); symmetric diffs flag added/removed/redefined terms and prevent PQ-to-classical downgrade attacks.
10. **`momentum` (`momentum_minor`)** — Ijiri's declared trajectory: projected size of the next movement along the provenance chain (sole exception: genuine Axis 11 forgiveness).
11. **`forgiveness`** — Closing standing (`owed`, `settled`, or `forgiven`) backed by an atomic one-time obligation discharge ledger (refuses counterfeit grace and repeatable forgiveness double-spends).

> *Schema lineage note:* Earlier Oct 2026 prose (`eleven-entry-bookkeeping-whitepaper.md` v1) listed forgiveness on Axis 3 (`"the third axis of bookkeeping is forgiveness"`). In `ledger_v2.py` and `pq_ledger_v2.py`, code and schema standardize on **Axis 11 = forgiveness** so existing serialized entries stay canonical and forgiveness closes the book; `LEGACY_PROSE_AXIS_ALIASES` resolves any legacy Axis-3 document loudly (`LegacyAxisAliasError`) instead of silently.

## The safety claim, stated precisely

This is bookkeeping as a deterministic safety tool. A two-column ledger can only catch arithmetic errors. An eleven-entry ledger deterministically refuses:

- movements on unknown accounts, wash transfers, floats, and non-positive amounts
- provenance that dangles or cycles instead of terminating at `GENESIS`
- movements lacking party-held asymmetric signatures from every touched counterparty
- entries posted under unregistered or drifted definitions, or stripped of PQ signatures on a PQ-pinned Axis 9 suite
- continuations that silently break a declared momentum trajectory
- counterfeit grace (forgiving what never stood as owed) or repeatable forgiveness replays under fresh entry IDs
- silent edits or out-of-band SQLite tampering (`BEFORE UPDATE/DELETE` triggers + hash-chain replay from `GENESIS`)

To post a lie, a poster must satisfy all eleven axes at once against counterparties holding the same cryptographic receipt. At that point, the distinction between forging the book and keeping it honestly disappears.

## License

Copyright (C) 2026 Christopher Vivian Duguay.

This proof of concept is free software, licensed under the GNU Affero
General Public License v3.0 (AGPL-3.0). See the LICENSE file in this
directory for the full text. Network use is distribution: if you run a
modified version of this checker as a service, the AGPL asks you to
share your changes the same way.
