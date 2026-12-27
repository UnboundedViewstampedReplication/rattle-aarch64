// SPDX-License-Identifier: Apache-2.0
// Gets the MIR that a back end reads: it runs the installed compiler's `mir`
// step on a program and on the standard library's sources.
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, renameSync, rmSync } from 'node:fs';
import { homedir, tmpdir } from 'node:os';
import { basename, dirname, join, resolve } from 'node:path';

export const LIBRARY = {
  core: [], os: ['core'], access: ['core', 'os'], global: ['core'], alloc: ['core', 'global'],
  heap: ['core', 'access', 'os'], std: ['core', 'access', 'alloc', 'global', 'heap', 'os'],
};

export function kit() {
  const found = process.env.RATTLE_KIT ?? join(homedir(), '.local/share/rattle/current');
  if (!existsSync(join(found, 'bin/rattle-host'))) throw new Error('set RATTLE_KIT to the installed compiler\'s folder (it has bin/rattle-host)');
  return resolve(found);
}

function mir(prefix, name, root, dependencies, output, cwd) {
  const args = ['mir', '--crate-name', name, '--target', 'aarch64-linux', '--library-crates', Object.keys(LIBRARY).join(','), '--output', output];
  for (const d of dependencies) args.push('--interface', join(prefix, `lib/${d}.interface`), '--codegen-interface', join(prefix, `lib/${d}.codegen-interface`));
  args.push(root);
  execFileSync(join(prefix, 'bin/rattle-host'), args, { cwd, stdio: ['ignore', 'inherit', 'pipe'] });
}

// The library's MIR, made once for each compiler.
export function libraryFiles(prefix = kit()) {
  const hash = createHash('sha256').update(readFileSync(join(prefix, 'bin/rattle-host'))).digest('hex').slice(0, 16);
  const cache = process.env.RATTLE_MIR_CACHE ?? join(tmpdir(), `rattle-mir-${hash}`);
  mkdirSync(cache, { recursive: true });
  return Object.entries(LIBRARY).map(([name, dependencies]) => {
    const file = join(cache, `${name}.mir`);
    if (!existsSync(file)) {
      const part = `${file}.${process.pid}`;
      mir(prefix, name, join(prefix, `share/rattle/library/${name}/src/lib.rt`), dependencies, part, cache);
      renameSync(part, file);
    }
    return { name, bytes: readFileSync(file) };
  });
}

export const crateName = (source) => basename(source).replace(/\.rt$/, '').replace(/[^A-Za-z0-9_]/g, '_');

// One source file that uses `core` and `std`.
export function programFiles(source, prefix = kit()) {
  const name = crateName(source);
  const output = join(tmpdir(), `rattle-mir-${process.pid}-${name}.mir`);
  try {
    mir(prefix, name, basename(source), ['core', 'std'], output, dirname(resolve(source)));
    return { name, files: [...libraryFiles(prefix), { name, bytes: readFileSync(output) }] };
  } finally {
    rmSync(output, { force: true });
  }
}
