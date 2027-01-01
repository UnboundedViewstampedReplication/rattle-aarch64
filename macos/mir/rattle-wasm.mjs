#!/usr/bin/env node
// SPDX-License-Identifier: Apache-2.0
// rattle-wasm.mjs SOURCE.rt [-o OUT.wasm] [--export NAME]... [--run]
import { readFileSync, writeFileSync } from 'node:fs';
import { parseArgs } from 'node:util';
import { programFiles } from './build.mjs';
import { compile } from './compile.mjs';
import { Host } from './host.mjs';

const { values, positionals } = parseArgs({ allowPositionals: true, options: { output: { type: 'string', short: 'o' }, export: { type: 'string', multiple: true }, run: { type: 'boolean' } } });
if (positionals.length !== 1) {
  console.error('usage: rattle-wasm.mjs SOURCE.rt [-o OUT.wasm] [--export NAME]... [--run]');
  process.exit(2);
}
try {
  const { name, files } = programFiles(positionals[0]);
  const { wasm } = compile(files, name, values.export);
  if (values.output) writeFileSync(values.output, wasm);
  if (values.run) {
    let stdin = new Uint8Array();
    if (!process.stdin.isTTY) try { stdin = readFileSync(0); } catch (error) { if (error.code !== 'EAGAIN') throw error; }
    const host = new Host({ stdin, onOutput: (stream, data) => (stream ? process.stderr : process.stdout).write(data) });
    await host.load(wasm);
    const ended = host.call('main');
    if (ended.status === 'trap') { console.error(`trap: ${ended.reason}`); process.exit(132); }
    process.exitCode = ended.status || Number(ended.value ?? 0);
  }
} catch (error) {
  if (error.name !== 'Refused' && !error.stderr) throw error;
  console.error(error.stderr ? String(error.stderr).trim() : `refused: ${error.message}`);
  process.exit(1);
}
