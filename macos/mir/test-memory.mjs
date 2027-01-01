#!/usr/bin/env node
// SPDX-License-Identifier: Apache-2.0
// The module's memory and streams: a program that reads its input, keeps it on
// the heap and writes to its output, against the native program; the bounds of
// the allocator; and a module that imports something else.
import { join } from 'node:path';
import { programFiles } from './build.mjs';
import { compile } from './compile.mjs';
import { Host } from './host.mjs';
import { check, here, native } from './testing.mjs';

const input = 'the quick brown fox\njumps over the lazy dog\n';
const source = join(here, 'fixtures/streams.rt');
const { name, files } = programFiles(source);
const { wasm } = compile(files, name);

async function run(options) {
  const host = new Host({ stdin: new TextEncoder().encode(input), ...options });
  await host.load(wasm);
  const ended = host.call('main');
  return { host, ended, out: host.text(0), err: host.text(1) };
}

const expected = native(source, { input });
const full = await run({});
check('input read in pieces and written back as natively', expected.status === 0 && full.ended.status === 0 && full.out === expected.stdout, `${full.ended.status} ${full.ended.reason ?? ''}\n${full.out}${full.err}`);
check('an allocation past the limit is an error the program sees', full.out.includes('\nno room\n'));

const host = new Host();
await host.load(wasm);
const size = host.memory.buffer.byteLength;
check('allocator: nothing for zero bytes or past the limit', host.map(0) === 0n && host.map(1n << 40n) === 0n && host.memory.buffer.byteLength === size);
const block = Number(host.map(100));
host.bytes.fill(7, block, block + 65536);
host.unmap(block, 100);
const again = Number(host.map(100));
check('allocator: a returned page comes back zeroed, inside memory', again === block && again + 65536 <= host.memory.buffer.byteLength && host.bytes.subarray(again, again + 65536).every((x) => x === 0));
let fault = '';
try { host.slice(host.memory.buffer.byteLength - 4, 8); } catch (error) { fault = error.reason; }
check('a range past the end of memory is a fault', fault === 'memory fault');

// Controls.
const small = await run({ maxBytes: 24 << 20 });
check('control: with 24 MiB the same module stops on an allocation', small.ended.reason === 'heap overflow' && small.out.includes('\nno room\n') && !small.out.includes('\n1225\n'), JSON.stringify(small.ended));

// (module (import "env" "evil" (func)))
const other = new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0, 1, 4, 1, 0x60, 0, 0, 2, 12, 1, 3, 101, 110, 118, 4, 101, 118, 105, 108, 0, 0]);
let refusal = '';
try { await new Host().load(other); } catch (error) { refusal = error.message; }
check('control: an unknown import is refused by name', /unknown import env\.evil/.test(refusal), refusal);
