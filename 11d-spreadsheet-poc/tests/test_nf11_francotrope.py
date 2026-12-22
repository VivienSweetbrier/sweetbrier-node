"""
Hostile & Normative Test Suite for `nf11_francotrope.py` (Norme Francotrope NF-11:
OIF <-> Quebec 'Economic Schengen' Common Book, Chain of Delegation, and Four-Standard Crosswalk).
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ledger_v2 import EntryV2, PartyKeypair, Rejected
from nf11_francotrope import (
    NF11_DEFINITION_VERSION,
    DelegationMandate,
    FrancotropeBook,
    FrancotropeEntry,
    build_dakar_quebec_reference_corridor,
)


def _setup_corridor_book():
    book = FrancotropeBook(db_path=":memory:", tenant_id="test-oif-qc")
    kp_dakar = PartyKeypair.generate("dakar_principal")
    kp_broker = PartyKeypair.generate("dakar_broker")
    kp_bot = PartyKeypair.generate("dakar_erp_bot")
    kp_quebec = PartyKeypair.generate("quebec_importer")

    for kp in (kp_dakar, kp_broker, kp_bot, kp_quebec):
        book.register_party_public(kp)

    book.register_account("acct_dakar_411", "dakar_principal")
    book.register_account("acct_quebec_2620", "quebec_importer")
    return book, kp_dakar, kp_broker, kp_bot, kp_quebec


def test_dakar_quebec_reference_corridor_and_schengen_passport():
    book, passport = build_dakar_quebec_reference_corridor()
    try:
        assert passport["quebec_schengen_admission_eligible"] is True
        assert all(passport["quebec_green_lane_gates"].values())
        assert passport["guard_rogue_software_forgiveness_blocked"] is True
        assert passport["verification"]["ok"] is True
        assert passport["verification"]["entry_count"] == 3
        ob = passport["obligations"]["DKR-QC-2026-001"]
        assert ob["principal_minor"] == 8_400_000
        assert ob["discharged_minor"] == 8_400_000
        assert ob["status"] == "FORGIVEN"

        csv_text = book.export_dual_journal_csv()
        assert "IGRF 1060" in csv_text
        assert "411 Clients" in csv_text
        assert "MANDAT-DKR-2026-01->MANDAT-DKR-2026-01-ERP" in csv_text
    finally:
        book.close()


def test_submandate_escalation_attacks_refused():
    book, kp_dakar, kp_broker, kp_bot, _ = _setup_corridor_book()
    try:
        root = DelegationMandate(
            mandate_id="M-ROOT",
            mandant_party_id="dakar_principal",
            mandataire_party_id="dakar_broker",
            allowed_accounts=("acct_dakar_411",),
            max_amount_minor=5_000_000,
            unit="CAD_CENTS",
            allowed_definition_versions=(NF11_DEFINITION_VERSION,),
            issued_at="2026-11-01T00:00:00Z",
            expires_at="2027-01-31T23:59:59Z",
            purpose_fr="Mandat maritime racine",
            allow_forgiveness=False,
        ).with_mandant_signature(kp_dakar)
        book.register_mandate(root)

        # 1. Ceiling escalation (6M > 5M)
        bad_ceil = DelegationMandate(
            mandate_id="M-SUB-CEIL",
            mandant_party_id="dakar_broker",
            mandataire_party_id="dakar_erp_bot",
            allowed_accounts=("acct_dakar_411",),
            max_amount_minor=6_000_000,
            unit="CAD_CENTS",
            allowed_definition_versions=(NF11_DEFINITION_VERSION,),
            issued_at="2026-11-02T00:00:00Z",
            expires_at="2027-01-15T23:59:59Z",
            purpose_fr="Escalade plafond illégale",
            parent_mandate_id="M-ROOT",
        ).with_mandant_signature(kp_broker)
        with pytest.raises(Rejected, match="ceiling escalation"):
            book.register_mandate(bad_ceil)

        # 2. Expiry escalation (outliving parent)
        bad_exp = DelegationMandate(
            mandate_id="M-SUB-EXP",
            mandant_party_id="dakar_broker",
            mandataire_party_id="dakar_erp_bot",
            allowed_accounts=("acct_dakar_411",),
            max_amount_minor=2_000_000,
            unit="CAD_CENTS",
            allowed_definition_versions=(NF11_DEFINITION_VERSION,),
            issued_at="2026-11-02T00:00:00Z",
            expires_at="2027-06-01T00:00:00Z",
            purpose_fr="Escalade échéance illégale",
            parent_mandate_id="M-ROOT",
        ).with_mandant_signature(kp_broker)
        with pytest.raises(Rejected, match="expiry escalation"):
            book.register_mandate(bad_exp)

        # 3. Forgiveness escalation (granting remise de dette when parent lacked it)
        bad_forgive = DelegationMandate(
            mandate_id="M-SUB-FORGIVE",
            mandant_party_id="dakar_broker",
            mandataire_party_id="dakar_erp_bot",
            allowed_accounts=("acct_dakar_411",),
            max_amount_minor=2_000_000,
            unit="CAD_CENTS",
            allowed_definition_versions=(NF11_DEFINITION_VERSION,),
            issued_at="2026-11-02T00:00:00Z",
            expires_at="2027-01-15T23:59:59Z",
            purpose_fr="Escalade remise de dette illégale",
            allow_forgiveness=True,
            parent_mandate_id="M-ROOT",
        ).with_mandant_signature(kp_broker)
        with pytest.raises(Rejected, match="forgiveness escalation"):
            book.register_mandate(bad_forgive)
    finally:
        book.close()


def test_temporal_revocation_preserves_prior_entries_and_blocks_later_entries():
    book, kp_dakar, kp_broker, _, kp_quebec = _setup_corridor_book()
    try:
        m = DelegationMandate(
            mandate_id="M-BROKER-01",
            mandant_party_id="dakar_principal",
            mandataire_party_id="dakar_broker",
            allowed_accounts=("acct_dakar_411",),
            max_amount_minor=5_000_000,
            unit="CAD_CENTS",
            allowed_definition_versions=(NF11_DEFINITION_VERSION,),
            issued_at="2026-11-01T00:00:00Z",
            expires_at="2027-01-31T23:59:59Z",
            purpose_fr="Mandat courtier",
        ).with_mandant_signature(kp_dakar)
        book.register_mandate(m)

        # Valid morning trade at 09:00Z
        e_morning = (
            EntryV2(
                entry_id="TX-MORNING",
                debit_account="acct_dakar_411",
                credit_account="acct_quebec_2620",
                amount_minor=2_000_000,
                unit="CAD_CENTS",
                posted_at="2026-11-18T09:00:00Z",
                provenance="GENESIS",
                author="dakar_broker",
                reason="Facture matinale valide avant révocation",
                consent=("dakar_principal", "quebec_importer"),
                definition_version=NF11_DEFINITION_VERSION,
                forgiveness="owed",
            )
            .with_signature(kp_broker)
            .with_signature(kp_quebec)
        )
        book.post_francotrope(
            FrancotropeEntry(
                entry=e_morning,
                delegation_chains=(("dakar_principal", ("M-BROKER-01",)),),
            )
        )

        # Principal revokes broker at 12:00Z
        book.revoke_mandate(
            mandate_id="M-BROKER-01",
            revoking_keypair=kp_dakar,
            revoked_at_utc="2026-11-18T12:00:00Z",
            reason_fr="Fin de contrat de courtage à midi",
        )

        # Broker tries to post at 12:05Z -> REFUSED
        e_afternoon = (
            EntryV2(
                entry_id="TX-AFTERNOON-ILLEGAL",
                debit_account="acct_dakar_411",
                credit_account="acct_quebec_2620",
                amount_minor=1_000_000,
                unit="CAD_CENTS",
                posted_at="2026-11-18T12:05:00Z",
                provenance="GENESIS",
                author="dakar_broker",
                reason="Tentative post-révocation",
                consent=("dakar_principal", "quebec_importer"),
                definition_version=NF11_DEFINITION_VERSION,
                forgiveness="owed",
            )
            .with_signature(kp_broker)
            .with_signature(kp_quebec)
        )
        with pytest.raises(Rejected, match="revoked at"):
            book.post_francotrope(
                FrancotropeEntry(
                    entry=e_afternoon,
                    delegation_chains=(("dakar_principal", ("M-BROKER-01",)),),
                )
            )

        # Morning entry MUST still verify cleanly on full GENESIS replay!
        rep = book.verify_francotrope_book()
        assert rep.ok is True
        assert rep.entry_count == 1
    finally:
        book.close()


def test_express_forgiveness_mandate_and_non_owner_root_mandate_block():
    book, kp_dakar, kp_broker, _, kp_quebec = _setup_corridor_book()
    try:
        # Broker tries to issue a root mandate over Dakar's account -> REFUSED
        fake_root = DelegationMandate(
            mandate_id="M-FAKE-ROOT",
            mandant_party_id="dakar_broker",
            mandataire_party_id="quebec_importer",
            allowed_accounts=("acct_dakar_411",),
            max_amount_minor=1_000,
            unit="CAD_CENTS",
            allowed_definition_versions=(NF11_DEFINITION_VERSION,),
            issued_at="2026-11-01T00:00:00Z",
            expires_at="2026-12-01T00:00:00Z",
            purpose_fr="Usurpation de compte",
        ).with_mandant_signature(kp_broker)
        with pytest.raises(Rejected, match="does not own account"):
            book.register_mandate(fake_root)

        # Express special power of attorney (`allow_forgiveness=True`) allows authorized mediation
        express_m = DelegationMandate(
            mandate_id="M-EXPRESS-REMISE",
            mandant_party_id="dakar_principal",
            mandataire_party_id="dakar_broker",
            allowed_accounts=("acct_dakar_411",),
            max_amount_minor=500_000,
            unit="CAD_CENTS",
            allowed_definition_versions=(NF11_DEFINITION_VERSION,),
            issued_at="2026-11-01T00:00:00Z",
            expires_at="2026-12-31T00:00:00Z",
            purpose_fr="Procuration spéciale avec pouvoir exprès de transaction et remise (CCQ art. 2138)",
            allow_forgiveness=True,
        ).with_mandant_signature(kp_dakar)
        book.register_mandate(express_m)

        e_owed = (
            EntryV2(
                entry_id="OB-100",
                debit_account="acct_dakar_411",
                credit_account="acct_quebec_2620",
                amount_minor=300_000,
                unit="CAD_CENTS",
                posted_at="2026-11-18T10:00:00Z",
                provenance="GENESIS",
                author="dakar_principal",
                reason="Créance initiale",
                consent=("dakar_principal", "quebec_importer"),
                definition_version=NF11_DEFINITION_VERSION,
                forgiveness="owed",
            )
            .with_signature(kp_dakar)
            .with_signature(kp_quebec)
        )
        book.post_francotrope(FrancotropeEntry(entry=e_owed))

        e_forgive = (
            book.prepare_forgiveness_draft(
                obligation_id="OB-100",
                author="dakar_broker",
                reason="Remise amiable signée en vertu de procuration spéciale M-EXPRESS-REMISE",
                posted_at="2026-11-18T11:00:00Z",
                definition_version=NF11_DEFINITION_VERSION,
                entry_id="OB-100-REMISE",
            )
            .with_signature(kp_broker)
            .with_signature(kp_quebec)
        )
        book.post_francotrope(
            FrancotropeEntry(
                entry=e_forgive,
                crosswalk_code="remise_de_dette_commerciale",
                delegation_chains=(("dakar_principal", ("M-EXPRESS-REMISE",)),),
            )
        )

        # Replay forgiveness a second time -> REFUSED (`already FORGIVEN`)
        with pytest.raises(Rejected, match="already FORGIVEN"):
            book.prepare_forgiveness_draft(
                obligation_id="OB-100",
                author="dakar_principal",
                reason="Double remise interdite",
                posted_at="2026-11-18T11:30:00Z",
                definition_version=NF11_DEFINITION_VERSION,
            )

        # Verify SQLite append-only trigger blocks direct SQL tampering on `mandats`
        with pytest.raises(sqlite3.IntegrityError, match="append-only mandats"):
            book._conn.execute("DELETE FROM mandats WHERE mandate_id='M-EXPRESS-REMISE'")
    finally:
        book.close()
