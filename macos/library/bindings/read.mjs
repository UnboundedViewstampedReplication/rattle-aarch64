// SPDX-License-Identifier: Apache-2.0
// Resolve the types with the compiler, including aliases. Refuse erased layout information.
import { readFileSync } from 'node:fs';
import { Items } from '../../mir/read.mjs';

const [path, ...names] = process.argv.slice(2);
const mir = new Items([{ name: path, bytes: readFileSync(path) }]);
function scalar([kind, detail], where) {
  if (kind === 'int' || kind === 'float') return detail;
  if (kind === 'usize' || kind === 'isize' || kind === 'bool') return kind;
  throw new Error(where + ': unsupported MIR layout ' + [kind, detail].join(' ').trim()
    + ' (expected a scalar)');
}
function signature(name) {
  const { generics, parameters, result } = mir.function(mir.named(name)).value;
  if (generics.count) throw new Error(name + ': generic export');
  return {
    path: name,
    args: parameters.map((type, i) => scalar(type, name + ' parameter ' + (i + 1))),
    result: result[0] === 'unit' ? null : scalar(result, name + ' result'),
  };
}
try {
  console.log(JSON.stringify(names.map(signature)));
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}
