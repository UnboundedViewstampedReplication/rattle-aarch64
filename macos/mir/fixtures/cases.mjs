// SPDX-License-Identifier: Apache-2.0
// Calls each exported function as the native program's output says, and
// compares. Used in Node and in a page.
import { Host } from '../host.mjs';

export async function compare(wasm, expected) {
  const host = new Host();
  await host.load(wasm);
  const wrong = [];
  let cases = 0;
  for (const line of expected.trim().split('\n')) {
    const [name, a, b, value] = line.split(' ');
    const ended = host.call(name, BigInt.asIntN(64, BigInt(a)), BigInt.asIntN(64, BigInt(b)));
    const got = ended.status === 0 ? String(BigInt.asUintN(64, ended.value)) : String(ended.reason);
    cases++;
    if (got !== value) wrong.push(`${name}(${a}, ${b}) gave ${got}, natively ${value}`);
  }
  return { cases, wrong };
}
