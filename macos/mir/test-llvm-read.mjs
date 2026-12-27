#!/usr/bin/env node
// SPDX-License-Identifier: Apache-2.0
// One function of the compiler's MIR into LLVM and back: its result type, its
// parameters and its control-flow graph, as LLVM prints them, against the MIR.
import { execFileSync } from 'node:child_process';
import { rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { programFiles } from './build.mjs';
import { blocks } from './cfg.mjs';
import { LLVM, lower } from './native.mjs';
import { symbol } from './llvm.mjs';
import { Items } from './read.mjs';
import { Program } from './program.mjs';
import { check, here, scratch } from './testing.mjs';

const { name, files } = programFiles(join(here, 'fixtures/arithmetic.rt'));
const { ir, program } = lower(files, name, ['mix']);
const fn = program.functions.find((f) => f.name === `${name}::mix`);

// What the MIR says.
const item = program.items.function(fn.id).value;
const written = (t) => (t[0] === 'int' ? `i${t[1].slice(1)}` : t[0] === 'bool' ? 'i8' : t[0]);
const wanted = { result: written(item.result), parameters: item.parameters.map(written) };
const successors = (end) => {
  switch (end[0]) {
    case 'jump': return [end[1]];
    case 'branch': return [end[2], end[3]];
    case 'switch': return [...end[2].map((a) => a.block), end[3]];
    default: return [];
  }
};
const graph = blocks(fn.body).blocks.map((b) => [...new Set(successors(b.end))].sort((a, b) => a - b).join(' '));

// What LLVM says after it has parsed, checked and printed the IR.
const dir = scratch();
let printed;
try {
  writeFileSync(join(dir, 'in.ll'), ir);
  printed = String(execFileSync(join(LLVM, 'opt'), ['-S', '-passes=verify', join(dir, 'in.ll')]));
} finally {
  rmSync(dir, { recursive: true, force: true });
}
const start = printed.indexOf(` ${symbol(fn)}(`);
const text = printed.slice(printed.lastIndexOf('\n', start) + 1, printed.indexOf('\n}\n', start));
const head = /^define (?:internal )?(\S+) @"[^"]*"\((.*)\)/.exec(text);
check(`result type ${head[1]} as in the MIR`, head[1] === wanted.result, `MIR has ${wanted.result}`);
const parameters = head[2].split(',').map((p) => p.trim().split(' ')[0]);
check(`parameters (${parameters.join(', ')}) as in the MIR`, parameters.join() === wanted.parameters.join(), `MIR has ${wanted.parameters}`);
const read = new Map(text.split(/^(?=b\d+:)/m).slice(1).map((block) => {
  const [, number] = /^b(\d+):/.exec(block);
  // Blocks that a check inside a statement makes have other names.
  return [Number(number), [...new Set([...block.matchAll(/label %b(\d+)/g)].map((m) => Number(m[1])))].sort((a, b) => a - b).join(' ')];
}));
const edges = graph.reduce((n, to) => n + (to ? to.split(' ').length : 0), 0);
check(`control-flow graph: ${graph.length} blocks and ${edges} edges as from the MIR`, read.size === graph.length && graph.every((to, k) => read.get(k) === to), graph.map((to, k) => `${k}: ${to} | ${read.get(k)}`).join('; '));
check('the graph has a loop, a switch and a branch', graph.some((to, k) => to.split(' ').some((t) => t !== '' && Number(t) <= k)) && graph.some((to) => to.split(' ').length > 2) && /br i1 /.test(text) && /switch /.test(text));

// Control: a type that the MIR names and doesn't have.
const typed = join(here, 'fixtures/typed.rt');
const other = programFiles(typed);
const without = new Items(other.files);
const [pair] = [...without.declarations].find(([, d]) => d.name === `${other.name}::Pair`);
without.declarations.delete(pair);
let refusal = '';
try {
  const lowered = new Program(without);
  lowered.instance(without.named(`${other.name}::sum`), []);
  lowered.complete();
} catch (error) { refusal = error.message; }
check(`control: a missing type is refused: ${refusal}`, /sum: no MIR for the item with id/.test(refusal), refusal);
