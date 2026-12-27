#!/usr/bin/env node
// SPDX-License-Identifier: Apache-2.0
// Two functions and a conditional through LLVM, against the native compiler.
import { execFileSync, spawnSync } from 'node:child_process';
import { readFileSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { programFiles } from './build.mjs';
import { executable, lower } from './native.mjs';
import { check, here, native, scratch } from './testing.mjs';

const source = join(here, 'fixtures/branches.rt');
const expected = native(source);
const rows = expected.stdout.trim().split('\n').map((line) => line.split(' ').map(BigInt));
check('native build and run', expected.status === 0 && rows.length === 49, expected.stderr);
check('both sides of the branch are taken', rows.some(([a, b]) => a > b) && rows.some(([a, b]) => a <= b));

const dir = scratch();
try {
  const { name, files } = programFiles(source);
  const { ir } = lower(files, name, ['pick']);
  const app = join(dir, 'app');
  executable(ir, app);
  const ran = spawnSync(app);
  check(`${rows.length} results through LLVM match the native compiler's`, ran.status === 0 && String(ran.stdout) === expected.stdout, String(ran.stdout).slice(0, 300));
  const defines = ir.match(new RegExp(`^define [^\\n]*@"${name}::(pick|step)#`, 'gm'));
  check('the two functions stay two, and one calls the other', defines?.length === 2 && new RegExp(`call i64 @"${name}::step#`).test(ir), String(defines));

  // Controls: a changed branch gives other results, and calls that aren't
  // supported are refused with their names.
  const changed = join(dir, 'branches.rt');
  writeFileSync(changed, readFileSync(source, 'utf8').replace('if a > b', 'if a >= b'));
  const other = programFiles(changed);
  executable(lower(other.files, other.name).ir, join(dir, 'changed'));
  check('control: a changed condition gives other results', String(spawnSync(join(dir, 'changed')).stdout) !== expected.stdout);
  const refused = [
    ['a C function', /call of a C function \(foreign code: `abs`\) isn't supported/, 'unsafe extern "C" { fn abs(x: i32) -> i32; }\nfn main() { println!("{}", unsafe { abs(-1) }); }\n'],
    ['a thread', /threads \(`spawn`\) aren't supported/, 'fn main() { std::thread::spawn(|| ()).join().unwrap(); }\n'],
    ['a system call', /the system call `socket` isn't supported/, 'fn main() { println!("{}", std::net::TcpListener::bind("127.0.0.1:0").is_ok()); }\n'],
  ];
  for (const [what, message, text] of refused) {
    const path = join(dir, 'refused.rt');
    writeFileSync(path, `#![dialect(Rust)]\n${text}`);
    let refusal = '';
    try {
      const program = programFiles(path);
      lower(program.files, program.name);
    } catch (error) { refusal = String(error.message); }
    check(`control: a call of ${what} is refused: ${refusal}`, message.test(refusal), refusal);
  }
} finally {
  rmSync(dir, { recursive: true, force: true });
}
