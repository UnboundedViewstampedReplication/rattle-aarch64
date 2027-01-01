#!/usr/bin/env node
// SPDX-License-Identifier: Apache-2.0
// Aggregates and memory through LLVM: a struct's field, a mutable slice and a
// returned aggregate, with the native layouts and output.
import { spawnSync } from 'node:child_process';
import { readFileSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { programFiles } from './build.mjs';
import { executable, lower } from './native.mjs';
import { check, here, native, scratch } from './testing.mjs';

const source = join(here, 'fixtures/aggregates.rt');
const expected = native(source);
check('native build and run', expected.status === 0 && expected.stdout.startsWith('Sample '), expected.stderr);

const dir = scratch();
try {
  const { name, files } = programFiles(source);
  const run = (program) => {
    const { ir } = lower(program, name);
    executable(ir, join(dir, 'app'));
    return String(spawnSync(join(dir, 'app')).stdout);
  };
  const got = run(files);
  check('sizes, alignments, offsets and output match native', got === expected.stdout, `${got}\n--- native\n${expected.stdout}`);

  // The back end computes its own layouts: they must be what the native
  // compiler reported above, field by field.
  const { program } = lower(files, name);
  for (const line of expected.stdout.split('\n').slice(0, 2)) {
    const [what, size, align, ...offsets] = line.split(' ');
    const type = [...program.types.interned.values()].find((t) => t.k === 'instance' && program.types.name(t) === `${name}::${what}`);
    const own = [type.layout.size, type.layout.align, ...offsets.map((_, n) => program.types.field(type, 0, n).offset)];
    check(`layout of ${what}: size ${size}, alignment ${align}, offsets ${offsets.join(' ')}`, own.join() === [size, align, ...offsets].join(), own.join());
  }

  // Control: one element more in the mutable slice, and the output differs.
  const changed = join(dir, 'aggregates.rt');
  writeFileSync(changed, readFileSync(source, 'utf8').replace('&mut samples[1..]', '&mut samples[..]'));
  const other = programFiles(changed);
  executable(lower(other.files, other.name).ir, join(dir, 'changed'));
  const differs = String(spawnSync(join(dir, 'changed')).stdout).split('\n').filter((line, n) => line !== expected.stdout.split('\n')[n]);
  check(`control: a wider slice changes ${differs.length} lines`, differs.length > 0 && differs.length < 4, differs.join('; '));
} finally {
  rmSync(dir, { recursive: true, force: true });
}
