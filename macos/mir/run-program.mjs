// SPDX-License-Identifier: Apache-2.0
// run-program.mjs JOB.json: compiles one program from its crates' MIR, runs it,
// and prints how it ended. programs.py calls it. With `backend` 'llvm' it goes
// through LLVM instead of WebAssembly.
import { readFileSync, writeFileSync } from 'node:fs';
import { spawnSync } from 'node:child_process';
import { dirname, join } from 'node:path';
import { libraryFiles } from './build.mjs';
import { compile } from './compile.mjs';
import { Host } from './host.mjs';
import { executable, lower } from './native.mjs';

const job = JSON.parse(readFileSync(process.argv[2]));
let answer;
try {
  const names = new Set(job.files.map(([name]) => name));
  const files = [...libraryFiles().filter((f) => !names.has(f.name)), ...job.files.map(([name, path]) => ({ name, bytes: readFileSync(path) }))];
  if (job.backend === 'llvm') answer = native(files);
  else {
  const { wasm } = compile(files, job.name);
  const host = new Host({ stdin: job.input === null ? new Uint8Array() : readFileSync(job.input), args: ['program', ...job.arguments], env: job.variables });
  await host.load(wasm);
  const ended = host.call('main');
  writeFileSync(job.output, Buffer.concat(host.output[0].map((part) => Buffer.from(part))));
  const status = ended.status === 'trap' ? (ended.reason === 'abort' ? 132 : 133) : ended.status || Number(ended.value ?? 0);
  answer = { status, reason: ended.reason ?? null };
  }
} catch (error) {
  // A refusal, or a fault of this back end.
  answer = { refused: error.name === 'Refused' ? error.message : null, failed: error.name === 'Refused' ? null : String(error.stack).split('\n').slice(0, 3).join(' ') };
}
console.log(JSON.stringify(answer));

function native(files) {
  const app = join(dirname(process.argv[2]), 'app');
  executable(lower(files, job.name).ir, app);
  const ran = spawnSync(app, job.arguments, { argv0: 'program', env: job.variables, input: job.input === null ? '' : readFileSync(job.input), maxBuffer: 1 << 28, timeout: 120000 });
  writeFileSync(job.output, ran.stdout);
  return { status: ran.status, reason: ran.signal };
}
