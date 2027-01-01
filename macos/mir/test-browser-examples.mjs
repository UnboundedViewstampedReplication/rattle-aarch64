#!/usr/bin/env node
// SPDX-License-Identifier: Apache-2.0
// test-browser-examples.mjs [FOLDER]: 14 programs in a headless Chrome. Those
// that run end with the native build's status and output. Those that the
// compiler refuses give its message, never a status. A thread is refused by
// the module's writer.
import { spawnSync } from 'node:child_process';
import { mkdirSync, readFileSync, readdirSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { kit } from './build.mjs';
import { assetPages, build } from './front/testing.mjs';
import { check, here, inBrowser, native, scratch, unproved } from './testing.mjs';

const folder = process.argv[2] ? resolve(process.argv[2]) : scratch();
mkdirSync(folder, { recursive: true });
build(folder);

const examples = join(here, 'fixtures/examples');
const inputs = { echo: 'first\nsecond\nthird\n' };
const cases = readdirSync(examples).filter((f) => f.endsWith('.rt')).sort().map((file) => {
  const name = file.slice(0, -3);
  return { name, path: join(examples, file), source: readFileSync(join(examples, file), 'utf8'), input: inputs[name] ?? '' };
});
check(`${cases.length} examples`, cases.length === 14);

// What the native compiler says: the message of a refusal, or how a run ends.
for (const one of cases) {
  const out = join(scratch(), one.name);
  const compiled = spawnSync(join(kit(), 'bin/rattle-mac'), [one.path, '-o', out, ...unproved()], { encoding: 'utf8' });
  if (compiled.status !== 0) one.refusal = /^error: .*$/m.exec(compiled.stderr)?.[0] ?? compiled.stderr;
  else one.run = native(one.path, { input: one.input });
}

const pages = {
  ...assetPages(folder),
  'examples.json': JSON.stringify(cases.map(({ name, source, input }) => ({ name, source, input }))),
  'test-examples.html': readFileSync(join(here, 'front/test-examples.html')),
};
const report = await inBrowser(pages, 'test-examples.html', 900000);
check('the page ran them all', !report.error && Object.keys(report).length === cases.length, report.error);

const faults = [];
for (const { name, refusal, run } of cases) {
  const got = report[name];
  const shown = JSON.stringify(got).slice(0, 600);
  if (refusal) {
    check(`${name}: the compiler refuses it: ${refusal}`, got.kind === 'compile' && got.status === null && got.text.includes(refusal), shown);
  } else if (name === 'threads') {
    check(`${name}: refused before it runs: ${got.text}`, got.kind === 'refused' && got.status === null && /threads \(`spawn`\) aren't supported/.test(got.text) && run.status === 0, shown);
  } else {
    check(`${name}: status ${run.status}${got.fault ? ` (${got.fault})` : ''} and output as native`, got.kind === 'module' && got.status === run.status && got.output === run.stdout, `${shown}; native ${run.status} ${run.stdout.slice(0, 200)}`);
    if (got.fault) faults.push(name);
  }
}
check(`runtime faults, not refusals: ${faults.join(', ')}`, ['division', 'index', 'overflow', 'stack'].every((n) => faults.includes(n)));
