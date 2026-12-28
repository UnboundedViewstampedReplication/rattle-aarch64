// SPDX-License-Identifier: Apache-2.0
// The built front end and library for the tests, and the pages that serve them.
import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { libraryFiles } from '../build.mjs';
import { compile } from '../compile.mjs';
import { ASSETS } from './session.mjs';

export const front = new URL('.', import.meta.url).pathname;

// Builds `front.wasm` and the library in `folder`, or reuses what is there.
// The front end's own crates are compiled by the installed compiler.
export function build(folder) {
  const step = (command, args) => execFileSync(command, args, { stdio: ['ignore', 'inherit', 'inherit'], maxBuffer: 1 << 28 });
  if (!existsSync(join(folder, 'files.json'))) step('python3', ['-I', join(front, 'build.py'), folder]);
  if (!existsSync(join(folder, 'front.wasm'))) {
    const list = JSON.parse(readFileSync(join(folder, 'files.json')));
    const names = new Set(list.map(([name]) => name));
    const files = [...libraryFiles().filter((f) => !names.has(f.name)), ...list.map(([name, path]) => ({ name, bytes: readFileSync(path) }))];
    writeFileSync(join(folder, 'front.wasm'), compile(files, 'front', [], { trapThreads: true }).wasm);
  }
  step(process.execPath, ['--stack-size=8000', join(front, 'library.mjs'), folder]);
}

export const assetPath = (folder, name) => (name === 'front.wasm' ? join(folder, name) : join(folder, 'library', name));

export const assetPages = (folder) => Object.fromEntries(ASSETS.map((name) => [`assets/${name}`, readFileSync(assetPath(folder, name))]));
