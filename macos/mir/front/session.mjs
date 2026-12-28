// SPDX-License-Identifier: Apache-2.0
// One source text to a WebAssembly module, and a module's run. The front end
// checks and lowers the text to MIR, and compile.mjs writes the module. It
// works in Node and in a browser.
import { compile } from '../compile.mjs';
import { Host } from '../host.mjs';
import { CRATES, frontArguments, runFront } from './drive.mjs';

// The files of the library that a program needs, by name.
export const ASSETS = ['front.wasm', ...CRATES.flatMap(([name]) => [`${name}.interface`, `${name}.rtc`, `${name}.mir`])];

export async function assetsFrom(get) {
  const bytes = new Map(await Promise.all(ASSETS.map(async (name) => [name, await get(name)])));
  const files = {};
  for (const [name] of CRATES) for (const kind of ['interface', 'rtc']) files[`/out/${name}.${kind}`] = bytes.get(`${name}.${kind}`);
  return { front: await WebAssembly.compile(bytes.get('front.wasm')), files, mir: CRATES.map(([name]) => ({ name, bytes: bytes.get(`${name}.mir`) })) };
}

// {kind: 'module', wasm}, or {kind: 'compile', text} where the compiler says
// no, or {kind: 'refused', text} where the module's writer does.
export async function compileSource(assets, source) {
  const files = { ...assets.files, '/app.rt': new TextEncoder().encode(source) };
  const done = await runFront(assets.front, files, frontArguments('mir', 'app', CRATES.map(([name]) => name), '/app.rt'));
  if (done.status !== 0) return { kind: 'compile', text: done.text, status: done.status };
  try {
    const { wasm } = compile([...assets.mir, { name: 'app', bytes: done.files.get('/out/app.mir') }], 'app');
    return { kind: 'module', wasm };
  } catch (error) {
    if (error.name !== 'Refused') throw error;
    return { kind: 'refused', text: error.message };
  }
}

// Runs a module. `status` is what the native build's process would give: 132
// for a panic, 133 for the other faults.
export async function runModule(wasm, { input = '', onOutput = null } = {}) {
  const host = new Host({ stdin: new TextEncoder().encode(input), onOutput });
  await host.load(wasm);
  const ended = host.call('main');
  const status = ended.status === 'trap' ? (ended.reason === 'abort' ? 132 : 133) : ended.status || Number(ended.value ?? 0);
  return { status, fault: ended.status === 'trap' ? ended.reason : null };
}
