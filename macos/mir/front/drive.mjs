// SPDX-License-Identifier: Apache-2.0
// Running the front end's module: what it's given and what it gives back. It
// works in Node and in a browser.
import { Host } from '../host.mjs';

// Each library crate with those below it.
export const CRATES = [
  ['core', []],
  ['os', ['core']],
  ['access', ['core', 'os']],
  ['global', ['core']],
  ['alloc', ['core', 'global']],
  ['heap', ['core', 'access', 'os']],
  ['std', ['core', 'access', 'alloc', 'global', 'heap', 'os']],
];
const LIBRARY = [...CRATES.map(([name]) => name), 'bump', 'arena'].join(',');

export function frontArguments(step, name, below, root) {
  const words = [step, '--crate-name', name, '--target', 'aarch64-linux', '--library-crates', LIBRARY, '--output', `/out/${name}.${step}`];
  if (step === 'interface') words.push('--codegen-output', `/out/${name}.rtc`);
  for (const dep of below) words.push('--interface', `/out/${dep}.interface`, '--codegen-interface', `/out/${dep}.rtc`);
  return [...words, root];
}

// The library's source files as the front end sees them. Node only.
export function librarySources() {
  const { readFileSync, readdirSync } = process.getBuiltinModule('node:fs');
  const at = new URL('../../../rattle/library/', import.meta.url).pathname;
  const files = {};
  for (const path of readdirSync(at, { recursive: true })) {
    if (path.endsWith('.rt')) files[`/lib/${path}`] = readFileSync(at + path);
  }
  return files;
}

export async function runFront(module, files, words) {
  const host = new Host({ files, args: ['front', ...words] });
  await host.load(module);
  const ended = host.call('main');
  const decoder = new TextDecoder();
  const text = host.output.flat().map((part) => decoder.decode(part)).join('');
  const status = ended.status === 'trap' ? 133 : ended.status || Number(ended.value ?? 0);
  return { status, text: ended.reason ? `${text}\n${ended.reason}` : text, files: host.files };
}
