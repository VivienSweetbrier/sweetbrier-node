#!/usr/bin/env python3
"""
NIST FIPS 205 Stateless Hash-Based Digital Signature Standard (`SLH-DSA-SHA2-128f`).

Zero external dependencies (100% Python Standard Library: `hashlib`, `hmac`, `os`).
Attestation: probabilistic_structural (Box Verified under Sweetbrier Master DAG)

Why Stateless Hash-Based Signatures (`SLH-DSA` / SPHINCS+) for Post-Quantum Resilience:
  Unlike RSA, ECDSA/Ed25519 (vulnerable to Shor's quantum algorithm and number-theoretic
  advances) or structured algebraic/lattice schemes (under active SVP & algebraic
  cryptanalytic review by the Cryptography Incident Review Group, cirg.org),
  NIST FIPS 205 `SLH-DSA-SHA2-128f` relies *exclusively* on the cryptographic hash
  properties of SHA-256 (preimage, second-preimage, and pseudorandomness).

Parameter Set: `SLH-DSA-SHA2-128f` (NIST FIPS 205 Table 2, Security Category 1):
  - n = 16 bytes (128-bit hash output)
  - h = 66, d = 22, h' = 3 (22 hypertree layers of height-3 XMSS Merkle trees)
  - a = 6, k = 33 (FORS: 33 trees of 64 leaves)
  - lg_w = 4 (Winternitz w = 16, len1 = 32, len2 = 3, len = 35)
  - m = 34 bytes message digest
  - Public Key  = 32 bytes  (`PK.seed` || `PK.root`)
  - Secret Key  = 64 bytes  (`SK.seed` || `SK.prf` || `PK.seed` || `PK.root`)
  - Signature   = 17,088 bytes
"""

from __future__ import annotations

import hashlib
import hmac
import os
from dataclasses import dataclass
from typing import List, Optional, Tuple

# NIST FIPS 205 Table 2: SLH-DSA-SHA2-128f Parameters
ALG_NAME = "SLH-DSA-SHA2-128f"
N_BYTES = 16
H_TOTAL = 66
D_LAYERS = 22
H_PRIME = 3          # H_TOTAL // D_LAYERS
FORS_A = 6
FORS_K = 33
LG_W = 4
W_PARAM = 16
WOTS_LEN1 = 32       # 2 * N_BYTES for lg_w = 4
WOTS_LEN2 = 3        # floor(log_16(32 * 15)) + 1
WOTS_LEN = 35        # WOTS_LEN1 + WOTS_LEN2
M_DIGEST_BYTES = 34  # ceil(33*6/8)=25 + ceil(63/8)=8 + ceil(3/8)=1

PK_BYTES = 32        # 2 * N_BYTES
SK_BYTES = 64        # 4 * N_BYTES
SIG_BYTES = 17088    # (1 + 33*(1+6) + 66 + 22*35) * 16

# FIPS 205 §4.2 Address Types
WOTS_HASH = 0
WOTS_PK = 1
TREE = 2
FORS_TREE = 3
FORS_ROOTS = 4
WOTS_PRF = 5
FORS_PRF = 6


class ADRS:
    """
    FIPS 205 §4.2 & §11.2 32-byte Hash Address with 22-byte SHA-2 compression (`ADRSc`).
    """

    __slots__ = ("_buf",)

    def __init__(self, buf: Optional[bytearray] = None) -> None:
        self._buf = bytearray(buf) if buf is not None else bytearray(32)

    def copy(self) -> "ADRS":
        return ADRS(self._buf)

    def set_layer_address(self, l_addr: int) -> None:
        self._buf[0:4] = l_addr.to_bytes(4, "big")

    def set_tree_address(self, t_addr: int) -> None:
        self._buf[4:16] = t_addr.to_bytes(12, "big")

    def set_type_and_clear(self, addr_type: int) -> None:
        self._buf[16:20] = addr_type.to_bytes(4, "big")
        self._buf[20:32] = b"\x00" * 12

    def set_key_pair_address(self, kp_addr: int) -> None:
        self._buf[20:24] = kp_addr.to_bytes(4, "big")

    def get_key_pair_address(self) -> int:
        return int.from_bytes(self._buf[20:24], "big")

    def set_chain_address(self, c_addr: int) -> None:
        self._buf[24:28] = c_addr.to_bytes(4, "big")

    def set_tree_height(self, t_height: int) -> None:
        self._buf[24:28] = t_height.to_bytes(4, "big")

    def set_hash_address(self, h_addr: int) -> None:
        self._buf[28:32] = h_addr.to_bytes(4, "big")

    def set_tree_index(self, t_idx: int) -> None:
        self._buf[28:32] = t_idx.to_bytes(4, "big")

    def get_tree_index(self) -> int:
        return int.from_bytes(self._buf[28:32], "big")

    def compressed(self) -> bytes:
        """FIPS 205 §11.2 22-byte compressed address `ADRSc`."""
        b = self._buf
        return bytes(b[3:4] + b[8:16] + b[19:20] + b[20:32])


class _Sha2Context128:
    """
    Precomputes the 64-byte SHA-256 block midstate for `PK.seed || 0^48`
    (FIPS 205 §11.2.1) so all ~15,000 tweakable hash calls clone the midstate directly.
    """

    __slots__ = ("pk_seed", "_midstate")

    def __init__(self, pk_seed: bytes) -> None:
        if len(pk_seed) != N_BYTES:
            raise ValueError(f"PK.seed must be {N_BYTES} bytes")
        self.pk_seed = pk_seed
        self._midstate = hashlib.sha256(pk_seed + b"\x00" * (64 - N_BYTES))

    def prf(self, sk_seed: bytes, adrs: ADRS) -> bytes:
        h = self._midstate.copy()
        h.update(adrs.compressed())
        h.update(sk_seed)
        return h.digest()[:N_BYTES]

    def thash(self, adrs: ADRS, msg_bytes: bytes) -> bytes:
        """Implements F, H, and T_l for SLH-DSA-SHA2-128f (Category 1 uses SHA-256 for all three)."""
        h = self._midstate.copy()
        h.update(adrs.compressed())
        h.update(msg_bytes)
        return h.digest()[:N_BYTES]


def _mgf1_sha256(seed: bytes, out_len: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < out_len:
        out.extend(hashlib.sha256(seed + counter.to_bytes(4, "big")).digest())
        counter += 1
    return bytes(out[:out_len])


def _prf_msg(sk_prf: bytes, opt_rand: bytes, msg: bytes) -> bytes:
    return hmac.new(sk_prf, opt_rand + msg, hashlib.sha256).digest()[:N_BYTES]


def _h_msg(r_rand: bytes, pk_seed: bytes, pk_root: bytes, msg: bytes) -> bytes:
    inner = hashlib.sha256(r_rand + pk_seed + pk_root + msg).digest()
    return _mgf1_sha256(r_rand + pk_seed + inner, M_DIGEST_BYTES)


def _base_2b(x_bytes: bytes, b_bits: int, out_len: int) -> List[int]:
    """FIPS 205 Algorithm 4: `base_2b(X, b, out_len)`."""
    in_idx = 0
    bits = 0
    total = 0
    out: List[int] = []
    mask = (1 << b_bits) - 1
    for _ in range(out_len):
        while bits < b_bits:
            total = (total << 8) | x_bytes[in_idx]
            in_idx += 1
            bits += 8
        bits -= b_bits
        out.append((total >> bits) & mask)
    return out


# ----------------------------------------------------------------------- WOTS+


def _wots_chain(x_val: bytes, start_i: int, steps_s: int, ctx: _Sha2Context128, adrs: ADRS) -> bytes:
    """FIPS 205 Algorithm 5: `chain`."""
    tmp = x_val
    for j in range(start_i, start_i + steps_s):
        adrs.set_hash_address(j)
        tmp = ctx.thash(adrs, tmp)
    return tmp


def _wots_digits_with_checksum(msg_16: bytes) -> List[int]:
    msg_digits = _base_2b(msg_16, LG_W, WOTS_LEN1)
    csum = 0
    for d in msg_digits:
        csum += W_PARAM - 1 - d
    # Left-shift csum by (8 - ((WOTS_LEN2 * LG_W) % 8)) % 8 = 4
    csum <<= 4
    csum_bytes = csum.to_bytes(2, "big")
    return msg_digits + _base_2b(csum_bytes, LG_W, WOTS_LEN2)


def _wots_pk_gen(sk_seed: bytes, ctx: _Sha2Context128, adrs: ADRS) -> bytes:
    """FIPS 205 Algorithm 6: `wots_pkGen`."""
    kp_addr = adrs.get_key_pair_address()
    sk_adrs = adrs.copy()
    sk_adrs.set_type_and_clear(WOTS_PRF)
    sk_adrs.set_key_pair_address(kp_addr)

    ends: List[bytes] = []
    for i in range(WOTS_LEN):
        sk_adrs.set_chain_address(i)
        sk_i = ctx.prf(sk_seed, sk_adrs)
        adrs.set_chain_address(i)
        ends.append(_wots_chain(sk_i, 0, W_PARAM - 1, ctx, adrs))

    pk_adrs = adrs.copy()
    pk_adrs.set_type_and_clear(WOTS_PK)
    pk_adrs.set_key_pair_address(kp_addr)
    return ctx.thash(pk_adrs, b"".join(ends))


def _wots_sign(msg_16: bytes, sk_seed: bytes, ctx: _Sha2Context128, adrs: ADRS) -> bytes:
    """FIPS 205 Algorithm 7: `wots_sign`."""
    digits = _wots_digits_with_checksum(msg_16)
    kp_addr = adrs.get_key_pair_address()
    sk_adrs = adrs.copy()
    sk_adrs.set_type_and_clear(WOTS_PRF)
    sk_adrs.set_key_pair_address(kp_addr)

    sig_parts: List[bytes] = []
    for i in range(WOTS_LEN):
        sk_adrs.set_chain_address(i)
        sk_i = ctx.prf(sk_seed, sk_adrs)
        adrs.set_chain_address(i)
        sig_parts.append(_wots_chain(sk_i, 0, digits[i], ctx, adrs))
    return b"".join(sig_parts)


def _wots_pk_from_sig(sig_wots: bytes, msg_16: bytes, ctx: _Sha2Context128, adrs: ADRS) -> bytes:
    """FIPS 205 Algorithm 8: `wots_pkFromSig`."""
    digits = _wots_digits_with_checksum(msg_16)
    kp_addr = adrs.get_key_pair_address()
    ends: List[bytes] = []
    for i in range(WOTS_LEN):
        adrs.set_chain_address(i)
        sig_i = sig_wots[i * N_BYTES : (i + 1) * N_BYTES]
        ends.append(_wots_chain(sig_i, digits[i], W_PARAM - 1 - digits[i], ctx, adrs))

    pk_adrs = adrs.copy()
    pk_adrs.set_type_and_clear(WOTS_PK)
    pk_adrs.set_key_pair_address(kp_addr)
    return ctx.thash(pk_adrs, b"".join(ends))


# ------------------------------------------------------------------------ XMSS


def _xmss_build_leaves(sk_seed: bytes, ctx: _Sha2Context128, base_adrs: ADRS) -> List[bytes]:
    num_leaves = 1 << H_PRIME  # 8 leaves per subtree
    leaves: List[bytes] = []
    for idx in range(num_leaves):
        adrs = base_adrs.copy()
        adrs.set_type_and_clear(WOTS_HASH)
        adrs.set_key_pair_address(idx)
        leaves.append(_wots_pk_gen(sk_seed, ctx, adrs))
    return leaves


def _xmss_root_and_auth(
    leaves: List[bytes], leaf_idx: int, ctx: _Sha2Context128, base_adrs: ADRS
) -> Tuple[bytes, List[bytes]]:
    """Computes XMSS subtree root and authentication path in a single bottom-up pass."""
    level = list(leaves)
    auth: List[bytes] = []
    cur_idx = leaf_idx
    tree_adrs = base_adrs.copy()
    tree_adrs.set_type_and_clear(TREE)

    for height in range(1, H_PRIME + 1):
        auth.append(level[cur_idx ^ 1])
        next_level: List[bytes] = []
        tree_adrs.set_tree_height(height)
        for j in range(0, len(level), 2):
            tree_adrs.set_tree_index(j >> 1)
            next_level.append(ctx.thash(tree_adrs, level[j] + level[j + 1]))
        level = next_level
        cur_idx >>= 1

    return level[0], auth


def _xmss_sign_and_root(
    msg_16: bytes, sk_seed: bytes, leaf_idx: int, ctx: _Sha2Context128, adrs: ADRS
) -> Tuple[bytes, bytes]:
    """FIPS 205 Algorithm 10 (`xmss_sign`) + subtree root."""
    leaves = _xmss_build_leaves(sk_seed, ctx, adrs)
    root, auth = _xmss_root_and_auth(leaves, leaf_idx, ctx, adrs)

    w_adrs = adrs.copy()
    w_adrs.set_type_and_clear(WOTS_HASH)
    w_adrs.set_key_pair_address(leaf_idx)
    sig_wots = _wots_sign(msg_16, sk_seed, ctx, w_adrs)
    return sig_wots + b"".join(auth), root


def _xmss_pk_from_sig(
    leaf_idx: int, sig_xmss: bytes, msg_16: bytes, ctx: _Sha2Context128, adrs: ADRS
) -> bytes:
    """FIPS 205 Algorithm 11: `xmss_pkFromSig`."""
    wots_bytes_len = WOTS_LEN * N_BYTES
    sig_wots = sig_xmss[:wots_bytes_len]
    auth_bytes = sig_xmss[wots_bytes_len:]

    w_adrs = adrs.copy()
    w_adrs.set_type_and_clear(WOTS_HASH)
    w_adrs.set_key_pair_address(leaf_idx)
    node = _wots_pk_from_sig(sig_wots, msg_16, ctx, w_adrs)

    tree_adrs = adrs.copy()
    tree_adrs.set_type_and_clear(TREE)
    for k in range(H_PRIME):
        auth_k = auth_bytes[k * N_BYTES : (k + 1) * N_BYTES]
        tree_adrs.set_tree_height(k + 1)
        tree_adrs.set_tree_index(leaf_idx >> (k + 1))
        if ((leaf_idx >> k) & 1) == 0:
            node = ctx.thash(tree_adrs, node + auth_k)
        else:
            node = ctx.thash(tree_adrs, auth_k + node)
    return node


# ------------------------------------------------------------------------ FORS


def _fors_sign_and_pk(
    md_bytes: bytes, sk_seed: bytes, ctx: _Sha2Context128, adrs: ADRS
) -> Tuple[bytes, bytes]:
    """FIPS 205 Algorithms 16 & 17 (`fors_sign` + `fors_pkFromSig`)."""
    indices = _base_2b(md_bytes, FORS_A, FORS_K)
    kp_addr = adrs.get_key_pair_address()
    tree_size = 1 << FORS_A  # 64 leaves per FORS tree

    prf_adrs = adrs.copy()
    prf_adrs.set_type_and_clear(FORS_PRF)
    prf_adrs.set_key_pair_address(kp_addr)

    tree_adrs = adrs.copy()
    tree_adrs.set_type_and_clear(FORS_TREE)
    tree_adrs.set_key_pair_address(kp_addr)

    sig_parts: List[bytes] = []
    roots: List[bytes] = []

    for i in range(FORS_K):
        idx_i = indices[i]
        base_offset = i * tree_size

        # Secret value for selected leaf
        prf_adrs.set_tree_height(0)
        prf_adrs.set_tree_index(base_offset + idx_i)
        sk_leaf = ctx.prf(sk_seed, prf_adrs)
        sig_parts.append(sk_leaf)

        # Build all 64 leaves of FORS tree i to obtain auth path & root
        level: List[bytes] = []
        tree_adrs.set_tree_height(0)
        for j in range(tree_size):
            g_idx = base_offset + j
            prf_adrs.set_tree_index(g_idx)
            sk_j = ctx.prf(sk_seed, prf_adrs)
            tree_adrs.set_tree_index(g_idx)
            level.append(ctx.thash(tree_adrs, sk_j))

        cur_idx = idx_i
        for height in range(1, FORS_A + 1):
            sig_parts.append(level[cur_idx ^ 1])
            next_level: List[bytes] = []
            tree_adrs.set_tree_height(height)
            layer_offset = i * (1 << (FORS_A - height))
            for j in range(0, len(level), 2):
                tree_adrs.set_tree_index(layer_offset + (j >> 1))
                next_level.append(ctx.thash(tree_adrs, level[j] + level[j + 1]))
            level = next_level
            cur_idx >>= 1

        roots.append(level[0])

    roots_adrs = adrs.copy()
    roots_adrs.set_type_and_clear(FORS_ROOTS)
    roots_adrs.set_key_pair_address(kp_addr)
    fors_pk = ctx.thash(roots_adrs, b"".join(roots))
    return b"".join(sig_parts), fors_pk


def _fors_pk_from_sig(
    sig_fors: bytes, md_bytes: bytes, ctx: _Sha2Context128, adrs: ADRS
) -> bytes:
    """FIPS 205 Algorithm 17: `fors_pkFromSig`."""
    indices = _base_2b(md_bytes, FORS_A, FORS_K)
    kp_addr = adrs.get_key_pair_address()
    tree_adrs = adrs.copy()
    tree_adrs.set_type_and_clear(FORS_TREE)
    tree_adrs.set_key_pair_address(kp_addr)

    per_tree_chunks = 1 + FORS_A
    per_tree_bytes = per_tree_chunks * N_BYTES
    roots: List[bytes] = []

    for i in range(FORS_K):
        idx_i = indices[i]
        chunk = sig_fors[i * per_tree_bytes : (i + 1) * per_tree_bytes]
        sk_val = chunk[:N_BYTES]
        auth_bytes = chunk[N_BYTES:]

        g_idx = i * (1 << FORS_A) + idx_i
        tree_adrs.set_tree_height(0)
        tree_adrs.set_tree_index(g_idx)
        node = ctx.thash(tree_adrs, sk_val)

        cur_g_idx = g_idx
        for k in range(FORS_A):
            auth_k = auth_bytes[k * N_BYTES : (k + 1) * N_BYTES]
            tree_adrs.set_tree_height(k + 1)
            parent_idx = cur_g_idx >> 1
            tree_adrs.set_tree_index(parent_idx)
            if (cur_g_idx & 1) == 0:
                node = ctx.thash(tree_adrs, node + auth_k)
            else:
                node = ctx.thash(tree_adrs, auth_k + node)
            cur_g_idx = parent_idx
        roots.append(node)

    roots_adrs = adrs.copy()
    roots_adrs.set_type_and_clear(FORS_ROOTS)
    roots_adrs.set_key_pair_address(kp_addr)
    return ctx.thash(roots_adrs, b"".join(roots))


# ------------------------------------------------------- Public FIPS 205 APIs


def slh_keygen_internal(sk_seed: bytes, sk_prf: bytes, pk_seed: bytes) -> Tuple[bytes, bytes]:
    """
    FIPS 205 Algorithm 18: `slh_keygen_internal(SK.seed, SK.prf, PK.seed)` -> `(sk_bytes, pk_bytes)`.
    """
    if len(sk_seed) != N_BYTES or len(sk_prf) != N_BYTES or len(pk_seed) != N_BYTES:
        raise ValueError(f"SLH-DSA-SHA2-128f seeds must each be {N_BYTES} bytes")
    ctx = _Sha2Context128(pk_seed)
    adrs = ADRS()
    adrs.set_layer_address(D_LAYERS - 1)
    leaves = _xmss_build_leaves(sk_seed, ctx, adrs)
    pk_root, _ = _xmss_root_and_auth(leaves, 0, ctx, adrs)
    sk = sk_seed + sk_prf + pk_seed + pk_root
    pk = pk_seed + pk_root
    return sk, pk


def slh_keygen(seed_48: Optional[bytes] = None) -> Tuple[bytes, bytes]:
    """
    FIPS 205 Algorithm 21: `slh_keygen()` -> `(sk_bytes, pk_bytes)`.
    Accepts optional 48-byte deterministic seed (`SK.seed || SK.prf || PK.seed`).
    """
    raw = seed_48 if seed_48 is not None else os.urandom(3 * N_BYTES)
    if len(raw) != 3 * N_BYTES:
        raise ValueError("seed_48 must be exactly 48 bytes")
    return slh_keygen_internal(raw[:16], raw[16:32], raw[32:48])


def slh_sign_internal(msg: bytes, sk: bytes, addrnd: Optional[bytes] = None) -> bytes:
    """
    FIPS 205 Algorithm 19: `slh_sign_internal(M, SK, addrnd)` -> `17,088-byte signature`.
    """
    if len(sk) != SK_BYTES:
        raise ValueError(f"Secret key must be {SK_BYTES} bytes")
    sk_seed = sk[:16]
    sk_prf = sk[16:32]
    pk_seed = sk[32:48]
    pk_root = sk[48:64]

    opt_rand = addrnd if addrnd is not None else pk_seed
    if len(opt_rand) != N_BYTES:
        raise ValueError(f"addrnd must be {N_BYTES} bytes")

    ctx = _Sha2Context128(pk_seed)
    r_rand = _prf_msg(sk_prf, opt_rand, msg)
    digest = _h_msg(r_rand, pk_seed, pk_root, msg)

    md_bytes = digest[:25]
    tmp_idx_tree = digest[25:33]
    tmp_idx_leaf = digest[33:34]

    idx_tree = int.from_bytes(tmp_idx_tree, "big") & ((1 << (H_TOTAL - H_PRIME)) - 1)
    idx_leaf = int.from_bytes(tmp_idx_leaf, "big") & ((1 << H_PRIME) - 1)

    fors_adrs = ADRS()
    fors_adrs.set_tree_address(idx_tree)
    fors_adrs.set_type_and_clear(FORS_TREE)
    fors_adrs.set_key_pair_address(idx_leaf)

    sig_fors, pk_fors = _fors_sign_and_pk(md_bytes, sk_seed, ctx, fors_adrs)

    # Hypertree sign (`ht_sign`, FIPS 205 Algorithm 12)
    ht_parts: List[bytes] = []
    cur_msg = pk_fors
    cur_tree = idx_tree
    cur_leaf = idx_leaf

    for layer in range(D_LAYERS):
        layer_adrs = ADRS()
        layer_adrs.set_layer_address(layer)
        layer_adrs.set_tree_address(cur_tree)
        sig_layer, cur_msg = _xmss_sign_and_root(cur_msg, sk_seed, cur_leaf, ctx, layer_adrs)
        ht_parts.append(sig_layer)
        cur_leaf = cur_tree & ((1 << H_PRIME) - 1)
        cur_tree >>= H_PRIME

    sig = r_rand + sig_fors + b"".join(ht_parts)
    if len(sig) != SIG_BYTES:
        raise RuntimeError(f"Internal SLH-DSA signature length mismatch: {len(sig)} != {SIG_BYTES}")
    return sig


def slh_verify_internal(msg: bytes, sig: bytes, pk: bytes) -> bool:
    """
    FIPS 205 Algorithm 20: `slh_verify_internal(M, SIG, PK)` -> `bool`.
    """
    if len(pk) != PK_BYTES or len(sig) != SIG_BYTES:
        return False

    pk_seed = pk[:16]
    pk_root = pk[16:32]
    ctx = _Sha2Context128(pk_seed)

    r_rand = sig[:N_BYTES]
    fors_len = FORS_K * (1 + FORS_A) * N_BYTES  # 33 * 7 * 16 = 3696 bytes
    sig_fors = sig[N_BYTES : N_BYTES + fors_len]
    sig_ht = sig[N_BYTES + fors_len :]

    digest = _h_msg(r_rand, pk_seed, pk_root, msg)
    md_bytes = digest[:25]
    idx_tree = int.from_bytes(digest[25:33], "big") & ((1 << (H_TOTAL - H_PRIME)) - 1)
    idx_leaf = int.from_bytes(digest[33:34], "big") & ((1 << H_PRIME) - 1)

    fors_adrs = ADRS()
    fors_adrs.set_tree_address(idx_tree)
    fors_adrs.set_type_and_clear(FORS_TREE)
    fors_adrs.set_key_pair_address(idx_leaf)

    node = _fors_pk_from_sig(sig_fors, md_bytes, ctx, fors_adrs)

    xmss_sig_len = (WOTS_LEN + H_PRIME) * N_BYTES  # 38 * 16 = 608 bytes
    cur_tree = idx_tree
    cur_leaf = idx_leaf

    for layer in range(D_LAYERS):
        sig_layer = sig_ht[layer * xmss_sig_len : (layer + 1) * xmss_sig_len]
        layer_adrs = ADRS()
        layer_adrs.set_layer_address(layer)
        layer_adrs.set_tree_address(cur_tree)
        node = _xmss_pk_from_sig(cur_leaf, sig_layer, node, ctx, layer_adrs)
        cur_leaf = cur_tree & ((1 << H_PRIME) - 1)
        cur_tree >>= H_PRIME

    return hmac.compare_digest(node, pk_root)


def slh_sign(
    msg: bytes, sk: bytes, ctx_bytes: bytes = b"", *, deterministic: bool = True
) -> bytes:
    """
    FIPS 205 Algorithm 22: Pure `slh_sign(M, ctx, SK)` external interface with domain context.
    """
    if len(ctx_bytes) > 255:
        raise ValueError("FIPS 205 context string ctx must be at most 255 bytes")
    m_prime = bytes([0, len(ctx_bytes)]) + ctx_bytes + msg
    addrnd = None if deterministic else os.urandom(N_BYTES)
    return slh_sign_internal(m_prime, sk, addrnd=addrnd)


def slh_verify(msg: bytes, sig: bytes, pk: bytes, ctx_bytes: bytes = b"") -> bool:
    """
    FIPS 205 Algorithm 24: Pure `slh_verify(M, SIG, ctx, PK)` external interface.
    """
    if len(ctx_bytes) > 255:
        return False
    m_prime = bytes([0, len(ctx_bytes)]) + ctx_bytes + msg
    return slh_verify_internal(m_prime, sig, pk)


@dataclass(frozen=True, slots=True)
class SlhDsaKeypair:
    """Immutable holder for a NIST FIPS 205 `SLH-DSA-SHA2-128f` keypair."""

    secret_key: bytes
    public_key: bytes

    @classmethod
    def generate(cls, seed_48: Optional[bytes] = None) -> "SlhDsaKeypair":
        sk, pk = slh_keygen(seed_48)
        return cls(secret_key=sk, public_key=pk)

    @property
    def public_key_hex(self) -> str:
        return self.public_key.hex()

    def sign(self, msg: bytes, ctx_bytes: bytes = b"", *, deterministic: bool = True) -> bytes:
        return slh_sign(msg, self.secret_key, ctx_bytes=ctx_bytes, deterministic=deterministic)

    def verify(self, msg: bytes, sig: bytes, ctx_bytes: bytes = b"") -> bool:
        return slh_verify(msg, sig, self.public_key, ctx_bytes=ctx_bytes)
