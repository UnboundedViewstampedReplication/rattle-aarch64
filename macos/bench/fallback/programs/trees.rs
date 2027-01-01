// SPDX-License-Identifier: Apache-2.0
// Usage: trees SIZE SEED. A tree of boxes written here, and the library's B-tree map.

use std::cmp::Ordering;
use std::collections::BTreeMap;

fn next(state: &mut u64) -> u64 {
    *state = state.wrapping_add(0x9E37_79B9_7F4A_7C15);
    let mut z = *state;
    z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
    z ^ (z >> 31)
}

fn mix(sum: u64, value: u64) -> u64 {
    (sum ^ value).wrapping_mul(0x0000_0100_0000_01B3)
}

/// A treap: ordered by key, and a heap by priority, which keeps it shallow.
struct Node {
    key: u64,
    value: u64,
    priority: u64,
    left: Tree,
    right: Tree,
}

type Tree = Option<Box<Node>>;

fn merge(left: Tree, right: Tree) -> Tree {
    match (left, right) {
        (None, tree) | (tree, None) => tree,
        (Some(mut a), Some(mut b)) => {
            if a.priority > b.priority {
                a.right = merge(a.right.take(), Some(b));
                Some(a)
            } else {
                b.left = merge(Some(a), b.left.take());
                Some(b)
            }
        }
    }
}

/// The keys below `key`, and the others.
fn split(tree: Tree, key: u64) -> (Tree, Tree) {
    match tree {
        None => (None, None),
        Some(mut node) => {
            if node.key < key {
                let (low, high) = split(node.right.take(), key);
                node.right = low;
                (Some(node), high)
            } else {
                let (low, high) = split(node.left.take(), key);
                node.left = high;
                (low, Some(node))
            }
        }
    }
}

fn find(tree: &mut Tree, key: u64) -> Option<&mut u64> {
    let mut at = tree;
    while let Some(node) = at {
        match key.cmp(&node.key) {
            Ordering::Less => at = &mut node.left,
            Ordering::Greater => at = &mut node.right,
            Ordering::Equal => return Some(&mut node.value),
        }
    }
    None
}

fn remove(tree: Tree, key: u64) -> Tree {
    let (low, rest) = split(tree, key);
    let (_, high) = split(rest, key + 1);
    merge(low, high)
}

fn walk(tree: &Tree, depth: u64, sum: &mut u64) {
    if let Some(node) = tree {
        walk(&node.left, depth + 1, sum);
        *sum = mix(*sum, node.key.wrapping_add(node.value) ^ depth);
        walk(&node.right, depth + 1, sum);
    }
}

fn boxes(size: u64, seed: u64) -> u64 {
    let mut state = seed;
    let mut tree: Tree = None;
    for i in 0..size {
        let key = next(&mut state) % size;
        if let Some(value) = find(&mut tree, key) {
            *value += i;
        } else {
            let node = Node { key, value: i, priority: next(&mut state), left: None, right: None };
            let (low, high) = split(tree, key);
            tree = merge(merge(low, Some(Box::new(node))), high);
        }
        if i % 4 == 0 {
            tree = remove(tree, next(&mut state) % size);
        }
    }
    let mut sum = 0;
    walk(&tree, 0, &mut sum);
    sum
}

fn library(size: u64, seed: u64) -> u64 {
    let mut state = seed;
    let mut map: BTreeMap<u64, u64> = BTreeMap::new();
    for i in 0..size {
        let key = next(&mut state) % size;
        *map.entry(key).or_insert(0) += i;
        if i % 4 == 0 {
            map.remove(&(next(&mut state) % size));
        }
    }
    let mut sum = 0;
    for _ in 0..size / 16 {
        let from = next(&mut state) % size;
        for (key, value) in map.range(from..).take(8) {
            sum = mix(sum, key.wrapping_add(*value));
        }
    }
    for (key, value) in &map {
        sum = mix(sum, key ^ value);
    }
    sum
}

fn main() {
    let arguments: Vec<String> = std::env::args().collect();
    let size: u64 = arguments[1].parse().unwrap();
    let seed: u64 = arguments[2].parse().unwrap();
    println!("{} {}", boxes(size, seed), library(size, seed));
}
