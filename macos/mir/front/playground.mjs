// SPDX-License-Identifier: Apache-2.0
// The page's side: fetches each asset once, on the first run, and keeps a
// worker that it can stop and replace.
import { assetsFrom } from './session.mjs';

export class Playground {
  constructor(base) {
    this.base = base;
    this.assets = null;
    this.worker = null;
    this.current = null;
  }

  async ready() {
    this.assets ??= assetsFrom(async (name) => {
      const response = await fetch(this.base + name);
      if (!response.ok) throw new Error(`can't fetch ${name}: ${response.status}`);
      return new Uint8Array(await response.arrayBuffer());
    });
    const assets = await this.assets;
    if (!this.worker) {
      this.worker = new Worker(new URL('./worker.mjs', import.meta.url), { type: 'module' });
      this.worker.postMessage({ type: 'assets', assets });
      this.worker.onmessage = ({ data }) => this.current?.message(data);
      this.worker.onerror = (event) => this.current?.message({ type: 'failed', text: event.message });
    }
  }

  // Resolves to {kind, text, output, errors, status, fault}. `kind` is
  // 'module' for a program that ran, or 'compile', 'refused', 'failed' or
  // 'stopped'. `onOutput` sees each piece of output as it comes.
  async run(source, { input = '', onOutput = null } = {}) {
    await this.ready();
    return new Promise((done) => {
      const report = { kind: '', text: '', output: '', errors: '', status: null, fault: null };
      const finish = () => { this.current = null; done(report); };
      this.current = {
        message: (data) => {
          if (data.type === 'compiled') { report.kind = data.kind; report.text = data.text; if (data.kind !== 'module') finish(); }
          else if (data.type === 'output') { report[data.stream ? 'errors' : 'output'] += data.text; onOutput?.(data.stream, data.text); }
          else if (data.type === 'ended') { report.status = data.status; report.fault = data.fault; finish(); }
          else { report.kind = 'failed'; report.text = data.text; finish(); }
        },
        stop: () => { report.kind = 'stopped'; finish(); },
      };
      this.worker.postMessage({ type: 'run', source, input });
    });
  }

  // Ends what runs. The next run gets a new worker and the same assets.
  stop() {
    this.worker?.terminate();
    this.worker = null;
    this.current?.stop();
  }
}
