// SPDX-License-Identifier: Apache-2.0
// The typed program of program.mjs as a WebAssembly module, written byte by
// byte. Scalars of up to 64 bits are WebAssembly locals. Every other value
// lives in a slot of a stack in linear memory and is named by its address.
// Addresses are 64-bit values, as natively, and are cut to 32 bits on access.
import { blocks } from './cfg.mjs';
import { refuse, ABORTS } from './read.mjs';
import { scalarClass } from './program.mjs';

const I32 = 0x7f, I64 = 0x7e, F32 = 0x7d, F64 = 0x7c;
const CLASS = { i32: I32, i64: I64, f32: F32, f64: F64 };
const PAGE = 65536;
const STATICS_AT = 1024;
export const STACK_BYTES = 8 << 20;
export const SYSTEM_CALLS = ['read', 'write', 'report', 'exit_group', 'clock_gettime', 'nanosleep', 'openat', 'close', 'lseek', 'getrandom', 'fstat', 'newfstatat', 'open', 'ftruncate', 'readv', 'writev', 'statx', 'unlinkat'];
// The operations on wider numbers that the host does, on values in memory.
export const WIDE = ['add', 'sub', 'mul', 'div', 'rem', 'shl', 'shr', 'rotl', 'rotr', 'eq', 'ne', 'lt', 'le', 'gt', 'ge', 'cmp', 'min', 'max', 'and', 'or', 'xor', 'neg', 'not', 'abs', 'ctlz', 'cttz', 'ctpop', 'bswap', 'bitreverse', 'cast', 'overflowing_add', 'overflowing_sub', 'overflowing_mul', 'widening_mul'];
export const MODE = { strict: 0, wrapping: 1, saturating: 2, anynan: 1 };

class Bytes {
  constructor() { this.a = []; }
  byte(...b) { this.a.push(...b); return this; }
  u(n) { // unsigned LEB128
    let v = BigInt(n);
    do { let b = Number(v & 0x7fn); v >>= 7n; if (v) b |= 0x80; this.a.push(b); } while (v);
    return this;
  }
  s(n) { // signed LEB128
    let v = BigInt(n);
    for (;;) {
      const b = Number(v & 0x7fn); v >>= 7n;
      if ((v === 0n && !(b & 0x40)) || (v === -1n && (b & 0x40))) { this.a.push(b); return this; }
      this.a.push(b | 0x80);
    }
  }
  raw(bytes) { for (let i = 0; i < bytes.length; i++) this.a.push(bytes[i]); return this; }
  name(s) { const b = new TextEncoder().encode(s); return this.u(b.length).raw(b); }
  vec(items, write) { this.u(items.length); for (const x of items) write(this, x); return this; }
}

class Module {
  constructor(program) {
    this.program = program;
    this.types = [];
    this.typeKeys = new Map();
    this.imports = [];
    this.importKeys = new Map();
    this.helpers = [];
  }
  type(params, results) {
    const key = `${params}>${results}`;
    let index = this.typeKeys.get(key);
    if (index === undefined) { index = this.types.length; this.types.push({ params, results }); this.typeKeys.set(key, index); }
    return index;
  }
  import(name, params, results) {
    let index = this.importKeys.get(name);
    if (index === undefined) { index = this.imports.length; this.imports.push({ name, type: this.type(params, results) }); this.importKeys.set(name, index); }
    return index;
  }
}

const signature = (params, result) => {
  const resultClass = scalarClass(result);
  const list = resultClass === 'mem' ? [I32] : [];
  for (const p of params) {
    const c = scalarClass(p);
    if (c !== 'none') list.push(c === 'mem' ? I32 : CLASS[c]);
  }
  return [list, resultClass === 'mem' || resultClass === 'none' ? [] : [CLASS[resultClass]]];
};

class Body {
  constructor(module, fn) {
    this.m = module;
    this.fn = fn;
    this.code = new Bytes();
    const [params] = signature(fn.params, fn.result);
    this.paramCount = params.length;
    this.extra = [];
    this.free = new Map();
    this.frame = 0;
    this.locals = [];
    this.slots = [];
    // What `br` counts: one entry per open WebAssembly label, and whether MIR
    // counts it too.
    this.labels = [];
    this.resultClass = scalarClass(fn.result);
    this.fp = this.newLocal(I32);
    let next = this.resultClass === 'mem' ? 1 : 0;
    this.incoming = [];
    fn.params.forEach((type, i) => {
      const c = scalarClass(type);
      if (c === 'none') return;
      if (c === 'mem') this.incoming.push([i, next++]);
      else this.locals[i] = next++;
    });
  }
  newLocal(type) { this.extra.push(type); return this.paramCount + this.extra.length - 1; }
  temp(type) { return this.free.get(type)?.pop() ?? this.newLocal(type); }
  release(type, local) { if (!this.free.has(type)) this.free.set(type, []); this.free.get(type).push(local); }
  local(v) {
    if (this.locals[v] === undefined) this.locals[v] = this.newLocal(CLASS[scalarClass(this.fn.locals[v])]);
    return this.locals[v];
  }
  alloc(layout) {
    const align = Math.min(Math.max(layout.align, 1), 16);
    const at = Math.ceil(this.frame / align) * align;
    this.frame = at + layout.size;
    return at;
  }
  slot(v) {
    this.slots[v] ??= this.alloc(this.fn.locals[v].layout);
    return this.slots[v];
  }
  // Instructions.
  op(...b) { this.code.byte(...b); return this; }
  get(l) { return this.op(0x20).u(l); }
  set(l) { return this.op(0x21).u(l); }
  tee(l) { return this.op(0x22).u(l); }
  u(n) { this.code.u(n); return this; }
  s(n) { this.code.s(n); return this; }
  i32(n) { return this.op(0x41).s(BigInt.asIntN(32, BigInt(n))); }
  i64(n) { return this.op(0x42).s(BigInt.asIntN(64, BigInt(n))); }
  call(index) { return this.op(0x10).u(index); }
  host(name, params, results) { return this.call(this.m.import(name, params, results)); }
  memory(opcode, align, offset) { return this.op(opcode).u(align).u(offset); }
  copy() { return this.op(0xfc).u(10).u(0).u(0); }
  fill() { return this.op(0xfc).u(11).u(0); }
  frameAddress(offset) { this.get(this.fp); if (offset) this.i32(offset).op(0x6a); return this; }
  open(opcode, mir, result = 0x40) { this.op(opcode, result); this.labels.push(mir); }
  close() { this.labels.pop(); return this.op(0x0b); }
  trap(kind) { this.i32(kind).host('abort', [I32], []); return this.op(0x00); }

  // Pushes an operand of a scalar class.
  value(o) {
    const c = scalarClass(o.type);
    if (c === 'none') return this;
    if (c === 'mem') refuse(`a value of type ${this.m.program.types.name(o.type)} used as a number`);
    if (o.v !== undefined) return this.get(this.local(o.v));
    if (c === 'i32') return this.i32(o.type.signed ? BigInt.asIntN(o.type.bits, o.c) : o.c);
    if (c === 'i64') return this.i64(o.c);
    const buffer = new DataView(new ArrayBuffer(8));
    buffer.setBigUint64(0, o.c, true);
    this.op(c === 'f32' ? 0x43 : 0x44);
    for (let i = 0; i < (c === 'f32' ? 4 : 8); i++) this.op(buffer.getUint8(i));
    return this;
  }
  // Pushes the address of an operand that lives in memory.
  address(o) {
    if (o.v !== undefined) return this.frameAddress(this.slot(o.v));
    // A constant in memory: a 128-bit number's bits, and zeros elsewhere.
    const at = this.alloc(o.type.layout);
    this.frameAddress(at).i32(0).i32(o.type.layout.size).fill();
    for (let half = 0; o.c && half * 8 < Math.min(o.type.layout.size, 16); half++) {
      this.frameAddress(at + half * 8).i64(BigInt.asIntN(64, o.c >> BigInt(half * 64)));
      this.storeSized(8, 0);
    }
    return this.frameAddress(at);
  }
  // Loads or stores a scalar of a type at the i32 address on the stack.
  load(type, offset = 0) {
    switch (scalarClass(type)) {
      case 'i32': {
        const size = type.layout.size;
        return size === 1 ? this.memory(type.signed ? 0x2c : 0x2d, 0, offset) : size === 2 ? this.memory(type.signed ? 0x2e : 0x2f, 0, offset) : this.memory(0x28, 0, offset);
      }
      case 'i64': return this.memory(0x29, 0, offset);
      case 'f32': return this.memory(0x2a, 0, offset);
      case 'f64': return this.memory(0x2b, 0, offset);
      default: return refuse('a load of a value that isn\'t a number');
    }
  }
  store(type, offset = 0) {
    switch (scalarClass(type)) {
      case 'i32': {
        const size = type.layout.size;
        return this.memory(size === 1 ? 0x3a : size === 2 ? 0x3b : 0x36, 0, offset);
      }
      case 'i64': return this.memory(0x37, 0, offset);
      case 'f32': return this.memory(0x38, 0, offset);
      case 'f64': return this.memory(0x39, 0, offset);
      default: return refuse('a store of a value that isn\'t a number');
    }
  }
  storeSized(size, offset) { return this.memory(size === 1 ? 0x3a : size === 2 ? 0x3b : size === 4 ? 0x36 : 0x37, 0, offset); }
  // Writes an operand at base + offset, where `base` pushes an i32 address.
  write(base, offset, o) {
    const c = scalarClass(o.type);
    if (c === 'none') return;
    base();
    if (c === 'mem') {
      if (offset) this.i32(offset).op(0x6a);
      this.address(o).i32(o.type.layout.size).copy();
    } else this.value(o).store(o.type, offset);
  }
  // Sets local `v` from what is at the address that `from` pushes, plus offset.
  read(v, from, offset) {
    const type = this.fn.locals[v];
    const c = scalarClass(type);
    if (c === 'none') return;
    if (c === 'mem') {
      this.frameAddress(this.slot(v));
      from();
      if (offset) this.i32(offset).op(0x6a);
      this.i32(type.layout.size).copy();
    } else {
      from();
      this.load(type, offset).set(this.local(v));
    }
  }
  // Pushes the i32 address of a place.
  place(p) {
    this.value(p.base).op(0xa7);
    for (const step of p.steps) {
      if (step.offset !== undefined) {
        if (step.offset) this.i32(step.offset).op(0x6a);
      } else {
        this.value(step.index);
        if (scalarClass(step.index.type) === 'i64') this.op(0xa7);
        this.i32(step.stride).op(0x6c).op(0x6a);
      }
    }
    return this;
  }

  // Brings an i32 or i64 back to the range of a narrow type.
  normalize(type) {
    if (type.k !== 'int' || type.bits >= 32) return this;
    if (type.signed) return this.op(type.bits === 8 ? 0xc0 : 0xc1);
    return this.i32(type.bits === 8 ? 0xff : 0xffff).op(0x71);
  }
  // Converts the number on the stack between classes, keeping its value.
  resize(from, to, signed) {
    if (from === to) return this;
    if (from === 'i64' && to === 'i32') return this.op(0xa7);
    if (from === 'i32' && to === 'i64') return this.op(signed ? 0xac : 0xad);
    return refuse(`a conversion from ${from} to ${to}`);
  }

  // Calls the host for numbers that need more than 64 bits. Operands are
  // written into memory as 16 bytes each, and so is the result.
  wide(op, mode, type, operands, resultSize) {
    const at = this.alloc({ size: 16 * 5, align: 16 });
    // Four operands, with zero for each that the operation doesn't take.
    for (let i = operands.length; i < 4; i++) for (const half of [0, 8]) { this.frameAddress(at + 16 * (i + 1) + half).i64(0); this.storeSized(8, 0); }
    operands.forEach((o, i) => {
      const c = scalarClass(o.type);
      const to = at + 16 * (i + 1);
      if (c === 'mem') { this.frameAddress(to).address(o).i32(16).copy(); return; }
      this.frameAddress(to).value(o);
      if (c === 'i32') this.op(o.type.signed ? 0xac : 0xad);
      this.storeSized(8, 0);
      this.frameAddress(to).value(o);
      if (o.type.signed) { if (c === 'i32') this.op(0xac); this.i64(63).op(0x87); } else { this.op(0x1a).i64(0); }
      this.storeSized(8, 8);
    });
    const info = (type.signed ? 1 : 0) | (type.bits << 8) | (MODE[mode] << 2);
    this.i32(WIDE.indexOf(op)).i32(info).frameAddress(at).frameAddress(at + 16).frameAddress(at + 32).frameAddress(at + 48).frameAddress(at + 64);
    this.host('wide', [I32, I32, I32, I32, I32, I32, I32], [I32]);
    return at;
  }
  // The result of `wide` into local `v`.
  takeWide(v, at) { this.read(v, () => this.frameAddress(at), 0); }

  binary(v, [name, mode], a, b) {
    const to = this.fn.locals[v];
    const type = a.type;
    const c = scalarClass(type);
    if (c === 'none') {
      // Values of no size are equal.
      const value = { eq: 1, le: 1, ge: 1, ne: 0, lt: 0, gt: 0, cmp: 0 }[name] ?? refuse(`\`${name}\` on values of no size`);
      this.i32(value).set(this.local(v));
      return;
    }
    const compare = ['eq', 'ne', 'lt', 'le', 'gt', 'ge', 'cmp'].includes(name);
    if (c === 'mem') {
      this.op(); // operands go through memory
      const at = this.wide(name, mode ?? 'wrapping', type, [a, b]);
      this.op(0x1a);
      this.takeWide(v, at);
      return;
    }
    if (c === 'f32' || c === 'f64') { this.floatBinary(v, name, a, b, c); return; }
    const wide = c === 'i64';
    const signed = !!type.signed;
    const base = wide ? 0x7c : 0x6a; // add
    const rel = wide ? 0x51 : 0x46; // eq
    const REL = { eq: 0, ne: 1, lt: signed ? 2 : 3, gt: signed ? 4 : 5, le: signed ? 6 : 7, ge: signed ? 8 : 9 };
    const second = () => {
      this.value(b);
      const bc = scalarClass(b.type);
      if (bc !== c) this.resize(bc, c, b.type.signed);
    };
    const both = () => { this.value(a); second(); };
    if (name === 'cmp') {
      both(); this.op(rel + REL.gt); both(); this.op(rel + REL.lt).op(0x6b).set(this.local(v));
      return;
    }
    if (compare) { both(); this.op(rel + REL[name]).set(this.local(v)); return; }
    const bits = type.bits ?? (wide ? 64 : 32);
    if (mode === 'saturating' && (name === 'add' || name === 'sub' || name === 'mul')) {
      const at = this.wide(name, mode, type, [a, b]);
      this.op(0x1a);
      this.takeWide(v, at);
      return;
    }
    const simple = { add: 0, sub: 1, mul: 2, and: 0x83 - 0x7c, or: 0x84 - 0x7c, xor: 0x85 - 0x7c };
    if (name in simple) { both(); this.op(base + simple[name]).normalize(type); }
    else if (name === 'nand') { both(); this.op(base + 0x83 - 0x7c); if (wide) this.i64(-1).op(0x85); else this.i32(-1).op(0x73); this.normalize(type); }
    else if (name === 'div' || name === 'rem') {
      if (mode === 'saturating') { const at = this.wide(name, mode, type, [a, b]); this.op(0x1a); this.takeWide(v, at); return; }
      const op = base + (name === 'div' ? 3 : 5) + (signed ? 0 : 1);
      if (signed && name === 'div') {
        // MIN / -1 traps in WebAssembly and wraps natively.
        second(); wide ? this.i64(-1).op(0x51) : this.i32(-1).op(0x46);
        this.open(0x04, false, wide ? I64 : I32);
        wide ? this.i64(0) : this.i32(0); this.value(a).op(base + 1);
        this.op(0x05); both(); this.op(op);
        this.close(); this.normalize(type);
      } else { both(); this.op(op).normalize(type); }
    }
    else if (name === 'min' || name === 'max') {
      both(); both(); this.op(rel + (name === 'min' ? REL.lt : REL.gt)).op(0x1b);
    }
    else if (name === 'shl' || name === 'shr') {
      this.value(a); second();
      if (bits < 32) { this.i32(bits - 1).op(0x71); }
      this.op(base + (name === 'shl' ? 10 : signed ? 11 : 12)).normalize(type);
    }
    else if (name === 'rotl' || name === 'rotr') {
      if (bits >= 32) { both(); this.op(base + (name === 'rotl' ? 13 : 14)); }
      else {
        const left = name === 'rotl';
        const mask = bits === 8 ? 0xff : 0xffff;
        this.value(a).i32(mask).op(0x71); second(); this.i32(bits - 1).op(0x71).op(left ? 0x74 : 0x76);
        this.value(a).i32(mask).op(0x71).i32(0); second(); this.op(0x6b).i32(bits - 1).op(0x71).op(left ? 0x76 : 0x74);
        this.op(0x72).normalize(type);
      }
    }
    else refuse(`the operator \`${name}\` on integers isn't supported`);
    this.set(this.local(v));
    void to;
  }

  floatBinary(v, name, a, b, c) {
    const d = c === 'f64';
    const REL = { eq: 0, ne: 1, lt: 2, gt: 3, le: 4, ge: 5 };
    const both = () => this.value(a).value(b);
    const eq = d ? 0x61 : 0x5b;
    if (name in REL) { both(); this.op(eq + REL[name]).set(this.local(v)); return; }
    const arith = d ? 0xa0 : 0x92;
    const OPS = { add: 0, sub: 1, mul: 2, div: 3, minimum: 4, maximum: 5, copysign: 6 };
    if (name in OPS) { both(); this.op(arith + OPS[name]).set(this.local(v)); return; }
    if (name === 'min' || name === 'max') {
      // These ignore a NaN, unlike WebAssembly's.
      this.value(b);
      this.value(a);
      both(); this.op(arith + OPS[name === 'min' ? 'minimum' : 'maximum']);
      this.value(b).value(b).op(eq).op(0x1b);
      this.value(a).value(a).op(eq).op(0x1b);
      this.set(this.local(v));
      return;
    }
    refuse(`the operator \`${name}\` on floats isn't supported`);
  }

  unary(v, [name, mode, rounding], a) {
    const type = a.type;
    const c = scalarClass(type);
    if (c === 'mem') { const at = this.wide(name, mode ?? 'wrapping', type, [a]); this.op(0x1a); this.takeWide(v, at); return; }
    const local = this.local(v);
    if (c === 'f32' || c === 'f64') {
      const base = c === 'f64' ? 0x99 : 0x8b;
      if (name === 'isnan') { this.value(a).value(a).op(c === 'f64' ? 0x62 : 0x5c).set(local); return; }
      this.value(a);
      if (name === 'neg') this.op(base + 1);
      else if (name === 'abs') this.op(base);
      else if (name === 'sqrt') this.op(base + 6);
      else if (name === 'towhole' && rounding !== 'away') this.op(base + { up: 2, down: 3, zero: 4, even: 5 }[rounding]);
      else if (name === 'towhole') {
        // Halves go away from zero: add the number just under a half, with
        // the value's sign, and cut.
        const bits = new DataView(new ArrayBuffer(8));
        if (c === 'f64') bits.setFloat64(0, 0.49999999999999994, true); else bits.setFloat32(0, 0.4999999701976776, true);
        this.op(c === 'f64' ? 0x44 : 0x43, ...new Uint8Array(bits.buffer, 0, c === 'f64' ? 8 : 4));
        this.value(a).op(c === 'f64' ? 0xa6 : 0x98, c === 'f64' ? 0xa0 : 0x92, c === 'f64' ? 0x9d : 0x8f);
      }
      else if (name !== 'canonical') refuse(`\`${name}\` on floats isn't supported`);
      this.set(local);
      return;
    }
    const wide = c === 'i64';
    const bits = type.bits ?? (wide ? 64 : 32);
    const masked = () => { this.value(a); if (bits < 32) this.i32(bits === 8 ? 0xff : 0xffff).op(0x71); };
    // The count of an operation on an i64 is a u32.
    const narrowed = () => { if (wide && scalarClass(this.fn.locals[v]) === 'i32') this.op(0xa7); };
    switch (name) {
      case 'not':
        this.value(a);
        if (type.k === 'bool') this.op(0x45);
        else { wide ? this.i64(-1).op(0x85) : this.i32(-1).op(0x73); this.normalize(type); }
        break;
      case 'neg': wide ? this.i64(0) : this.i32(0); this.value(a).op(wide ? 0x7d : 0x6b).normalize(type); break;
      case 'abs':
        wide ? this.i64(0) : this.i32(0); this.value(a).op(wide ? 0x7d : 0x6b).normalize(type);
        this.value(a);
        this.value(a); wide ? this.i64(0) : this.i32(0); this.op(wide ? 0x53 : 0x48).op(0x1b);
        break;
      case 'ctlz': masked(); this.op(wide ? 0x79 : 0x67); if (bits < 32) this.i32(32 - bits).op(0x6b); narrowed(); break;
      case 'cttz': this.value(a); if (bits < 32) this.i32(1 << bits).op(0x72); this.op(wide ? 0x7a : 0x68); narrowed(); break;
      case 'ctpop': masked(); this.op(wide ? 0x7b : 0x69); narrowed(); break;
      case 'bswap': case 'bitreverse': {
        const at = this.wide(name, 'wrapping', type, [a]); this.op(0x1a);
        this.takeWide(v, at);
        return;
      }
      default: refuse(`the operator \`${name}\` isn't supported`);
    }
    this.set(local);
  }

  cast(v, kind, a, mode) {
    const to = this.fn.locals[v];
    const from = a.type;
    const tc = scalarClass(to), fc = scalarClass(from);
    if (tc === 'none') return;
    if (kind === 'bits') { this.transmute(v, a); return; }
    if (tc === 'mem' || fc === 'mem') {
      if (from.k === 'float') {
        // Saturating, as the native build's cast is.
        this.value(a);
        if (fc === 'f32') this.op(0xbb);
        this.i32(to.signed ? 1 : 0).frameAddress(this.slot(v)).host('f64_to_wide', [F64, I32, I32], []);
        return;
      }
      if (to.k === 'float') {
        this.address(a).i32((from.signed ? 1 : 0) | (tc === 'f32' ? 2 : 0)).host('wide_to_f64', [I32, I32], [F64]);
        if (tc === 'f32') this.op(0xb6);
        this.set(this.local(v));
        return;
      }
      // Sign of the source, width of the target.
      const info = { signed: from.signed, bits: to.bits };
      const at = this.wide('cast', kind === 'saturate' ? (to.signed ? 'saturating' : 'saturating') : 'wrapping', info, [a, { c: to.signed ? 1n : 0n, type: this.m.program.types.int('u32') }]);
      this.op(0x1a);
      this.takeWide(v, at);
      return;
    }
    this.value(a);
    const fromFloat = from.k === 'float', toFloat = to.k === 'float';
    if (!fromFloat && !toFloat) {
      if (kind === 'saturate') {
        // Compare in 64 bits, or unsigned where the source is a u64.
        this.resize(fc, 'i64', from.signed);
        const t = this.temp(I64);
        this.set(t);
        const bits = to.bits ?? 64;
        const max = (1n << BigInt(bits - (to.signed ? 1 : 0))) - 1n;
        const min = to.signed ? -(1n << BigInt(bits - 1)) : 0n;
        const fromMax = (1n << BigInt((from.bits ?? 64) - (from.signed ? 1 : 0))) - 1n;
        const fromMin = from.signed ? -(1n << BigInt((from.bits ?? 64) - 1)) : 0n;
        if (fromMax > max) { this.i64(max).get(t).get(t).i64(max).op(from.signed ? 0x55 : 0x56).op(0x1b).set(t); }
        if (fromMin < min) { this.i64(min).get(t).get(t).i64(min).op(0x53).op(0x1b).set(t); }
        this.get(t); this.release(I64, t);
        this.resize('i64', tc, false);
      } else this.resize(fc, tc, from.signed);
      this.normalize(to);
    } else if (fromFloat && toFloat) {
      if (from.bits === 64 && to.bits === 32) this.op(0xb6);
      else if (from.bits === 32 && to.bits === 64) this.op(0xbb);
    } else if (toFloat) {
      if (mode && mode !== 'anynan' && mode !== 'strict') refuse('a rounding mode on a cast to a float isn\'t supported');
      const base = to.bits === 32 ? 0xb2 : 0xb7;
      this.op(base + (fc === 'i64' ? 2 : 0) + (from.signed ? 0 : 1));
    } else {
      // Float to integer: saturate in the wider class, then clamp.
      const op = (tc === 'i64' ? 4 : 0) + (from.bits === 64 ? 2 : 0) + (to.signed ? 0 : 1);
      this.op(0xfc).u(op);
      if (to.bits < 32) {
        const max = (1 << (to.bits - (to.signed ? 1 : 0))) - 1;
        const min = to.signed ? -(1 << (to.bits - 1)) : 0;
        const t = this.temp(I32);
        this.set(t);
        this.i32(max).get(t).get(t).i32(max).op(to.signed ? 0x4a : 0x4b).op(0x1b).set(t);
        this.i32(min).get(t).get(t).i32(min).op(to.signed ? 0x48 : 0x49).op(0x1b);
        this.release(I32, t);
      }
    }
    this.set(this.local(v));
  }

  transmute(v, a) {
    const to = this.fn.locals[v];
    if (scalarClass(to) === 'none') return;
    const at = this.alloc({ size: Math.max(to.layout.size, a.type.layout.size), align: 16 });
    this.write(() => this.frameAddress(at), 0, a);
    this.read(v, () => this.frameAddress(at), 0);
  }

  assign(v, r) {
    const to = this.fn.locals[v];
    const c = scalarClass(to);
    switch (r[0]) {
      case 'use': this.move(v, r[1]); return;
      case 'binary': if (c !== 'none') this.binary(v, r[1], r[2], r[3]); return;
      case 'unary': if (c !== 'none') this.unary(v, r[1], r[2]); return;
      case 'cast': this.cast(v, r[1], r[2], r[3]); return;
      case 'construct': {
        const [, fields, tag] = r;
        if (c === 'none') return;
        if (c !== 'mem') {
          if (fields.length !== 1 || tag) refuse('a constructed number');
          this.move(v, fields[0].value);
          return;
        }
        // Build aside first if a field is the target itself.
        const aside = fields.some((f) => f.value.v === v);
        const at = aside ? this.alloc(to.layout) : this.slot(v);
        for (const f of fields) this.write(() => this.frameAddress(at), f.offset, f.value);
        if (tag && tag.size) {
          this.frameAddress(at);
          if (tag.size === 8) this.i64(tag.value); else this.i32(tag.value);
          this.storeSized(tag.size, tag.offset);
        }
        if (aside) this.frameAddress(this.slot(v)).frameAddress(at).i32(to.layout.size).copy();
        return;
      }
      case 'extract': this.read(v, () => this.address(r[1]), r[2]); return;
      case 'element': {
        const [, vector, index, stride] = r;
        this.read(v, () => {
          this.address(vector).value(index).op(0xa7).i32(stride).op(0x6c).op(0x6a);
        }, 0);
        return;
      }
      case 'variant': {
        const [, from, t] = r;
        const source = () => (from.value ? this.address(from.value) : this.place(from.place));
        const local = this.local(v);
        this.i32(t.untagged ?? 0).set(local);
        if (!t.size) return;
        const tag = this.temp(I64);
        source();
        this.memory(t.size === 1 ? 0x31 : t.size === 2 ? 0x33 : t.size === 4 ? 0x35 : 0x29, 0, t.offset).set(tag);
        for (const n of t.numbers) this.i32(n.index).get(local).get(tag).i64(n.tag).op(0x51).op(0x1b).set(local);
        this.release(I64, tag);
        return;
      }
      case 'load': this.read(v, () => this.place(r[1]), 0); return;
      case 'addressof': this.place(r[1]).op(0xad).set(this.local(v)); return;
      case 'static': if (c !== 'none') this.i64(BigInt(this.m.staticAt[r[1].index] + r[2])).set(this.local(v)); return;
      case 'function': this.i64(r[1].index + 1).set(this.local(v)); return;
      case 'table': this.i64(r[1] + 1).set(this.local(v)); return;
      case 'select': {
        const [, test, a, b] = r;
        if (c === 'none') return;
        if (c === 'mem') {
          this.frameAddress(this.slot(v)).address(a).address(b).value(test).op(0x1b).i32(to.layout.size).copy();
        } else this.value(a).value(b).value(test).op(0x1b).set(this.local(v));
        return;
      }
      case 'muladd': {
        // WebAssembly has no fused multiply and add, so the host rounds once.
        if (c !== 'f32' && c !== 'f64') refuse('a fused multiply and add on integers isn\'t supported');
        const type = c === 'f32' ? F32 : F64;
        this.value(r[1]).value(r[2]).value(r[3]);
        this.host(c === 'f32' ? 'fma32' : 'fma64', [type, type, type], [type]);
        this.set(this.local(v));
        return;
      }
      case 'syscall': {
        const [, name, args] = r;
        if (!SYSTEM_CALLS.includes(name)) {
          if (!this.m.program.trapThreads) refuse(`the system call \`${name}\` isn't supported`);
          this.trap(ABORTS.indexOf('user'));
          return;
        }
        for (const a of args) { this.value(a); const ac = scalarClass(a.type); if (ac === 'i32') this.op(a.type.signed ? 0xac : 0xad); }
        this.host(`syscall_${name}`, args.map(() => I64), [I64]);
        if (c === 'none') this.op(0x1a); else this.resize('i64', c, true).set(this.local(v));
        return;
      }
      case 'transmute': this.transmute(v, r[1]); return;
      case 'repeat': {
        const [, element, count, stride] = r;
        if (c !== 'mem' || scalarClass(element.type) === 'none') return;
        const at = this.alloc(to.layout);
        const i = this.temp(I32);
        this.i32(0).set(i);
        this.open(0x02, false); this.open(0x03, false);
        this.get(i).i32(count).op(0x4f).op(0x0d).u(1);
        this.write(() => this.frameAddress(at).get(i).i32(stride).op(0x6c).op(0x6a), 0, element);
        this.get(i).i32(1).op(0x6a).set(i).op(0x0c).u(0);
        this.close(); this.close();
        this.release(I32, i);
        this.frameAddress(this.slot(v)).frameAddress(at).i32(to.layout.size).copy();
        return;
      }
      case 'wide': {
        const [, op, args, offsets] = r;
        const type = args[0].type;
        const at = this.wide(op, 'wrapping', type, args);
        // The host writes the low half, then the high half or the flag.
        this.op(0x1a);
        offsets.forEach((field, n) => {
          const k = scalarClass(field.type);
          if (k === 'none') return;
          this.frameAddress(this.slot(v) + field.offset).frameAddress(at + 16 * n);
          if (k === 'mem') this.i32(field.type.layout.size).copy();
          else this.load(field.type).store(field.type);
        });
        return;
      }
      case 'intrinsic': this.intrinsic(v, r[1], r[2], r[3], r[4]); return;
      default: refuse(`the value \`${r[0]}\` isn't supported`);
    }
  }

  move(v, o) {
    const to = this.fn.locals[v];
    const c = scalarClass(to);
    if (c === 'none') return;
    if (c === 'mem') { this.frameAddress(this.slot(v)).address(o).i32(to.layout.size).copy(); return; }
    this.value(o).set(this.local(v));
  }

  intrinsic(v, name, args, type, op) {
    const set = () => { if (scalarClass(this.fn.locals[v]) === 'none') this.op(0x1a); else this.set(this.local(v)); };
    const address = (o) => this.value(o).op(0xa7);
    const asI64 = (o) => { this.value(o); if (scalarClass(o.type) === 'i32') this.op(o.type.signed ? 0xac : 0xad); };
    switch (name) {
      case 'offset': this.value(args[0]).value(args[1]).op(0x7c); set(); return;
      case 'distance': this.value(args[0]).value(args[1]).op(0x7d); set(); return;
      case 'addr': case 'expose': case 'with_exposed': this.value(args[0]); set(); return;
      case 'with_addr': this.value(args[1]); set(); return;
      case 'map_pages': asI64(args[0]); this.host('map', [I64], [I64]); set(); return;
      case 'unmap_pages': this.value(args[0]); asI64(args[1]); this.host('unmap', [I64, I64], []); return;
      case 'remap_pages': this.value(args[0]); asI64(args[1]); asI64(args[2]); this.host('remap', [I64, I64, I64], [I64]); set(); return;
      // There is one thread, so an atomic access is a plain one.
      case 'atomic_load': this.read(v, () => address(args[0]), 0); return;
      case 'atomic_store': this.write(() => address(args[0]), 0, args[1]); return;
      case 'swap': {
        const old = this.temp(CLASS[scalarClass(type)]);
        address(args[0]); this.load(type).set(old);
        this.write(() => address(args[0]), 0, args[1]);
        this.get(old); set();
        this.release(CLASS[scalarClass(type)], old);
        return;
      }
      case 'compare_exchange': {
        const k = scalarClass(type);
        const old = this.temp(CLASS[k]);
        address(args[0]); this.load(type).set(old);
        this.get(old).value(args[1]).op(k === 'i64' ? 0x51 : 0x46);
        this.open(0x04, false);
        this.write(() => address(args[0]), 0, args[2]);
        this.close();
        this.get(old); set();
        this.release(CLASS[k], old);
        return;
      }
      case 'fetch': {
        const k = scalarClass(type);
        const old = this.temp(CLASS[k]);
        address(args[0]); this.load(type).set(old);
        // The new value, by the same code as the operator.
        const l = this.fn.locals.length;
        this.fn.locals.push(type, type);
        this.locals[l] = old;
        this.binary(l + 1, op, { v: l, type }, args[1]);
        address(args[0]); this.get(this.local(l + 1)).store(type);
        this.get(old); set();
        return;
      }
      // A futex: nobody to wake, and nobody who could wake us.
      case 'wake': return;
      case 'wait': this.trap(ABORTS.length); return;
      case 'funnel_shl': case 'funnel_shr': refuse(`\`${name}\` isn't supported`); return;
      default: refuse(`the intrinsic \`${name}\` isn't supported`);
    }
  }

  statement(s) {
    switch (s[0]) {
      case 'assign': this.assign(s[1], s[2]); return;
      case 'store': this.write(() => this.place(s[1]), 0, s[2]); return;
      case 'bulk': {
        const [, v, op, [first, second, size]] = s;
        const address = (o) => this.value(o).op(0xa7);
        const length = () => { this.value(size); if (scalarClass(size.type) === 'i64') this.op(0xa7); };
        if (op === 'compare') {
          const i = this.temp(I32), n = this.temp(I32), a = this.temp(I32), b = this.temp(I32), r = this.temp(I32);
          address(first); this.set(a); address(second); this.set(b); length(); this.set(n);
          this.i32(0).set(i).i32(0).set(r);
          this.open(0x02, false); this.open(0x03, false);
          this.get(i).get(n).op(0x4f).op(0x0d).u(1);
          this.get(a).get(i).op(0x6a).memory(0x2d, 0, 0).get(b).get(i).op(0x6a).memory(0x2d, 0, 0).op(0x4b);
          this.get(a).get(i).op(0x6a).memory(0x2d, 0, 0).get(b).get(i).op(0x6a).memory(0x2d, 0, 0).op(0x49).op(0x6b).tee(r).op(0x0d).u(1);
          this.get(i).i32(1).op(0x6a).set(i).op(0x0c).u(0);
          this.close(); this.close();
          this.get(r).set(this.local(v));
          for (const t of [i, n, a, b, r]) this.release(I32, t);
          return;
        }
        address(first);
        if (op === 'fill') { this.value(second); length(); this.fill(); return; }
        address(second); length(); this.copy();
        return;
      }
      case 'call': this.doCall(s[1], s[2], s[3]); return;
      case 'storage': {
        const [, v, type, body] = s;
        const at = this.alloc(type.layout);
        this.frameAddress(at).op(0xad).set(this.local(v));
        for (const t of body) this.statement(t);
        return;
      }
      case 'switchtable': {
        const [, table, arms] = s;
        const emit = (i) => {
          if (i === arms.length) { this.op(0x00); return; }
          this.value(table).i64(arms[i].number + 1).op(0x51);
          this.open(0x04, false);
          for (const t of arms[i].body) this.statement(t);
          this.op(0x05);
          emit(i + 1);
          this.close();
        };
        emit(0);
        return;
      }
      case 'cond':
        this.value(s[1]);
        this.open(0x04, false);
        for (const t of s[2]) this.statement(t);
        if (s[3].length) { this.op(0x05); for (const t of s[3]) this.statement(t); }
        this.close();
        return;
      case 'switch': this.switch(s[1], s[2], s[3]); return;
      case 'block':
        this.open(0x02, true);
        for (const t of s[1]) this.statement(t);
        this.close();
        return;
      case 'loop':
        // Falling off the end starts again, and so does an exit to it.
        this.open(0x03, true);
        for (const t of s[1]) this.statement(t);
        this.op(0x0c).u(0);
        this.close();
        this.op(0x00);
        return;
      case 'exit': {
        let count = s[1];
        for (let depth = 0; depth < this.labels.length; depth++) {
          if (!this.labels[this.labels.length - 1 - depth]) continue;
          if (count-- === 0) { this.op(0x0c).u(depth); return; }
        }
        refuse('an exit from more blocks than there are');
        return;
      }
      case 'return': this.return(s[1]); return;
      case 'abort': this.trap(ABORTS.indexOf(s[1])); return;
      case 'unreachable': this.op(0x00); return;
      default: refuse(`the statement \`${s[0]}\` isn't supported`);
    }
  }

  // A body that can be entered in its middle, as a coroutine's is: its basic
  // blocks in a loop, each chosen by number.
  flat({ blocks: list, labels }) {
    const pc = this.temp(I32), n = list.length;
    this.i32(0).set(pc);
    this.open(0x03, false);
    for (let i = 0; i < n; i++) this.open(0x02, false);
    this.get(pc).op(0x0e).u(n);
    for (let i = 0; i < n; i++) this.u(i);
    this.u(0);
    list.forEach(({ code, end }, k) => {
      this.close();
      for (const s of code) this.statement(s);
      const again = (depth = 0) => this.op(0x0c).u(n - 1 - k + depth);
      const go = (to, depth = 0) => { this.i32(to).set(pc); again(depth); };
      const when = (test, to) => { test(); this.open(0x04, false); go(to, 1); this.close(); };
      switch (end[0]) {
        case 'jump': go(end[1]); break;
        case 'branch': when(() => this.value(end[1]), end[2]); go(end[3]); break;
        case 'switch': {
          const [, o, arms, other] = end;
          const mask = (1n << BigInt(o.type.bits ?? 8)) - 1n;
          for (const arm of arms) for (const key of arm.keys) when(() => this.equals(o, key & mask), arm.block);
          go(other);
          break;
        }
        case 'switchtable':
          for (const arm of end[2]) when(() => this.value(end[1]).i64(arm.number + 1).op(0x51), arm.block);
          go(end[3]);
          break;
        case 'resume': {
          const [, state, count] = end;
          for (const [label, block] of labels) if (label < count) when(() => this.equals(state, BigInt(label)), block);
          this.trap(ABORTS.indexOf('user'));
          break;
        }
        default: this.statement(end);
      }
    });
    this.close();
    this.release(I32, pc);
  }

  // Whether an integer has these bits.
  equals(o, bits) {
    const c = scalarClass(o.type);
    if (c === 'mem') refuse('a switch on a 128-bit integer isn\'t supported');
    this.value(o);
    if (c === 'i64') this.i64(bits).op(0x51);
    else this.i32(o.type.signed ? BigInt.asIntN(o.type.bits, bits) : bits).op(0x46);
  }

  switch(o, arms, otherwise) {
    const c = scalarClass(o.type);
    if (c === 'mem') refuse('a switch on a 128-bit integer isn\'t supported');
    const mask = (1n << BigInt(o.type.bits ?? 8)) - 1n;
    // Keys are the integer's bits.
    const test = (key) => {
      this.value(o);
      const bits = key & mask;
      if (c === 'i64') this.i64(bits).op(0x51);
      else this.i32(o.type.signed ? BigInt.asIntN(o.type.bits, bits) : bits).op(0x46);
    };
    // One block per arm, so that a long switch doesn't nest deeply.
    this.open(0x02, false);
    for (let i = arms.length - 1; i >= 0; i--) this.open(0x02, false);
    this.open(0x02, false);
    arms.forEach((arm, i) => arm.keys.forEach((key) => { test(key); this.op(0x0d).u(i + 1); }));
    this.close();
    for (const t of otherwise) this.statement(t);
    this.op(0x0c).u(arms.length);
    arms.forEach((arm, i) => {
      this.close();
      for (const t of arm.body) this.statement(t);
      this.op(0x0c).u(arms.length - 1 - i);
    });
    this.close();
  }

  doCall(v, callee, args) {
    const to = this.fn.locals[v];
    const c = scalarClass(to);
    if (c === 'mem') this.frameAddress(this.slot(v));
    for (const a of args) {
      const k = scalarClass(a.type);
      if (k === 'none') continue;
      if (k === 'mem') this.address(a); else this.value(a);
    }
    if (callee.fn) this.call(this.m.functionBase + callee.fn.index);
    else {
      const [params, results] = signature(args.map((a) => a.type), to);
      this.value(callee.pointer).op(0xa7).op(0x11).u(this.m.type(params, results)).u(0);
    }
    if (c !== 'mem' && c !== 'none') this.set(this.local(v));
  }

  return(o) {
    if (this.resultClass === 'mem') this.get(0).address(o).i32(this.fn.result.layout.size).copy();
    else if (this.resultClass !== 'none') this.value(o);
    this.leave();
    this.op(0x0f);
  }
}

export function emit(program, exports) {
  const m = new Module(program);
  // Static data sits low, then the stack, then the heap.
  let top = STATICS_AT;
  m.staticAt = program.statics.map((s) => {
    top = Math.ceil(top / Math.max(s.align, 1)) * Math.max(s.align, 1);
    const at = top;
    top += s.size;
    return at;
  });
  const stackLimit = Math.ceil(top / 16) * 16;
  const stackTop = stackLimit + STACK_BYTES;

  // Imports come first among function indices, so compile until their number
  // stays the same.
  let bodies, imports = -1;
  while (imports !== m.imports.length) {
    imports = m.imports.length;
    m.functionBase = imports;
    bodies = program.functions.map((fn) => compile(m, fn, stackLimit));
  }

  const out = new Bytes().byte(0, 0x61, 0x73, 0x6d, 1, 0, 0, 0);
  const section = (id, content) => out.byte(id).u(content.a.length).raw(content.a);
  const functionTypes = program.functions.map((fn) => m.type(...signature(fn.params, fn.result)));
  section(1, new Bytes().vec(m.types, (b, t) => b.byte(0x60).vec(t.params, (x, v) => x.byte(v)).vec(t.results, (x, v) => x.byte(v))));
  section(2, new Bytes().vec(m.imports, (b, i) => b.name('env').name(i.name).byte(0).u(i.type)));
  section(3, new Bytes().vec(functionTypes, (b, t) => b.u(t)));
  section(4, new Bytes().u(1).byte(0x70, 0).u(program.functions.length + 1));
  section(5, new Bytes().u(1).byte(0).u(Math.ceil(stackTop / PAGE)));
  const globals = new Bytes().u(program.inputs ? 2 : 1).byte(I32, 1, 0x41).s(stackTop).byte(0x0b);
  if (program.inputs) globals.byte(I32, 0, 0x41).s(m.staticAt[program.inputs.index]).byte(0x0b);
  section(6, globals);
  const exported = [...exports].map(([name, fn]) => ({ name, kind: 0, index: m.imports.length + fn.index }));
  exported.push({ name: 'memory', kind: 2, index: 0 }, { name: 'stack_pointer', kind: 3, index: 0 });
  if (program.inputs) exported.push({ name: 'inputs', kind: 3, index: 1 });
  section(7, new Bytes().vec(exported, (b, e) => b.name(e.name).byte(e.kind).u(e.index)));
  section(9, new Bytes().u(1).byte(0, 0x41, 1, 0x0b).vec(program.functions, (b, fn) => b.u(m.imports.length + fn.index)));
  section(10, new Bytes().vec(bodies, (b, body) => b.u(body.a.length).raw(body.a)));
  const data = program.statics.map((s, i) => {
    const bytes = s.bytes.slice();
    for (const r of s.relocations) {
      const value = r.function ? r.function.index + 1 : r.table !== undefined ? r.table + 1 : m.staticAt[r.static.index] + r.addend;
      new DataView(bytes.buffer).setBigUint64(r.offset, BigInt(value), true);
    }
    return { at: m.staticAt[i], bytes };
  }).filter((d) => d.bytes.some((x) => x));
  section(11, new Bytes().vec(data, (b, d) => b.byte(0, 0x41).s(d.at).byte(0x0b).u(d.bytes.length).raw(d.bytes)));
  return new Uint8Array(out.a);
}

// One function: the body first, as its frame's size is only known afterwards.
function compile(m, fn, stackLimit) {
  const locals = fn.locals.length;
  const body = new Body(m, fn);
  const size = body.newLocal(I32);
  body.leave = () => body.get(body.fp).get(size).op(0x6a).op(0x24, 0);
  try {
    if (fn.resumes) body.flat(blocks(fn.body));
    else for (const s of fn.body) body.statement(s);
  } catch (error) {
    if (error.name === 'Refused' && !error.located) { error.message = `${fn.name}: ${error.message}`; error.located = true; }
    throw error;
  }
  body.op(0x00).op(0x0b);
  fn.locals.length = locals;
  const bytes = Math.ceil(body.frame / 16) * 16;

  const all = new Body(m, fn);
  all.extra = body.extra;
  all.fp = body.fp;
  all.i32(bytes).set(size);
  all.op(0x23, 0).i32(bytes).op(0x6b).tee(all.fp).op(0x24, 0);
  all.get(all.fp).i32(stackLimit).op(0x48);
  all.op(0x04, 0x40).trap(1).op(0x0b);
  for (const [param, wasm] of body.incoming) {
    if (body.slots[param] === undefined) body.slots[param] = null;
    if (body.slots[param] !== null) all.frameAddress(body.slots[param]).get(wasm).i32(fn.params[param].layout.size).copy();
  }
  const out = new Bytes();
  const declared = body.extra;
  out.vec(declared, (b, type) => b.u(1).byte(type));
  return out.raw(all.code.a).raw(body.code.a);
}
