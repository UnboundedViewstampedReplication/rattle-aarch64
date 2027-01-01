// SPDX-License-Identifier: Apache-2.0
// Print one function of the MIR files: node mir_function.mjs NAME FILE...
import { readFileSync } from 'node:fs';
import { Items } from '../mir/read.mjs';

const [name, ...files] = process.argv.slice(2);
const items = new Items(files.map((file) => ({ name: file, bytes: readFileSync(file) })));
const found = [...items.functions.values()].filter((item) => item.name === name);
if (found.length !== 1) {
  console.error(`${found.length} MIR functions are named ${name}`);
  process.exit(1);
}
const plain = (key, value) => (typeof value === 'bigint' ? value.toString() : value);
console.log(JSON.stringify(items.function(found[0].id).value, plain));
