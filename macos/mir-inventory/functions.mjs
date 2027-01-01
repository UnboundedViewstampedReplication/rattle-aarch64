// SPDX-License-Identifier: Apache-2.0
// Prints one MIR file's functions and declarations in the file's order: kind, name, the digest of its
// bytes, and where they lie in the file.
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { Items } from '../mir/read.mjs';

const file = readFileSync(process.argv[2]);
const items = new Items([{ name: process.argv[2], bytes: file }]);
const listed = (kind, table) => [...table.values()].map((item) =>
  [kind, item.name, createHash('sha256').update(item.bytes).digest('hex'),
    item.bytes.byteOffset - file.byteOffset, item.bytes.length]);
console.log(JSON.stringify([...listed('function', items.functions), ...listed('declaration', items.declarations)]));
