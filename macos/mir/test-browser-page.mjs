#!/usr/bin/env node
// SPDX-License-Identifier: Apache-2.0
// test-browser-page.mjs [FOLDER]: the page in headless Chrome and Firefox, in a
// view 360 pixels wide. It fetches nothing of the compiler before the first
// run, each file once, stops an endless loop after its first output, then runs
// a changed text, and never scrolls sideways.
import { mkdirSync, readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { assetPages, build } from './front/testing.mjs';
import { ASSETS } from './front/session.mjs';
import { check, chrome, firefox, here, scratch, serve, within } from './testing.mjs';

const folder = process.argv[2] ? resolve(process.argv[2]) : scratch();
mkdirSync(folder, { recursive: true });
build(folder);

const long = 'a'.repeat(400);
const sources = {
  loop: '#![dialect(Rust)]\n\nfn main() {\n    println!("first");\n    loop {}\n}\n',
  changed: `#![dialect(Rust)]\n\nfn main() {\n    println!("second {}", 6 * 7);\n    println!("${long}");\n}\n`,
};
const assets = Object.fromEntries(Object.entries(assetPages(folder)).map(([name, bytes]) => [`front/${name}`, bytes]));
const pages = { ...assets, 'sources.json': JSON.stringify(sources), 'test-page.html': readFileSync(join(here, 'front/test-page.html')) };

for (const [name, browser] of [['Chrome', chrome], ['Firefox', firefox]]) {
  const { report, log } = await serve(pages, async (base, result, log) => ({ report: await browser(base + 'test-page.html', () => within(600000, result, `${name}'s page`)), log }));
  check(`${name}: the page ran in a view ${report.width} pixels wide`, !report.error && report.width <= 360, report.error);
  const mark = log.indexOf('mark-before-first-run');
  const early = log.slice(0, mark).filter((path) => path.startsWith('front/assets/'));
  check(`${name}: nothing of the compiler is fetched before the first run`, mark > 0 && early.length === 0, early.join(' '));
  const fetches = ASSETS.map((asset) => log.filter((path) => path === `front/assets/${asset}`).length);
  check(`${name}: each of the ${ASSETS.length} files is fetched once over two runs`, fetches.every((n) => n === 1), fetches.join(' '));
  check(`${name}: an endless loop stops after its first output`, report.running === 'running' && report.stopped === 'first\n', JSON.stringify([report.running, report.stopped]));
  check(`${name}: the changed text then runs alone`, report.state === 'ended with status 0' && report.output === `second 42\n${long}\n`, JSON.stringify([report.state, report.output.slice(0, 200)]));
  check(`${name}: no sideways scrolling`, report.sideways <= 0, `${report.sideways}`);
  check(`${name}: control: an unwrapped line would scroll by ${report.control} pixels`, report.control > 0);
}
