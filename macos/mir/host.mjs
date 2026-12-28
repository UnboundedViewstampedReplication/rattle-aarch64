// SPDX-License-Identifier: Apache-2.0
// What a module from wasm.mjs runs on: its imports, with files and the standard
// streams kept in memory. It works in Node and in a browser, and it refuses a
// module that imports anything else.
import { ABORTS, refuse } from './read.mjs';
import { WIDE, SYSTEM_CALLS } from './wasm.mjs';

const PAGE = 65536;
const MAX_BYTES = 1 << 30;

export class Trap extends Error {
  constructor(reason) { super(reason); this.name = 'Trap'; this.reason = reason; }
}
class Exit { constructor(status) { this.status = status; } }

const NAMES = ['abort', 'map', 'unmap', 'remap', 'wide', 'fma32', 'fma64', 'f64_to_wide', 'wide_to_f64', ...SYSTEM_CALLS.map((n) => `syscall_${n}`)];

// The nearest number of `digits` binary digits to an integer, ties to even.
// Rounding once, so that it is also right for an f32.
function nearest(x, digits) {
  const size = x < 0n ? -x : x;
  const extra = BigInt(Math.max(0, size.toString(2).length - digits));
  let kept = size >> extra;
  const rest = size - (kept << extra), half = extra ? 1n << (extra - 1n) : 0n;
  if (extra && (rest > half || (rest === half && kept & 1n))) kept++;
  const result = Number(kept << extra);
  return x < 0n ? -result : result;
}

// A finite number as `mantissa * 2 ** exponent`.
function parts(x) {
  const view = new DataView(new ArrayBuffer(8));
  view.setFloat64(0, x);
  const bits = view.getBigUint64(0), exponent = Number((bits >> 52n) & 0x7ffn);
  const mantissa = (bits & ((1n << 52n) - 1n)) | (exponent ? 1n << 52n : 0n);
  return [bits >> 63n ? -mantissa : mantissa, (exponent || 1) - 1075];
}

// `a * b + c`, exact and then rounded once, to the nearest with ties to even,
// for a format of this precision and least exponent.
function fusedMultiplyAdd(a, b, c, precision, least) {
  if (![a, b, c].every(Number.isFinite)) return a * b + c;
  const [ma, ea] = parts(a), [mb, eb] = parts(b), [mc, ec] = parts(c);
  const low = Math.min(ea + eb, ec);
  const sum = ((ma * mb) << BigInt(ea + eb - low)) + (mc << BigInt(ec - low));
  if (sum === 0n) return a * b === 0 && c === 0 ? a * b + c : 0;
  let size = sum < 0n ? -sum : sum, exponent = low;
  const drop = Math.max(size.toString(2).length - precision, least - low);
  if (drop > 0) {
    const half = 1n << BigInt(drop - 1), rest = size & ((half << 1n) - 1n);
    size >>= BigInt(drop);
    if (rest > half || (rest === half && size & 1n)) size += 1n;
    exponent += drop;
  }
  // In two steps, as 2 ** exponent alone may be out of range.
  const first = Math.trunc(exponent / 2);
  const rounded = Number(size) * 2 ** first * 2 ** (exponent - first);
  const signed = sum < 0n ? -rounded : rounded;
  return precision === 24 ? Math.fround(signed) : signed;
}

export class Host {
  constructor({ stdin = new Uint8Array(), files = {}, onOutput = null, maxBytes = MAX_BYTES, args = ['program'], env = {} } = {}) {
    this.args = args;
    this.env = env;
    this.stdin = stdin;
    this.files = new Map(Object.entries(files));
    this.output = [[], []];
    this.onOutput = onOutput;
    this.maxBytes = maxBytes;
    this.free = [];
    this.open = new Map([[0, { bytes: stdin, at: 0 }], [1, { stream: 0 }], [2, { stream: 1 }]]);
    this.next = 3;
    this.clock = 0n;
  }
  get bytes() { return new Uint8Array(this.memory.buffer); }
  get view() { return new DataView(this.memory.buffer); }

  // Fresh zeroed pages, or 0 if there is no room.
  map(size) {
    // Sizes are unsigned, and a module passes them as signed numbers.
    const pages = Math.ceil(Number(BigInt.asUintN(64, BigInt(size))) / PAGE);
    if (pages === 0 || pages * PAGE > this.maxBytes) return 0n;
    for (let i = 0; i < this.free.length; i++) {
      const [at, count] = this.free[i];
      if (count < pages) continue;
      if (count === pages) this.free.splice(i, 1);
      else this.free[i] = [at + pages * PAGE, count - pages];
      this.bytes.fill(0, at, at + pages * PAGE);
      return BigInt(at);
    }
    const at = this.memory.buffer.byteLength;
    if (at + pages * PAGE > this.maxBytes) return 0n;
    try { this.memory.grow(pages); } catch { return 0n; }
    return BigInt(at);
  }
  unmap(at, size) { this.free.push([Number(at), Math.ceil(Number(size) / PAGE)]); }
  remap(at, size, wanted) {
    wanted = BigInt.asUintN(64, BigInt(wanted));
    const to = this.map(wanted);
    if (to === 0n) return 0n;
    const from = Number(at);
    this.bytes.copyWithin(Number(to), from, from + Math.min(Number(size), Number(wanted)));
    this.unmap(at, size);
    return to;
  }

  slice(at, size) {
    const from = Number(at), length = Number(size);
    if (from + length > this.memory.buffer.byteLength) throw new Trap('memory fault');
    return this.bytes.subarray(from, from + length);
  }

  // A path, ended by a zero byte.
  path(at) {
    const all = this.bytes;
    let end = Number(at);
    while (all[end]) end++;
    return new TextDecoder().decode(all.slice(Number(at), end));
  }

  // What the standard library reads: the 144 bytes of an x86-64 `struct stat`,
  // for a regular file with these bytes, or else for a pipe.
  status(at, bytes) {
    this.slice(at, 144).fill(0);
    const view = this.view, to = Number(at);
    view.setBigUint64(to + 16, 1n, true);
    view.setUint32(to + 24, bytes ? 0o100644 : 0o010600, true);
    view.setBigUint64(to + 48, BigInt(bytes?.length ?? 0), true);
    view.setBigUint64(to + 56, 4096n, true);
  }

  syscall(name, a) {
    switch (name) {
      case 'write': case 'report': {
        const [fd, at, size] = name === 'report' ? [2n, a[0], a[1]] : a;
        const file = this.open.get(Number(fd));
        if (!file) return -9n;
        const data = this.slice(at, size).slice();
        if (file.stream !== undefined) {
          this.output[file.stream].push(data);
          this.onOutput?.(file.stream, data);
        } else {
          if (!file.writable) return -9n;
          const length = Math.max(file.bytes.length, file.at + data.length);
          if (length > file.bytes.length) { const grown = new Uint8Array(length); grown.set(file.bytes); file.bytes = grown; this.files.set(file.path, grown); }
          file.bytes.set(data, file.at);
          file.at += data.length;
        }
        return BigInt(data.length);
      }
      case 'read': {
        const [fd, at, size] = a;
        const file = this.open.get(Number(fd));
        if (!file?.bytes) return -9n;
        const room = this.slice(at, size);
        const part = file.bytes.subarray(file.at, file.at + room.length);
        room.set(part);
        file.at += part.length;
        return BigInt(part.length);
      }
      case 'openat': {
        const [, pathAt, flags] = a;
        const path = this.path(pathAt);
        const access = Number(flags & 3n), create = !!(flags & 0o100n), truncate = !!(flags & 0o1000n);
        let bytes = this.files.get(path);
        if (bytes !== undefined && create && flags & 0o200n) return -17n;
        if (bytes === undefined && !create) return -2n;
        if (bytes === undefined || truncate) { bytes = new Uint8Array(); this.files.set(path, bytes); }
        const fd = this.next++;
        this.open.set(fd, { path, bytes, at: flags & 0o2000n ? bytes.length : 0, writable: access !== 0 });
        return BigInt(fd);
      }
      case 'open': return this.syscall('openat', [-100n, ...a]);
      case 'ftruncate': {
        const file = this.open.get(Number(a[0]));
        if (!file?.writable) return -22n;
        const bytes = new Uint8Array(Number(a[1]));
        bytes.set(file.bytes.subarray(0, bytes.length));
        file.bytes = bytes;
        this.files.set(file.path, bytes);
        return 0n;
      }
      case 'readv': case 'writev': {
        // Each entry is an address and a length.
        const [fd, list, count] = a;
        let total = 0n;
        for (let i = 0; i < Number(count); i++) {
          const at = Number(list) + 16 * i;
          const size = this.view.getBigUint64(at + 8, true);
          const done = this.syscall(name === 'readv' ? 'read' : 'write', [fd, this.view.getBigUint64(at, true), size]);
          if (done < 0n) return total || done;
          total += done;
          if (done < size) break;
        }
        return total;
      }
      case 'fstat': {
        const file = this.open.get(Number(a[0]));
        if (!file) return -9n;
        this.status(a[1], file.stream !== undefined ? null : file.bytes);
        return 0n;
      }
      case 'newfstatat': {
        const [, pathAt, at] = a;
        const bytes = this.files.get(this.path(pathAt));
        if (bytes === undefined) return -2n;
        this.status(at, bytes);
        return 0n;
      }
      case 'statx': {
        const [, pathAt, , , at] = a;
        const bytes = this.files.get(this.path(pathAt));
        if (bytes === undefined) return -2n;
        // Linux's `struct statx`: the basic fields, for a regular file.
        this.slice(at, 256).fill(0);
        const view = this.view, to = Number(at);
        view.setUint32(to, 0x7ff, true);
        view.setUint32(to + 4, 4096, true);
        view.setUint32(to + 16, 1, true);
        view.setUint16(to + 28, 0o100644, true);
        view.setBigUint64(to + 40, BigInt(bytes.length), true);
        return 0n;
      }
      case 'unlinkat': return this.files.delete(this.path(a[1])) ? 0n : -2n;
      case 'close': return this.open.delete(Number(a[0])) ? 0n : -9n;
      case 'lseek': {
        const [fd, offset, whence] = a;
        const file = this.open.get(Number(fd));
        if (!file?.bytes) return -29n;
        const base = [0, file.at, file.bytes.length][Number(whence)];
        if (base === undefined || base + Number(BigInt.asIntN(64, offset)) < 0) return -22n;
        file.at = base + Number(BigInt.asIntN(64, offset));
        return BigInt(file.at);
      }
      case 'getrandom': {
        const room = this.slice(a[0], a[1]);
        for (let i = 0; i < room.length; i += 65536) globalThis.crypto.getRandomValues(room.subarray(i, i + 65536));
        return a[1];
      }
      case 'clock_gettime': {
        this.clock += 1000n;
        const at = Number(a[1]);
        this.view.setBigInt64(at, this.clock / 1000000000n, true);
        this.view.setBigInt64(at + 8, this.clock % 1000000000n, true);
        return 0n;
      }
      case 'nanosleep': {
        const at = Number(a[0]);
        this.clock += this.view.getBigInt64(at, true) * 1000000000n + this.view.getBigInt64(at + 8, true);
        return 0n;
      }
      case 'exit_group': throw new Exit(Number(a[0] & 255n));
      default: return refuse(`the system call ${name}`);
    }
  }

  // 128-bit arithmetic on values in memory, 16 bytes each.
  wide(op, info, dst, a, b, c, d) {
    const signed = !!(info & 1), mode = (info >> 2) & 3, bits = info >> 8;
    const view = this.view;
    const raw = (at) => view.getBigUint64(at, true) | (view.getBigUint64(at + 8, true) << 64n);
    const fit = (x) => (signed ? BigInt.asIntN(bits, x) : BigInt.asUintN(bits, x));
    const x = fit(raw(a)), y = fit(raw(b));
    // A carry and a term, where the operation takes them.
    const z = fit(raw(c)), w = fit(raw(d));
    const put = (at, v) => { view.setBigUint64(at, BigInt.asUintN(64, v), true); view.setBigUint64(at + 8, BigInt.asUintN(64, v >> 64n), true); };
    const max = signed ? (1n << BigInt(bits - 1)) - 1n : (1n << BigInt(bits)) - 1n;
    const min = signed ? -(1n << BigInt(bits - 1)) : 0n;
    const clamp = (v) => (v > max ? max : v < min ? min : v);
    const arithmetic = (v) => put(dst, mode === 2 ? clamp(v) : fit(v));
    const name = WIDE[op];
    const unsigned = BigInt.asUintN(bits, x);
    const count = BigInt.asUintN(64, raw(b)) & BigInt(bits - 1);
    const boolean = (v) => { view.setUint8(dst, v ? 1 : 0); };
    switch (name) {
      case 'add': arithmetic(x + y); break;
      case 'sub': arithmetic(x - y); break;
      case 'mul': arithmetic(x * y); break;
      case 'div': if (y === 0n) throw new Trap('division by zero'); arithmetic(x / y); break;
      case 'rem': if (y === 0n) throw new Trap('division by zero'); arithmetic(x % y); break;
      case 'and': put(dst, fit(x & y)); break;
      case 'or': put(dst, fit(x | y)); break;
      case 'xor': put(dst, fit(x ^ y)); break;
      case 'not': put(dst, fit(~x)); break;
      case 'neg': put(dst, fit(-x)); break;
      case 'abs': put(dst, fit(x < 0n ? -x : x)); break;
      case 'shl': put(dst, fit(x << count)); break;
      case 'shr': put(dst, fit(x >> count)); break;
      case 'rotl': put(dst, fit((unsigned << count) | (unsigned >> (BigInt(bits) - count)))); break;
      case 'rotr': put(dst, fit((unsigned >> count) | (unsigned << (BigInt(bits) - count)))); break;
      case 'eq': boolean(x === y); break;
      case 'ne': boolean(x !== y); break;
      case 'lt': boolean(x < y); break;
      case 'le': boolean(x <= y); break;
      case 'gt': boolean(x > y); break;
      case 'ge': boolean(x >= y); break;
      case 'cmp': view.setInt8(dst, x > y ? 1 : x < y ? -1 : 0); break;
      case 'min': put(dst, x < y ? x : y); break;
      case 'max': put(dst, x > y ? x : y); break;
      case 'ctlz': put(dst, BigInt(unsigned === 0n ? bits : bits - unsigned.toString(2).length)); break;
      case 'cttz': put(dst, BigInt(unsigned === 0n ? bits : (unsigned & -unsigned).toString(2).length - 1)); break;
      case 'ctpop': put(dst, BigInt(unsigned.toString(2).replaceAll('0', '').length)); break;
      case 'bswap': case 'bitreverse': {
        const unit = name === 'bswap' ? 8 : 1;
        let v = 0n;
        for (let i = 0; i < bits; i += unit) v = (v << BigInt(unit)) | ((unsigned >> BigInt(i)) & ((1n << BigInt(unit)) - 1n));
        put(dst, fit(v));
        break;
      }
      case 'cast': {
        // Here the info has the source's sign and the target's width, and b
        // says whether the target is signed.
        const toSigned = raw(b) === 1n;
        const source = signed ? BigInt.asIntN(128, raw(a)) : BigInt.asUintN(128, raw(a));
        let v = source;
        if (mode === 2) {
          const hi = (1n << BigInt(bits - (toSigned ? 1 : 0))) - 1n, lo = toSigned ? -(1n << BigInt(bits - 1)) : 0n;
          v = source > hi ? hi : source < lo ? lo : source;
        }
        put(dst, toSigned ? BigInt.asIntN(bits, v) : BigInt.asUintN(bits, v));
        break;
      }
      case 'overflowing_add': case 'overflowing_sub': case 'overflowing_mul': {
        const v = name === 'overflowing_add' ? x + y + z : name === 'overflowing_sub' ? x - y - z : x * y;
        put(dst, fit(v));
        view.setUint8(dst + 16, fit(v) === v ? 0 : 1);
        break;
      }
      case 'widening_mul': {
        const v = x * y + z + w;
        put(dst, BigInt.asUintN(bits, v));
        put(dst + 16, fit(v >> BigInt(bits)));
        break;
      }
      default: refuse(`the wide operation ${name}`);
    }
    return 0;
  }

  // The program's arguments and environment, as the runtime lays them out: the
  // strings, then `argv` and `envp`, each with its null, and six bounds.
  inputs(bounds) {
    const encode = (list) => list.map((text) => new TextEncoder().encode(`${text}\0`));
    const args = encode(this.args), env = encode(Object.entries(this.env).map(([name, value]) => `${name}=${value}`));
    const size = (list) => list.reduce((n, s) => n + s.length, 0);
    const strings = size(args) + size(env), pointers = (strings + 7) & ~7;
    const start = Number(this.map(pointers + 8 * (args.length + env.length + 2)));
    let at = start, pointer = start + pointers;
    const write = (list) => {
      for (const s of list) {
        this.bytes.set(s, at);
        this.view.setBigUint64(pointer, BigInt(at), true);
        at += s.length;
        pointer += 8;
      }
    };
    const argv = pointer;
    write(args);
    const variables = at;
    pointer += 8;
    const envp = pointer;
    write(env);
    pointer += 8;
    [start, variables, at, argv, envp, pointer].forEach((bound, n) => this.view.setBigUint64(bounds + 8 * n, BigInt(bound), true));
  }

  imports() {
    const env = {
      abort: (code) => { throw new Trap(code === ABORTS.length ? 'deadlock' : ABORTS[code] === 'user' ? 'abort' : ABORTS[code]); },
      map: (size) => this.map(size),
      unmap: (at, size) => this.unmap(at, size),
      remap: (at, size, wanted) => this.remap(at, size, wanted),
      wide: (...args) => this.wide(...args),
      f64_to_wide: (value, signed, dst) => {
        const max = signed ? (1n << 127n) - 1n : (1n << 128n) - 1n, min = signed ? -(1n << 127n) : 0n;
        let x = Number.isNaN(value) ? 0n : !Number.isFinite(value) ? (value > 0 ? max : min) : BigInt(Math.trunc(value));
        x = BigInt.asUintN(128, x > max ? max : x < min ? min : x);
        this.view.setBigUint64(dst, BigInt.asUintN(64, x), true);
        this.view.setBigUint64(dst + 8, x >> 64n, true);
      },
      wide_to_f64: (at, info) => {
        let x = this.view.getBigUint64(at, true) | (this.view.getBigUint64(at + 8, true) << 64n);
        if (info & 1) x = BigInt.asIntN(128, x);
        return nearest(x, info & 2 ? 24 : 53);
      },
      fma32: (a, b, c) => fusedMultiplyAdd(a, b, c, 24, -149),
      fma64: (a, b, c) => fusedMultiplyAdd(a, b, c, 53, -1074),
    };
    for (const name of SYSTEM_CALLS) env[`syscall_${name}`] = (...args) => this.syscall(name, args);
    return { env };
  }

  async load(bytes) {
    const module = bytes instanceof WebAssembly.Module ? bytes : await WebAssembly.compile(bytes);
    for (const i of WebAssembly.Module.imports(module)) {
      if (i.module !== 'env' || i.kind !== 'function' || !NAMES.includes(i.name)) refuse(`unknown import ${i.module}.${i.name}`);
    }
    const instance = await WebAssembly.instantiate(module, this.imports());
    this.memory = instance.exports.memory;
    this.exports = instance.exports;
    if (instance.exports.inputs) this.inputs(Number(instance.exports.inputs.value));
    return instance.exports;
  }

  // Runs an exported function, and says how it ended.
  call(name, ...args) {
    try {
      return { status: 0, value: this.exports[name](...args) };
    } catch (error) {
      if (error instanceof Exit) return { status: error.status };
      if (error instanceof Trap) return { status: 'trap', reason: error.reason };
      if (error instanceof RangeError) return { status: 'trap', reason: /call stack/.test(error.message) ? 'stack overflow' : 'memory fault' };
      if (error instanceof WebAssembly.RuntimeError) return { status: 'trap', reason: error.message };
      throw error;
    }
  }

  text(stream) {
    const parts = this.output[stream];
    const all = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
    parts.reduce((at, p) => { all.set(p, at); return at + p.length; }, 0);
    return new TextDecoder().decode(all);
  }
}
