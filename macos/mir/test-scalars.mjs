#!/usr/bin/env node
// SPDX-License-Identifier: Apache-2.0
// Integers and branches: the module's results against the native program's, in
// Node and in a headless Chrome.
import { readFileSync, writeFileSync, rmSync } from 'node:fs';
import { join } from 'node:path';
import { programFiles } from './build.mjs';
import { compile } from './compile.mjs';
import { compare } from './fixtures/cases.mjs';
import { check, here, inBrowser, native, scratch } from './testing.mjs';

const source = join(here, 'fixtures/integers.rt');
const names = ['collatz', 'narrow_wraps', 'signed', 'wide', 'bits', 'saturate', 'choose', 'recurse'];
const expected = native(source);
check('native build and run', expected.status === 0 && expected.stdout.split('\n').length > 600, expected.stderr);

const { name, files } = programFiles(source);
const { wasm } = compile(files, name, names);
const node = await compare(wasm, expected.stdout);
check(`Node: ${node.cases} calls match native`, node.cases === 648 && node.wrong.length === 0, node.wrong.slice(0, 5).join('; '));

const page = await inBrowser({ 'fixtures/integers.wasm': wasm, 'fixtures/integers.txt': expected.stdout }, 'fixtures/integers.html');
check(`Chrome: ${page.cases} calls match native`, page.cases === 648 && page.wrong?.length === 0, page.error ?? page.wrong?.slice(0, 5).join('; '));

// Controls: a changed program must disagree, and what isn't supported must be
// refused by name.
const dir = scratch();
try {
  const changed = join(dir, 'integers.rt');
  writeFileSync(changed, readFileSync(source, 'utf8').replace('steps += 1;', 'steps += 2;'));
  const other = programFiles(changed);
  const result = await compare(compile(other.files, other.name, names).wasm, expected.stdout);
  check(`control: one changed line gives ${result.wrong.length} mismatches, all in collatz`, result.wrong.length > 0 && result.wrong.every((w) => w.startsWith('collatz(')));

  const threads = join(dir, 'threads.rt');
  writeFileSync(threads, '#![dialect(Rust)]\nfn main() { let worker = std::thread::spawn(|| 1u32); println!("{}", worker.join().unwrap()); }\n');
  let refusal = '';
  try {
    const t = programFiles(threads);
    compile(t.files, t.name);
  } catch (error) { refusal = String(error.message ?? error.stderr); }
  check('control: threads are refused by name', /threads \(`spawn`\) aren't supported/.test(refusal), refusal);
} finally {
  rmSync(dir, { recursive: true, force: true });
}
