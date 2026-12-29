// SPDX-License-Identifier: Apache-2.0
// What the tests here share: a native build of a fixture, and a page in a
// headless Chrome with a fresh profile of its own.
import { execFileSync, spawn, spawnSync } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { constants, tmpdir } from 'node:os';
import { dirname, extname, join, normalize, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { kit } from './build.mjs';

export const here = dirname(fileURLToPath(import.meta.url));
export const scratch = () => mkdtempSync(join(tmpdir(), 'rattle-test-'));

export function check(name, condition, detail = '') {
  if (!condition) { console.error(`FAIL ${name}${detail ? `: ${detail}` : ''}`); process.exit(1); }
  console.log(`ok   ${name}`);
}

// A build checks proofs unless --unproved says not to; a kit from before that knows no such word.
export function unproved(prefix = kit()) {
  return execFileSync(join(prefix, 'bin/rattle-mac'), ['--help'], { encoding: 'utf8' }).includes('--unproved') ? ['--unproved'] : [];
}

// Builds with the installed Mac command and runs the executable, in a folder
// that holds `files`. Returns the files named in `keep` too.
export function native(source, { input, args = [], files = {}, keep = [] } = {}) {
  const dir = scratch();
  try {
    const app = join(dir, 'app');
    execFileSync(join(kit(), 'bin/rattle-mac'), [resolve(source), '-o', app, ...unproved()], { cwd: dir, stdio: 'pipe' });
    for (const [name, text] of Object.entries(files)) writeFileSync(join(dir, name), text);
    const ran = spawnSync(app, args, { input: input ?? '', cwd: dir, maxBuffer: 1 << 28 });
    // A program that a signal stops has the shell's status for it.
    return { status: ran.status ?? 128 + constants.signals[ran.signal], stdout: String(ran.stdout), stderr: String(ran.stderr), files: Object.fromEntries(keep.map((name) => [name, existsSync(join(dir, name)) ? readFileSync(join(dir, name), 'utf8') : null])) };
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

const CHROME = process.env.CHROME ?? '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const MIME = { '.mjs': 'text/javascript', '.js': 'text/javascript', '.html': 'text/html', '.wasm': 'application/wasm', '.json': 'application/json', '.css': 'text/css' };

// Serves this folder, plus `pages` (path to bytes) in memory. Calls `drive`
// with the page's address and a promise for what the page posts to /result.
export async function serve(pages, drive) {
  const log = [];
  let report;
  const result = new Promise((done) => { report = done; });
  const server = createServer((request, response) => {
    const path = decodeURIComponent(new URL(request.url, 'http://x').pathname).slice(1);
    if (request.method === 'POST') {
      const parts = [];
      request.on('data', (d) => parts.push(d));
      request.on('end', () => { response.end(); report(JSON.parse(Buffer.concat(parts))); });
      return;
    }
    log.push(path);
    let body = pages[path];
    const file = join(here, normalize(path));
    if (body === undefined && file.startsWith(here) && existsSync(file)) body = readFileSync(file);
    if (body === undefined) { response.writeHead(404); response.end(); return; }
    response.writeHead(200, { 'content-type': MIME[extname(path)] ?? 'application/octet-stream', 'cache-control': 'no-store' });
    response.end(body);
  });
  await new Promise((done) => server.listen(0, '127.0.0.1', done));
  try {
    return await drive(`http://127.0.0.1:${server.address().port}/`, result, log);
  } finally {
    server.closeAllConnections();
    server.close();
  }
}

// A browser of its own on a fresh profile folder, gone after `work`.
async function browse(program, args, profile, work) {
  const browser = spawn(program, args, { stdio: 'ignore', detached: true });
  const closed = new Promise((done) => browser.on('exit', done));
  try {
    return await work(profile);
  } finally {
    // The whole group, as the browser's helpers write to the profile too.
    try { process.kill(-browser.pid, 'SIGKILL'); } catch {}
    await closed;
    for (let tries = 0; ; tries++) {
      try { rmSync(profile, { recursive: true, force: true }); break; }
      catch (error) { if (tries > 50) throw error; await new Promise((done) => setTimeout(done, 100)); }
    }
  }
}

export async function chrome(url, work) {
  if (!existsSync(CHROME)) throw new Error('set CHROME to a Chrome or Chromium executable');
  const profile = scratch();
  return browse(CHROME, ['--headless=new', `--user-data-dir=${profile}`, '--no-first-run', '--no-default-browser-check', '--disable-gpu', '--disable-background-networking', '--remote-debugging-port=0', url], profile, work);
}

const FIREFOX = process.env.FIREFOX ?? '/Applications/Firefox.app/Contents/MacOS/firefox';
// Nothing but this computer: a proxy that isn't there takes every other address.
const PREFERENCES = {
  'network.proxy.type': 1, 'network.proxy.http': '127.0.0.1', 'network.proxy.http_port': 9,
  'network.proxy.ssl': '127.0.0.1', 'network.proxy.ssl_port': 9, 'network.proxy.no_proxies_on': '127.0.0.1',
  'datareporting.healthreport.uploadEnabled': false, 'datareporting.policy.dataSubmissionEnabled': false,
  'toolkit.telemetry.reportingpolicy.firstRun': false, 'browser.shell.checkDefaultBrowser': false,
  'app.update.disabledForTesting': true, 'browser.aboutwelcome.enabled': false,
};

export async function firefox(url, work) {
  if (!existsSync(FIREFOX)) throw new Error('set FIREFOX to a Firefox executable');
  const profile = scratch();
  writeFileSync(join(profile, 'user.js'), Object.entries(PREFERENCES).map(([k, v]) => `user_pref(${JSON.stringify(k)}, ${JSON.stringify(v)});`).join('\n'));
  return browse(FIREFOX, ['--headless', '--no-remote', '--profile', profile, url], profile, work);
}

export const within = (milliseconds, promise, what) => {
  let timer;
  return Promise.race([promise, new Promise((_, fail) => { timer = setTimeout(() => fail(new Error(`${what} took over ${milliseconds} ms`)), milliseconds); })]).finally(() => clearTimeout(timer));
};

// Opens a page that posts its result, and returns it.
export function inBrowser(pages, start, timeout = 60000) {
  return serve(pages, (base, result) => chrome(base + start, () => within(timeout, result, `the page ${start}`)));
}
