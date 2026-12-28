// SPDX-License-Identifier: Apache-2.0
// MIR files to a WebAssembly module. No file system here: see rattle-wasm.mjs.
import { Items, refuse } from './read.mjs';
import { Program } from './program.mjs';
import { emit } from './wasm.mjs';

// `files` are {name, bytes}; `crate` is the program's own, and `entries` names
// its functions to export. With none, `main` is exported.
export function compile(files, crate, entries = [], options = {}) {
  const program = new Program(new Items(files), options);
  const exports = new Map();
  for (const name of entries.length ? entries : ['main']) {
    const id = program.items.named(`${crate}::${name}`);
    const item = program.items.function(id);
    if (item.value.generics.count) refuse(`${item.name} is generic, so it can't be exported`);
    exports.set(name, program.instance(id, []));
  }
  program.complete();
  return { wasm: emit(program, exports), program };
}
