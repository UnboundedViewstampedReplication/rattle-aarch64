#!/usr/bin/env node
// SPDX-License-Identifier: Apache-2.0
// library.mjs FOLDER: with FOLDER/front.wasm, writes what the page needs of the
// standard library into FOLDER/library: each crate's interface, codegen
// interface and MIR, made by the front end itself.
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { CRATES, frontArguments, librarySources, runFront } from './drive.mjs';

const folder = process.argv[2];
const module = await WebAssembly.compile(readFileSync(join(folder, 'front.wasm')));
const out = join(folder, 'library');
mkdirSync(out, { recursive: true });
const files = librarySources();
for (const [name, below] of CRATES) {
  for (const step of ['interface', 'mir']) {
    const wanted = step === 'mir' ? [`${name}.mir`] : [`${name}.interface`, `${name}.rtc`];
    if (!wanted.every((f) => existsSync(join(out, f)))) {
      const started = Date.now();
      const done = await runFront(module, files, frontArguments(step, name, below, `/lib/${name}/src/lib.rt`));
      if (done.status !== 0) {
        console.error(`${step} ${name}: ${done.text}`);
        process.exit(1);
      }
      for (const f of wanted) writeFileSync(join(out, f), done.files.get(`/out/${f}`));
      console.log(`${step} ${name}: ${((Date.now() - started) / 1000).toFixed(0)} s`);
    }
    for (const f of wanted) files[`/out/${f}`] = readFileSync(join(out, f));
  }
}
