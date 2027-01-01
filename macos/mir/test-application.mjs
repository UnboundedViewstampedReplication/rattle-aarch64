#!/usr/bin/env node
// SPDX-License-Identifier: Apache-2.0
// A program that reads a file, allocates, and writes another: in Node and in a
// headless Chrome against the native program. Then three programs that the
// build has to refuse, each by name.
import { rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { programFiles } from './build.mjs';
import { compile } from './compile.mjs';
import { runWithInput } from './fixtures/files.mjs';
import { check, here, inBrowser, native, scratch } from './testing.mjs';

const input = 'pear\napple\nfig\nbanana\n';
const source = join(here, 'fixtures/files.rt');
const expected = native(source, { files: { in: input }, keep: ['out'] });
check('native build and run', expected.status === 0 && expected.files.out === '1 apple\n2 banana\n3 fig\n4 pear\n', expected.stderr);
const same = (got) => got.status === 0 && got.stdout === expected.stdout && got.out === expected.files.out;

const { name, files } = programFiles(source);
const { wasm } = compile(files, name);
const node = await runWithInput(wasm, input);
check('Node: status, output and the written file match native', same(node), JSON.stringify(node));
const page = await inBrowser({ 'fixtures/files.wasm': wasm, 'fixtures/in.txt': input }, 'fixtures/files.html');
check('Chrome: status, output and the written file match native', same(page), JSON.stringify(page));

const refused = [
  ['an import from C', /C function|foreign|`abs`/, 'unsafe extern "C" { fn abs(x: i32) -> i32; }\nfn main() { println!("{}", unsafe { abs(-1) }); }\n'],
  ['threads', /threads \(`spawn`\) aren't supported/, 'fn main() { let worker = std::thread::spawn(|| 1u32); println!("{}", worker.join().unwrap()); }\n'],
  ['a system call the host lacks', /system call `\w+` isn't supported/, 'fn main() { println!("{}", std::net::TcpListener::bind("127.0.0.1:0").is_ok()); }\n'],
];
const dir = scratch();
try {
  for (const [what, message, text] of refused) {
    const path = join(dir, 'refused.rt');
    writeFileSync(path, `#![dialect(Rust)]\n${text}`);
    let refusal = '';
    try {
      const program = programFiles(path);
      compile(program.files, program.name);
    } catch (error) { refusal = String(error.message); }
    check(`control: ${what} is refused at build: ${refusal}`, message.test(refusal), refusal);
  }
} finally {
  rmSync(dir, { recursive: true, force: true });
}
