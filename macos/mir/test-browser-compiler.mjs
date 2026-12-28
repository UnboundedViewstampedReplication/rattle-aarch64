#!/usr/bin/env node
// SPDX-License-Identifier: Apache-2.0
// test-browser-compiler.mjs [FOLDER]: a source text that didn't exist before
// this run is compiled by the front end as WebAssembly, in Node and in a
// headless Chrome, and prints what the native compiler's build prints. FOLDER
// keeps the built front end between runs.
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { assetPages, assetPath, build } from './front/testing.mjs';
import { assetsFrom, compileSource, runModule } from './front/session.mjs';
import { check, here, inBrowser, native, scratch } from './testing.mjs';

const folder = process.argv[2] ? resolve(process.argv[2]) : scratch();
mkdirSync(folder, { recursive: true });
build(folder);

const seed = 5 + Math.floor(Math.random() * 1000);
const source = readFileSync(join(here, 'fixtures/fresh.rt'), 'utf8').replaceAll('SEED', String(seed));
const path = join(scratch(), 'fresh.rt');
writeFileSync(path, source);
const expected = native(path);
check(`native build of the fresh text (seed ${seed})`, expected.status === 0 && expected.stdout.includes(String(seed * seed)), expected.stderr);

const assets = await assetsFrom(async (name) => readFileSync(assetPath(folder, name)));
const built = await compileSource(assets, source);
check('Node: the front end as WebAssembly compiles it', built.kind === 'module', built.text);
const chunks = [];
const ran = await runModule(built.wasm, { onOutput: (stream, bytes) => { if (stream === 0) chunks.push(Buffer.from(bytes)); } });
const output = String(Buffer.concat(chunks));
check('Node: status and output match native', ran.status === expected.status && output === expected.stdout, `${ran.status} ${output}`);

const pages = { ...assetPages(folder), 'fresh.rt': source, 'test-compile.html': readFileSync(join(here, 'front/test-compile.html')) };
const report = await inBrowser(pages, 'test-compile.html', 600000);
check('Chrome: status and output match native', report.status === 0 && report.output === expected.stdout, JSON.stringify(report).slice(0, 2000));

// Control: a changed text gives the compiler's own diagnostic, not a module.
const wrong = await compileSource(assets, source.replace('side * side', 'side * true'));
check('control: a type error is the compiler\'s diagnostic', wrong.kind === 'compile' && /mismatched|expected/.test(wrong.text), `${wrong.kind} ${wrong.text.slice(0, 500)}`);
