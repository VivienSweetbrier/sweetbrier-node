#!/usr/bin/env python3
"""
Adversarial & NIST Known-Answer Test Suite for Sweetbrier Post-Quantum Infrastructure:
  - `pq_slh_dsa_fips205.py` (NIST FIPS 205 `SLH-DSA-SHA2-128f` ACVP KAT + tamper checks)
  - `pq_ledger_v2.py` (Axis 9 crypto-agility, append-only rotation, downgrade & bit-flip rejection,
    Axis 11 forgiveness across classical -> PQ boundary, Scrypt-AES256-GCM PQ backup ritual)
  - `obb_pq_xroad.py` (Zero-secret Central Directory, RO-PUF + Ed25519 + SLH-DSA-SHA2-128f X-Road)
"""

from __future__ import annotations

import hashlib
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
POC_DIR = HERE.parent
OBB_DIR = POC_DIR.parent.parent / "one-big-backend"

for p in (str(POC_DIR), str(OBB_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import ledger_v2 as lv2
import pq_slh_dsa_fips205 as slh
from pq_ledger_v2 import (
    SUITE_HYBRID_PQ_V1,
    HybridPartyKeypair,
    PostQuantumBook,
    PostQuantumEntry,
)

try:
    from obb_pq_xroad import PostQuantumHsmSigningToken
    from obb_xroad_bridge import (
        FoodbankXRoadAdapter,
        RingOscillatorPuf,
        XRoadCentralDirectory,
        XRoadMemberId,
        XRoadSecurityError,
        XRoadSecurityServer,
        XRoadTsaAuthority,
    )
    _HAS_OBB_XROAD = True
except ImportError:
    _HAS_OBB_XROAD = False


class TestPostQuantumInfrastructure(unittest.TestCase):
    def test_01_nist_acvp_fips205_kat_and_tamper_guards(self) -> None:
        # Official NIST ACVP SLH-DSA-keyGen-FIPS205 test vector (tgId=3, tcId=21, SLH-DSA-SHA2-128f)
        sk_seed = bytes.fromhex("C42BCB3B5A6F331F5CCE899253C6D9E2")
        sk_prf = bytes.fromhex("9FF2B7EAD7A04BAB1794DB8CC659C3B4")
        pk_seed = bytes.fromhex("A868F1BD5DEBC12D4C9FAD66AABD0A94")
        expected_pk = "A868F1BD5DEBC12D4C9FAD66AABD0A94B546DF247BE4C457F3D467CDFCFABD39"

        sk, pk = slh.slh_keygen_internal(sk_seed, sk_prf, pk_seed)
        self.assertEqual(len(sk), 64)
        self.assertEqual(len(pk), 32)
        self.assertEqual(pk.hex().upper(), expected_pk)

        msg = b"Sweetbrier-CIRG-PostQuantum-Verification-2026"
        ctx = b"SWEETBRIER_TEST_CTX"
        sig = slh.slh_sign(msg, sk, ctx_bytes=ctx, deterministic=True)
        self.assertEqual(len(sig), 17088)
        self.assertTrue(slh.slh_verify(msg, sig, pk, ctx_bytes=ctx))

        # Wrong domain context must fail
        self.assertFalse(slh.slh_verify(msg, sig, pk, ctx_bytes=b"WRONG_CTX"))
        # Single-bit flips in R (byte 4), FORS (byte 512), and Hypertree (byte 9000) must fail
        for idx in (4, 512, 9000):
            tampered = bytearray(sig)
            tampered[idx] ^= 0x01
            self.assertFalse(slh.slh_verify(msg, bytes(tampered), pk, ctx_bytes=ctx))

    def test_01b_cross_impl_fips205_acvp_and_circl_vectors(self) -> None:
        # 1. Official NIST ACVP SLH-DSA-sigGen-FIPS205-tr1 (tgId=3, tcId=15, internal, 17,088B exact)
        acvp_msg = bytes.fromhex("4F")
        acvp_sk = bytes.fromhex(
            "7CF055A8BB0573F9557E195B4AE642D9B711D836FCF8C0F58DA6F8839591741A"
            "355442CB15A5F75267828614195A0F93DF854B3331E8A141C22818F38ED64A21"
        )
        acvp_pk = bytes.fromhex("355442CB15A5F75267828614195A0F93DF854B3331E8A141C22818F38ED64A21")
        acvp_sig = slh.slh_sign_internal(acvp_msg, acvp_sk)
        self.assertEqual(len(acvp_sig), 17088)
        self.assertEqual(
            hashlib.sha256(acvp_sig).hexdigest(),
            "f38d7cbf843dc2c6bbd6e035e7022e5afaec30b41b0d5c91519b4f560a37243c",
        )
        self.assertEqual(acvp_sig[:16].hex(), "105b03c37831dc972523e36420f8e102")
        self.assertEqual(acvp_sig[-16:].hex(), "622d4ff27d6555e596c44d2736023c82")
        self.assertTrue(slh.slh_verify_internal(acvp_msg, acvp_sig, acvp_pk))

        # 2. Cloudflare CIRCL 1.6.5 cross-implementation keygen + pure external sign
        circl_sk, circl_pk = slh.slh_keygen_internal(
            bytes.fromhex("57111d1a8bb52c34bfd7bf897d51efdd"),
            bytes.fromhex("a226deaf8b467a07d4e9146ec34b4cbe"),
            bytes.fromhex("0e2d0d6d89aa2400ebd584e5da7d2cd2"),
        )
        self.assertEqual(
            circl_pk.hex(),
            "0e2d0d6d89aa2400ebd584e5da7d2cd2d936f7d1e3ee06c2a37d82e67e8dd66b",
        )
        circl_sig = slh.slh_sign(b"", circl_sk, ctx_bytes=b"", deterministic=True)
        self.assertEqual(
            hashlib.sha256(circl_sig).hexdigest(),
            "51118a06bfbf1053dbdb1229edb26caea7af56aba7d3977d688d9115c42d904d",
        )
        self.assertTrue(slh.slh_verify(b"", circl_sig, circl_pk, ctx_bytes=b""))

        # 3. Hedged internal & variable-context (ctx_len=1, 75, 168) external FIPS 205 vectors
        int_sig = slh.slh_sign_internal(
            bytes.fromhex("ee"),
            bytes.fromhex(
                "136ba9644148d177582503a6320076c4b903f72327d3c8ee92f6eeeab9983941"
                "b62a91cdaa4d3f60683fb2ce4963bbfc0f9f57048c6160307a52732d5afc57c9"
            ),
            addrnd=bytes.fromhex("cd7f35fd30dd436d7fd59fb7273047e2"),
        )
        self.assertEqual(
            hashlib.sha256(int_sig).hexdigest(),
            "ef82b6e14208b4ecaf11a2ea1fc0ae6480a128866b0ec184877ae970d056350f",
        )
        ext_vectors = [
            (
                "a3023e56689b20907f0f6fa0e67f4a91aa338d0c8f06e66c445a6be8cafc5275ba111ea30641dee6687ca61a17a8c98797f6b7789184cec1a5",
                "bd",
                "25858ea38905f9da6ea6c7866a7409cd1f915dc88cb0dda0ed71d6227bfc04c144984681890c25298649b006e28862ab6eca7a0c5d0c734bb90692938ca3af06",
                "",
                "fc989d162e8abd9bbcc3e178709675388d0ac3fb6e7eb3278d01e72119023a89",
            ),
            (
                "9a",
                "7b844ae922ceef45c9839436778c0908012448d553dc2704a4642265493a0c7e7792795ef5d621a36f8596c7a00c298cfe3f19204a8d46f4e340c044715fcb604a3542a11808481b449263",
                "477b864a7eb2aba731ebc71c1bb37339f16635d22067d2e670d220c354b576fdd00a4564a894c4149b56b3ba3491673eb3025ccb8e42e2c39fc3afe80299e056",
                "5b9931ba9f9b67c56998f6de13cb15b3",
                "ca0ebaf1e2a24c27c24916def91fab0dbecc7eb0a66ea99ab6928cbfd163c2a0",
            ),
            (
                "6b",
                "31f80045636ba3a787642d95c21baa2e854e6dc128f254fc9c99021aa5b92875a27383f7ae83a02feba7bde54941f2ff2c9d4395d36879b4f0aec9039a8e4e444977d7b51ad6cbc8e34129a2a745aa659d9ca9f4fe71ec7a289ece7a4c8470154a652bf4a6909cd5914107c0e2a253bf2815880aa499a9746b7e45b6ac5d0aea010c44fa04d37a26a74d8da7e658f86e557bd7566f71228f5f2fc721b643221fe9ed18db10a83a00",
                "5549478a0ae4026f9b07d46537d59a7855a33fd4e51d2214b5b18b8b986a4f4af77bc62809a4339ffcfacf7df3d819e74649c22db660b1f470b911abbd373250",
                "c12a7fca904da558fc12f88a6d5dc506",
                "ecc0448f3410fd6ff28f6e660121a4becfefafaf4bbf6a375d0c0bc467031d0a",
            ),
        ]
        for msg_h, ctx_h, sk_h, rnd_h, exp_sha in ext_vectors:
            m_b = bytes.fromhex(msg_h)
            c_b = bytes.fromhex(ctx_h)
            sk_b = bytes.fromhex(sk_h)
            rnd_b = bytes.fromhex(rnd_h) if rnd_h else None
            m_prime = bytes([0, len(c_b)]) + c_b + m_b
            s_b = slh.slh_sign_internal(m_prime, sk_b, addrnd=rnd_b)
            self.assertEqual(hashlib.sha256(s_b).hexdigest(), exp_sha)
            self.assertTrue(slh.slh_verify(m_b, s_b, sk_b[32:64], ctx_bytes=c_b))
            self.assertFalse(slh.slh_verify(m_b, s_b, sk_b[32:64], ctx_bytes=c_b + b"\x00"))

    def test_02_axis9_rotation_downgrade_defense_and_mixed_replay(self) -> None:
        book = PostQuantumBook(":memory:", tenant_id="wpg-pq-corridor")

        # Start as classical Ed25519 parties first
        ed_harvest = lv2.PartyKeypair.generate("harvest_mb")
        ed_agape = lv2.PartyKeypair.generate("agape_table")
        book.register_party_public(ed_harvest)
        book.register_party_public(ed_agape)
        book.register_account("acct:harvest", "harvest_mb")
        book.register_account("acct:agape", "agape_table")

        # Classical Axis 9 dictionary (no crypto_suite -> defaults to classical-ed25519-v2)
        book.register_definition("obb-food-v1-classical", {"loaf": "550g whole wheat loaf"})

        e1 = (
            lv2.EntryV2(
                entry_id="E-CLASSICAL-001",
                debit_account="acct:harvest",
                credit_account="acct:agape",
                amount_minor=40,
                unit="loaves",
                posted_at="2026-11-29T12:00:00Z",
                provenance="GENESIS",
                author="harvest_mb",
                reason="Morning surplus loaves advanced on owed standing",
                consent=("harvest_mb", "agape_table"),
                definition_version="obb-food-v1-classical",
                forgiveness="owed",
            )
            .with_signature(ed_harvest)
            .with_signature(ed_agape)
        )
        res1 = book.post(e1)
        self.assertEqual(res1["crypto_suite"], "classical-ed25519-v2")

        # Upgrade both existing parties in place via dual-signed PQKeyBinding certificates
        hyb_harvest = HybridPartyKeypair.generate("harvest_mb", ed25519_keypair=ed_harvest)
        hyb_agape = HybridPartyKeypair.generate("agape_table", ed25519_keypair=ed_agape)
        book.register_pq_binding(hyb_harvest.create_key_binding())
        book.register_pq_binding(hyb_agape.create_key_binding())

        # Pin new Post-Quantum Axis 9 dictionary
        book.register_definition(
            "obb-food-v2-pq",
            {
                "loaf": "550g whole wheat loaf",
                "crypto_suite": SUITE_HYBRID_PQ_V1,
            },
        )

        # Base Axis 11 forgiveness entry releasing E-CLASSICAL-001 under the new PQ suite
        e2_inner = (
            lv2.EntryV2(
                entry_id="E-PQ-FORGIVE-002",
                debit_account="acct:agape",
                credit_account="acct:harvest",
                amount_minor=40,
                unit="loaves",
                posted_at="2026-11-29T13:00:00Z",
                provenance="E-CLASSICAL-001",
                author="harvest_mb",
                reason="Mutual-aid forgiveness under post-quantum Axis 9 suite",
                consent=("harvest_mb", "agape_table"),
                definition_version="obb-food-v2-pq",
                forgiveness="forgiven",
            )
            .with_signature(ed_harvest)
            .with_signature(ed_agape)
        )

        # ATTACK 1: Downgrade / Strip PQ signatures (submit valid Ed25519-only EntryV2 under v2-pq)
        with self.assertRaises(lv2.Rejected) as ctx_strip:
            book.post(e2_inner)
        self.assertIn("Missing NIST FIPS 205 SLH-DSA-SHA2-128f signature", str(ctx_strip.exception))

        # Construct valid Hybrid PostQuantumEntry
        e2_pq = (
            PostQuantumEntry(entry=e2_inner)
            .with_hybrid_signature(hyb_harvest)
            .with_hybrid_signature(hyb_agape)
        )

        # ATTACK 2: Flip 1 byte in Agape's SLH-DSA-SHA2-128f signature
        bad_sigs = e2_pq.pq_signatures_dict()
        raw_sig = bytearray.fromhex(bad_sigs["agape_table"])
        raw_sig[1024] ^= 0xFF
        bad_sigs["agape_table"] = raw_sig.hex()
        e2_bad = PostQuantumEntry(entry=e2_pq.entry, pq_signatures=tuple(sorted(bad_sigs.items())))
        with self.assertRaises(lv2.Rejected):
            book.post(e2_bad)

        # Genuine Hybrid Post-Quantum post succeeds and discharges E-CLASSICAL-001!
        res2 = book.post(e2_pq)
        self.assertEqual(res2["crypto_suite"], SUITE_HYBRID_PQ_V1)
        self.assertEqual(res2["pq_algorithm"], "SLH-DSA-SHA2-128f")

        # Full Genesis Replay verifies BOTH classical Seq 1 and post-quantum Seq 2!
        rep = book.verify_pq_book()
        self.assertTrue(rep.ok, msg=f"Errors: {rep.errors}")
        self.assertEqual(rep.classical_entries_verified, 1)
        self.assertEqual(rep.pq_entries_verified, 1)
        self.assertEqual(rep.base_report.obligations["E-CLASSICAL-001"]["status"], "FORGIVEN")
        book.close()

    def test_03_encrypted_pq_backup_ritual(self) -> None:
        kp = HybridPartyKeypair.generate("roanoke_anchor_01")
        passphrase = "correct-horse-post-quantum-staple"
        bundle = kp.export_encrypted_pq_backup(passphrase)
        restored = HybridPartyKeypair.restore_encrypted_pq_backup(bundle, passphrase)
        self.assertEqual(restored.ed25519_public_key_hex, kp.ed25519_public_key_hex)
        self.assertEqual(restored.slh_dsa_public_key_hex, kp.slh_dsa_public_key_hex)

        with self.assertRaises(ValueError):
            HybridPartyKeypair.restore_encrypted_pq_backup(bundle, "wrong-passphrase-attempt")

    @unittest.skipUnless(
        _HAS_OBB_XROAD,
        "Optional integration test: requires sibling one-big-backend repository.",
    )
    def test_04_obb_xroad_post_quantum_security_server(self) -> None:
        directory = XRoadCentralDirectory(instance_id="US-VA-RVBA-PQ")
        tsa = XRoadTsaAuthority(tsa_id="US-VA-RVBA-TSA-PQ")

        id_rescue = XRoadMemberId("US-VA-RVBA-PQ", "NGO", "RESCUE_MISSION", "SURPLUS")
        id_melrose = XRoadMemberId("US-VA-RVBA-PQ", "COOP", "MELROSE_MARKET", "PANTRY")

        puf_rescue = RingOscillatorPuf.from_silicon_lot("CHIP-RVBA-01", "lot-alpha")
        puf_melrose = RingOscillatorPuf.from_silicon_lot("CHIP-RVBA-02", "lot-beta")

        tok_rescue = PostQuantumHsmSigningToken("SLOT-RESCUE", puf_rescue, secret_seed="s1")
        tok_melrose = PostQuantumHsmSigningToken("SLOT-MELROSE", puf_melrose, secret_seed="s2")

        ver_rescue = tok_rescue.create_verifier()
        ver_melrose = tok_melrose.create_verifier()
        # Verify Central Directory holds ZERO secret bytes
        self.assertFalse(hasattr(ver_rescue, "_verify_key_bytes"))

        directory.register_member(id_rescue, ver_rescue)
        directory.register_member(id_melrose, ver_melrose)
        directory.grant_service_acl(
            id_melrose, FoodbankXRoadAdapter.SERVICE_UNCONFIRMED_SCHEDULE, id_rescue
        )
        directory.grant_service_acl(
            id_melrose, FoodbankXRoadAdapter.SERVICE_CONFIRMED_COVERAGE, id_rescue
        )

        ss_rescue = XRoadSecurityServer(id_rescue, tok_rescue, directory, tsa)
        ss_melrose = XRoadSecurityServer(id_melrose, tok_melrose, directory, tsa)

        fb_rescue = FoodbankXRoadAdapter(ss_rescue)

        env_draft, rcpt_draft, draft_claim = fb_rescue.publish_unconfirmed_schedule(
            peer_hub=ss_melrose,
            org_name="RAM House Roanoke",
            service_slot="Daily lunch window to confirm",
        )
        self.assertEqual(rcpt_draft.lane, "STAGED_UNCONFIRMED")
        self.assertEqual(FoodbankXRoadAdapter.count_confirmed_coverage(ss_melrose)["schedules_to_confirm"], 1)
        self.assertEqual(FoodbankXRoadAdapter.count_confirmed_coverage(ss_melrose)["confirmed_services"], 0)

        env_conf, rcpt_conf = fb_rescue.publish_verified_coverage(
            peer_hub=ss_melrose,
            draft_claim=draft_claim,
            human_verifier_id="coordinator_viv",
            verification_note="Confirmed directly with kitchen coordinator",
            confirmed_hours="Mon-Sun 11:30-13:00",
        )
        self.assertEqual(rcpt_conf.lane, "FINALIZED")
        self.assertEqual(FoodbankXRoadAdapter.count_confirmed_coverage(ss_melrose)["confirmed_services"], 1)
        self.assertEqual(directory.payload_bytes_observed, 0)

        # Verify both consumer and provider X-Road signatures carry Hybrid Ed25519 + FIPS 205 SLH-DSA
        self.assertEqual(len(env_conf.consumer_signature.split(".")), 2)
        self.assertEqual(len(rcpt_conf.provider_signature.split(".")), 2)

        # Verify tampering with the PQ half of the X-Road signature is rejected
        puf_q, comp_sig = tok_rescue.sign_envelope("a" * 64, "challenge-01")
        self.assertTrue(ver_rescue.verify("a" * 64, "challenge-01", puf_q, comp_sig))
        ed_part, pq_part = comp_sig.split(".")
        bad_pq = ("00" if not pq_part.startswith("00") else "ff") + pq_part[2:]
        self.assertFalse(ver_rescue.verify("a" * 64, "challenge-01", puf_q, f"{ed_part}.{bad_pq}"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
