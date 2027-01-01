#!/usr/bin/env node
// SPDX-License-Identifier: Apache-2.0
// A program with generics and the standard library through LLVM, against the
// native compiler's build of it.
import { spawnSync } from 'node:child_process';
import { rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { programFiles } from './build.mjs';
import { executable, lower } from './native.mjs';
import { check, here, native, scratch } from './testing.mjs';

const source = join(here, 'fixtures/generics.rt');
const expected = native(source);
check('baseline build and run', expected.status === 0 && expected.stdout.includes('='), expected.stderr);

const dir = scratch();
try {
  const { name, files } = programFiles(source);
  const { ir, program } = lower(files, name);
  const instances = program.functions.filter((f) => f.name === `${name}::best`).length;
  check(`the generic function is lowered at ${instances} types`, instances === 2);
  const library = program.functions.filter((f) => /^(core|alloc|std|heap)::/.test(f.name)).length;
  check(`${program.functions.length} functions, ${library} of them the standard library's`, library > 0);
  const app = join(dir, 'app');
  executable(ir, app);
  const ran = spawnSync(app);
  check('status and output match the baseline', ran.status === expected.status && String(ran.stdout) === expected.stdout, `${ran.status}\n${ran.stdout}\n--- native\n${expected.stdout}`);

  // Control: what the back end can't do is refused, not lowered.
  const path = join(dir, 'refused.rt');
  writeFileSync(path, '#![dialect(Rust)]\nfn main() { std::thread::spawn(|| ()).join().unwrap(); }\n');
  let refusal = '';
  try {
    const threads = programFiles(path);
    lower(threads.files, threads.name);
  } catch (error) { refusal = String(error.message); }
  check(`control: an unsupported operation is refused: ${refusal}`, /threads \(`spawn`\) aren't supported/.test(refusal), refusal);
} finally {
  rmSync(dir, { recursive: true, force: true });
}
