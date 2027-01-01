// SPDX-License-Identifier: Apache-2.0
// MIR files to LLVM IR, and the IR to a Mac executable with runtime.c.
import { execFileSync } from 'node:child_process';
import { existsSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { emit, signature, symbol as named } from './llvm.mjs';
import { Items, refuse } from './read.mjs';
import { Program } from './program.mjs';

const here = dirname(fileURLToPath(import.meta.url));
export const LLVM = process.env.LLVM_BIN ?? '/opt/homebrew/opt/llvm/bin';

// The IR and the program. `entries` are functions of `crate` to export under
// their own names; `main` is always there.
export function lower(files, crate, entries = []) {
  const program = new Program(new Items(files));
  const found = (name) => {
    const item = program.items.function(program.items.named(`${crate}::${name}`));
    if (item.value.generics.count) refuse(`${item.name} is generic, so it can't be exported`);
    return program.instance(item.id, []);
  };
  const exports = new Map();
  for (const name of entries) exports.set(name, found(name));
  const main = found('main');
  program.complete();
  let ir = emit(program, exports);
  // `main` returns nothing, or the status.
  const { result, symbol } = entry(main);
  ir += `\ndeclare void @mir_start(i32, ptr)\ndefine i32 @main(i32 %argc, ptr %argv) {\n  call void @mir_start(i32 %argc, ptr %argv)\n` +
    (result === 'void' ? `  call void ${symbol}()\n  ret i32 0\n}\n` : `  %r = call ${result} ${symbol}()\n  %s = zext ${result} %r to i32\n  ret i32 %s\n}\n`);
  return { ir, program, main };
}

function entry(fn) { return { result: signature(fn).result, symbol: named(fn) }; }

export function executable(ir, output, { level = '2', objects = [] } = {}) {
  const clang = join(LLVM, 'clang');
  if (!existsSync(clang)) throw new Error('set LLVM_BIN to the folder of an LLVM that has clang');
  const dir = mkdtempSync(join(tmpdir(), 'rattle-llvm-'));
  try {
    writeFileSync(join(dir, 'program.ll'), ir);
    execFileSync(clang, [`-O${level}`, '-Wno-override-module', join(dir, 'program.ll'), join(here, 'runtime.c'), ...objects, '-o', resolve(output)], { stdio: ['ignore', 'pipe', 'pipe'] });
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}
