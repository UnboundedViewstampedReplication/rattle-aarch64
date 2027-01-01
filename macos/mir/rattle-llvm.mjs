#!/usr/bin/env node
// SPDX-License-Identifier: Apache-2.0
// rattle-llvm.mjs SOURCE.rt -o OUTPUT [--ir FILE] [-O LEVEL]
// rattle-llvm.mjs --mir CRATE -o OUTPUT, with a whole program's MIR on its
// standard input.
import { parseArgs } from 'node:util';
import { readFileSync, writeFileSync } from 'node:fs';
import { programFiles } from './build.mjs';
import { executable, lower } from './native.mjs';

const { values, positionals } = parseArgs({ allowPositionals: true, options: { output: { type: 'string', short: 'o' }, ir: { type: 'string' }, level: { type: 'string', short: 'O' }, mir: { type: 'string' } } });
if (positionals.length !== (values.mir ? 0 : 1) || (!values.output && !values.ir)) {
  console.error('usage: rattle-llvm.mjs SOURCE.rt [-o OUTPUT] [--ir FILE] [-O LEVEL]');
  process.exit(2);
}
try {
  const { name, files } = values.mir
    ? { name: values.mir, files: [{ name: values.mir, bytes: readFileSync(0), whole: true }] }
    : programFiles(positionals[0]);
  const { ir } = lower(files, name);
  if (values.ir) writeFileSync(values.ir, ir);
  if (values.output) executable(ir, values.output, { level: values.level ?? '2' });
} catch (error) {
  if (error.name !== 'Refused' && !error.stderr) throw error;
  console.error(error.stderr ? String(error.stderr).trim() : `refused: ${error.message}`);
  process.exit(1);
}
