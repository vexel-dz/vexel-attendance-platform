"""Merkle root and inclusion proofs over audit hashes (hex strings).

Same algorithm as the Rust suite (binary tree, duplicate-last for odd levels)
so proofs produced on one side verify on the other.
"""

import hashlib


def _hash_pair(left: str, right: str) -> str:
    return hashlib.sha256(bytes.fromhex(left) + bytes.fromhex(right)).hexdigest()


def merkle_root(leaves: list[str]) -> str:
    if not leaves:
        return "0" * 64
    level = list(leaves)
    while len(level) > 1:
        if len(level) % 2:
            level.append(level[-1])
        level = [_hash_pair(level[i], level[i + 1]) for i in range(0, len(level), 2)]
    return level[0]


def merkle_proof(leaves: list[str], index: int) -> list[tuple[str, bool]]:
    """Return [(sibling_hash, sibling_is_left)] for one leaf."""
    if index >= len(leaves):
        return []
    level = list(leaves)
    idx = index
    proof: list[tuple[str, bool]] = []
    while len(level) > 1:
        if len(level) % 2:
            level.append(level[-1])
        sibling = idx + 1 if idx % 2 == 0 else idx - 1
        proof.append((level[sibling], sibling < idx))
        level = [_hash_pair(level[i], level[i + 1]) for i in range(0, len(level), 2)]
        idx //= 2
    return proof


def verify_proof(leaf: str, proof: list[tuple[str, bool]], root: str) -> bool:
    current = leaf
    for sibling, sibling_is_left in proof:
        current = _hash_pair(sibling, current) if sibling_is_left else _hash_pair(current, sibling)
    return current == root
