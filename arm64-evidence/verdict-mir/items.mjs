// SPDX-License-Identifier: Apache-2.0
// items.mjs A.mir B.mir: compare two verdicts' MIR item by item. An item is a function or a declaration, with its id,
// which comes from its path. It says which items only one has, and which differ, by name.
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { newItems, readProgram } from '../../macos/mir/read.mjs';

const [a, b] = process.argv.slice(2).map((path) => {
  const bytes = new Uint8Array(readFileSync(path));
  const items = newItems();
  readProgram(bytes, items);
  return { items, limit: new DataView(bytes.buffer).getUint32(0, true), size: bytes.length };
});

const sha = (bytes) => createHash('sha256').update(bytes).digest('hex');
console.log(`limit ${a.limit} ${b.limit}; bytes ${a.size} ${b.size}`);
for (const kind of ['functions', 'declarations']) {
  const [x, y] = [a.items[kind], b.items[kind]];
  const name = (id) => (x.get(id) ?? y.get(id)).name ?? id.toString(16);
  const only = (one, other) => [...one.keys()].filter((id) => !other.has(id)).map(name).sort();
  const differ = [...x.keys()].filter((id) => y.has(id) && sha(x.get(id).bytes) !== sha(y.get(id).bytes))
    .map(name).sort();
  console.log(`${kind}: ${x.size} and ${y.size}; only first ${only(x, y).length}; only second ${only(y, x).length}; `
    + `differ ${differ.length}`);
  for (const [label, list] of [['first', only(x, y)], ['second', only(y, x)], ['differ', differ]]) {
    for (const item of list) console.log(`  ${label}\t${item}`);
  }
}
