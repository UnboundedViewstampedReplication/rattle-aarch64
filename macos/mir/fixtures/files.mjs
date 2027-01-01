// SPDX-License-Identifier: Apache-2.0
// Runs a module with one file, `in`, in memory. Used in Node and in a page.
import { Host } from '../host.mjs';

export async function runWithInput(wasm, input) {
  const host = new Host({ files: { in: new TextEncoder().encode(input) } });
  await host.load(wasm);
  const ended = host.call('main');
  const out = host.files.get('out');
  return { status: ended.status, stdout: host.text(0), out: out ? new TextDecoder().decode(out) : null };
}
