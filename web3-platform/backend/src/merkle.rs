//! Binary Merkle tree over audit hashes (duplicate-last for odd levels).
//! Roots are anchored on the local Anvil chain; proofs let the admin UI
//! verify one audit entry against an on-chain root without trusting the DB.

use sha2::{Digest, Sha256};

fn hash_pair(left: &str, right: &str) -> String {
    let mut hasher = Sha256::new();
    hasher.update(hex::decode(left).unwrap_or_default());
    hasher.update(hex::decode(right).unwrap_or_default());
    hex::encode(hasher.finalize())
}

pub fn merkle_root(leaves: &[String]) -> String {
    if leaves.is_empty() {
        return "0".repeat(64);
    }
    let mut level: Vec<String> = leaves.to_vec();
    while level.len() > 1 {
        if level.len() % 2 == 1 {
            let last = level.last().cloned().unwrap_or_default();
            level.push(last);
        }
        level = level
            .chunks(2)
            .map(|pair| hash_pair(&pair[0], &pair[1]))
            .collect();
    }
    level[0].clone()
}

/// (sibling hash, sibling is on the left)
pub fn merkle_proof(leaves: &[String], index: usize) -> Option<Vec<(String, bool)>> {
    if index >= leaves.len() {
        return None;
    }
    let mut level: Vec<String> = leaves.to_vec();
    let mut idx = index;
    let mut proof = Vec::new();
    while level.len() > 1 {
        if level.len() % 2 == 1 {
            let last = level.last().cloned().unwrap_or_default();
            level.push(last);
        }
        let sibling_idx = if idx % 2 == 0 { idx + 1 } else { idx - 1 };
        proof.push((level[sibling_idx].clone(), sibling_idx < idx));
        level = level
            .chunks(2)
            .map(|pair| hash_pair(&pair[0], &pair[1]))
            .collect();
        idx /= 2;
    }
    Some(proof)
}

pub fn verify_proof(leaf: &str, proof: &[(String, bool)], root: &str) -> bool {
    let mut current = leaf.to_string();
    for (sibling, sibling_is_left) in proof {
        current = if *sibling_is_left {
            hash_pair(sibling, &current)
        } else {
            hash_pair(&current, sibling)
        };
    }
    current == root
}

#[cfg(test)]
mod tests {
    use super::*;

    fn leaves(n: usize) -> Vec<String> {
        (0..n)
            .map(|i| hex::encode(Sha256::digest(format!("leaf-{i}"))))
            .collect()
    }

    #[test]
    fn every_leaf_verifies_against_the_root() {
        for n in 1..=9 {
            let leaves = leaves(n);
            let root = merkle_root(&leaves);
            for (i, leaf) in leaves.iter().enumerate() {
                let proof = merkle_proof(&leaves, i).expect("proof");
                assert!(verify_proof(leaf, &proof, &root), "n={n} i={i}");
            }
        }
    }

    #[test]
    fn wrong_leaf_does_not_verify() {
        let leaves = leaves(5);
        let root = merkle_root(&leaves);
        let proof = merkle_proof(&leaves, 2).expect("proof");
        assert!(!verify_proof(&leaves[3], &proof, &root));
    }
}
