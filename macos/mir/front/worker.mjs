// SPDX-License-Identifier: Apache-2.0
// Compiles and runs off the page's thread, so that the page can stop it.
import { compileSource, runModule } from './session.mjs';

let assets;
self.onmessage = async ({ data }) => {
  if (data.type === 'assets') { assets = data.assets; return; }
  try {
    const built = await compileSource(assets, data.source);
    self.postMessage({ type: 'compiled', kind: built.kind, text: built.text ?? '' });
    if (built.kind !== 'module') return;
    const decoders = [new TextDecoder(), new TextDecoder()];
    const ended = await runModule(built.wasm, {
      input: data.input,
      onOutput: (stream, bytes) => self.postMessage({ type: 'output', stream, text: decoders[stream].decode(bytes, { stream: true }) }),
    });
    self.postMessage({ type: 'ended', ...ended });
  } catch (error) {
    self.postMessage({ type: 'failed', text: String(error) });
  }
};
