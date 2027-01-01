#!/usr/bin/env node
// SPDX-License-Identifier: Apache-2.0
// A checked program of two crates through LLVM at -O3: the verdict's MIR goes
// in, the result is the baseline's, and a false proof stops before LLVM.
import { execFileSync, spawnSync } from 'node:child_process';
import { chmodSync, cpSync, existsSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { LLVM } from './native.mjs';
import { check, here, scratch, unproved } from './testing.mjs';

const kit = process.env.RATTLE_KIT ?? join(process.env.HOME, '.local/share/rattle/current');
const dir = scratch();
try {
  // A `clang` that notes each call, then runs the real one.
  const called = join(dir, 'clang-was-run');
  writeFileSync(join(dir, 'clang'), `#!/bin/sh\necho run >> '${called}'\nexec '${join(LLVM, 'clang')}' "$@"\n`);
  chmodSync(join(dir, 'clang'), 0o755);
  const env = { ...process.env, LLVM_BIN: dir };
  const project = join(dir, 'project');
  cpSync(join(here, 'fixtures/checked'), project, { recursive: true });
  const manifest = join(project, 'app.crates');
  const build = (output, more = []) => spawnSync('python3', [join(here, 'checked.py'), manifest, '-o', join(dir, output), ...more], { env, maxBuffer: 1 << 28 });

  const baseline = join(dir, 'baseline');
  execFileSync(join(kit, 'bin/rattle-mac'), [manifest, '-o', baseline, ...unproved(kit)], { stdio: 'pipe' });
  const expected = spawnSync(baseline);
  const good = build('optimized', ['--ir', join(dir, 'optimized.ll')]);
  check('two crates are proved and built by LLVM at -O3', good.status === 0 && existsSync(called), String(good.stderr).slice(-2000));
  check('the library crate\'s function is in the IR', /define [^\n]*@"sums::total#/.test(readFileSync(join(dir, 'optimized.ll'), 'utf8')));
  const ran = spawnSync(join(dir, 'optimized'));
  check(`status ${ran.status} and output match the baseline`, ran.status === expected.status && String(ran.stdout) === String(expected.stdout), `baseline ${expected.status}`);

  // Control: the library says 0 and returns 1.
  const library = join(project, 'sums/src/lib.rt');
  writeFileSync(library, readFileSync(library, 'utf8').replace('{ 0 }\n', '{ 1 }\n'));
  rmSync(called);
  const bad = build('wrong');
  const why = String(bad.stderr);
  check('control: a false postcondition is refused by the checker', bad.status !== 0 && /result = 1/.test(why) && /nothing was passed to LLVM/.test(why), why.slice(-2000));
  check('control: LLVM was not run and there is no executable', !existsSync(called) && !existsSync(join(dir, 'wrong')));
} finally {
  rmSync(dir, { recursive: true, force: true });
}
