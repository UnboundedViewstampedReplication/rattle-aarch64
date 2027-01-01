// SPDX-License-Identifier: Apache-2.0
// Reads the MIR files that `rattle mir` writes. Variant numbers are the order of
// declaration in rattle/compiler/mir/src. Plain ES modules, so a browser can
// load this file too.

export class Refused extends Error {
  constructor(message) { super(message); this.name = 'Refused'; }
}
export const refuse = (message) => { throw new Refused(message); };

const utf8 = new TextDecoder();

class Reader {
  constructor(bytes, start = 0, end = bytes.length) {
    this.b = bytes; this.p = start; this.end = end;
    this.view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  }
  take(n) {
    const at = this.p;
    if (at + n > this.end) refuse('the MIR file is cut short');
    this.p = at + n;
    return at;
  }
  u8() { return this.b[this.take(1)]; }
  le32() { return this.view.getUint32(this.take(4), true); }
  u32() { const first = this.u8(); return first < 255 ? first : this.le32(); }
  u64() { return this.view.getBigUint64(this.take(8), true); }
  u128() {
    switch (this.u8()) {
      case 0: return BigInt(this.u32());
      case 1: return this.u64();
      case 2: { const low = this.u64(); return low | (this.u64() << 64n); }
      default: return refuse('a number in the MIR file has an unknown width');
    }
  }
  i64() { const negative = this.u8() !== 0; const d = this.u64(); return negative ? -1n - d : d; }
  bool() { return this.u8() !== 0; }
  bytes(n) { const at = this.take(n); return this.b.subarray(at, at + n); }
  counted() { return this.bytes(this.le32()); }
  option(read) { return this.u8() === 1 ? read() : null; }
  // A list is 0, or its length plus 1 and then its bytes.
  list(read) {
    const first = this.u32();
    if (first === 0) return [];
    const inner = new Reader(this.counted());
    const out = new Array(first - 1);
    for (let i = 0; i < out.length; i++) out[i] = read(inner);
    return out;
  }
}

const INT_TYPES = ['u8', 'u16', 'u32', 'u64', 'u128', 'i8', 'i16', 'i32', 'i64', 'i128'];
const FORMATS = ['f32', 'f64'];
const MODES = ['strict', 'wrapping', 'saturating', 'anynan'];
const ROUNDINGS = ['zero', 'down', 'up', 'away', 'even'];
const ORDERINGS = ['acqrel', 'seqcst'];
const WIDE_OPS = ['overflowing_add', 'overflowing_sub', 'overflowing_mul', 'widening_mul', 'widening_clmul'];
const BULK_OPS = ['copy', 'copy_nonoverlapping', 'fill', 'compare'];
export const ABORTS = ['user', 'stack overflow', 'heap overflow', 'type overflow', 'table overflow'];

function pick(names, index, what) {
  if (index >= names.length) refuse(`unknown ${what} ${index} in the MIR file`);
  return names[index];
}

// Types are [kind, detail]: unit, bool, usize, isize, ptr, nonnull, int, float, maybenan, term.
export function ty(r) {
  const tag = r.u8();
  switch (tag) {
    case 0: return ['unit'];
    case 1: return ['bool'];
    case 2: return ['usize'];
    case 3: return ['isize'];
    case 4: return ['ptr'];
    case 5: return ['nonnull'];
    case 6: return ['int', pick(INT_TYPES, r.u8(), 'integer type')];
    case 7: return ['float', pick(FORMATS, r.u8(), 'float format')];
    case 8: return ['maybenan', pick(FORMATS, r.u8(), 'float format')];
    case 9: return ['term', r.u32()];
    default: return refuse(`unknown type ${tag} in the MIR file`);
  }
}
const indices = (r) => r.list((x) => x.u32());

export function term(r) {
  const tag = r.u8();
  switch (tag) {
    case 0: return ['type', ty(r)];
    case 1: return ['fixedarray', ty(r), r.u64()];
    case 2: return ['fixedsimd', ty(r), r.u32()];
    case 3: return ['maybeuninit', ty(r)];
    case 4: return ['named', r.u64(), indices(r)];
    case 5: return ['const', r.u64()];
    case 6: return ['array', r.u32(), r.u32()];
    case 7: return ['simd', r.u32(), r.u32()];
    case 8: return ['impl', r.u64(), indices(r)];
    case 9: return ['part', r.u32(), r.u32()];
    case 10: return ['apply', r.u32(), indices(r)];
    default: return refuse(`unknown term ${tag} in the MIR file`);
  }
}

function operand(r) {
  const tag = r.u8();
  switch (tag) {
    case 0: return { local: r.u32() };
    case 1: return { ty: ty(r), bits: r.u64() };
    case 2: return { ty: ty(r), bits: r.u128() };
    default: return refuse(`unknown operand ${tag} in the MIR file`);
  }
}

function projection(r) {
  const tag = r.u8();
  switch (tag) {
    case 0: return ['field', r.u32(), r.u32()];
    case 1: return ['element', operand(r)];
    case 2: return ['further', operand(r)];
    case 3: return ['unaligned'];
    default: return refuse(`unknown projection ${tag} in the MIR file`);
  }
}
const place = (r) => ({ pointer: operand(r), ty: ty(r), projections: r.list(projection) });

function genericArg(r) {
  const tag = r.u8();
  switch (tag) {
    case 0: return ['known', r.u32()];
    case 1: return ['table', operand(r)];
    case 2: return ['tablepart', operand(r), r.u32()];
    default: return refuse(`unknown generic argument ${tag} in the MIR file`);
  }
}

function functionRef(r) {
  const tag = r.u8();
  switch (tag) {
    case 0: return ['function', r.u64(), r.list(genericArg)];
    case 1: return ['method', genericArg(r), r.u64(), r.u32(), r.list(genericArg)];
    case 2: return ['indirect', operand(r)];
    case 3: return ['indirectc', operand(r)];
    default: return refuse(`unknown callee ${tag} in the MIR file`);
  }
}

const UNARY = ['neg', 'not', 'abs', 'ctlz', 'cttz', 'ctpop', 'bswap', 'bitreverse', 'isnan', 'canonical', 'sqrt', 'towhole'];
function unaryOp(r) {
  const name = pick(UNARY, r.u8(), 'unary operator');
  if (name === 'abs' || name === 'sqrt') return [name, pick(MODES, r.u8(), 'mode')];
  if (name === 'towhole') return [name, pick(MODES, r.u8(), 'mode'), pick(ROUNDINGS, r.u8(), 'rounding')];
  return [name];
}

const BINARY = ['add', 'sub', 'mul', 'div', 'rem', 'min', 'max', 'minimum', 'maximum', 'copysign', 'and', 'or', 'xor', 'nand', 'shl', 'shr', 'rotl', 'rotr', 'pdep', 'pext', 'clmul', 'eq', 'ne', 'lt', 'le', 'gt', 'ge', 'cmp'];
const MODED = new Set(['add', 'sub', 'mul', 'div', 'rem', 'min', 'max', 'minimum', 'maximum', 'shl', 'shr']);
function binaryOp(r) {
  const name = pick(BINARY, r.u8(), 'binary operator');
  return MODED.has(name) ? [name, pick(MODES, r.u8(), 'mode')] : [name];
}

const INTRINSICS = ['wide', 'funnel_shl', 'funnel_shr', 'select', 'repeat', 'black_box', 'transmute', 'prefetch', 'spin_loop', 'offset', 'distance', 'addr', 'with_addr', 'expose', 'with_exposed', 'map_pages', 'unmap_pages', 'atomic_load', 'atomic_store', 'swap', 'compare_exchange', 'fetch', 'fence', 'spawn', 'wait', 'wake', 'syscall', 'remap_pages'];
function intrinsic(r) {
  const name = pick(INTRINSICS, r.u8(), 'intrinsic');
  switch (name) {
    case 'wide': return { name, op: pick(WIDE_OPS, r.u8(), 'wide operator'), ty: ty(r) };
    case 'select': case 'repeat': case 'black_box': return { name, ty: ty(r) };
    case 'transmute': return { name, from: ty(r), ty: ty(r) };
    case 'atomic_load': case 'atomic_store': case 'swap': case 'compare_exchange':
      return { name, order: pick(ORDERINGS, r.u8(), 'ordering'), ty: ty(r) };
    case 'fetch': return { name, op: binaryOp(r), order: pick(ORDERINGS, r.u8(), 'ordering'), ty: ty(r) };
    case 'syscall': return { name, call: utf8.decode(r.counted()) };
    default: return { name };
  }
}

function rvalue(r) {
  const tag = r.u8();
  switch (tag) {
    case 0: return ['use', operand(r)];
    case 1: return ['unary', unaryOp(r), ty(r), operand(r)];
    case 2: return ['binary', binaryOp(r), ty(r), operand(r), operand(r)];
    case 3: return ['muladd', pick(MODES, r.u8(), 'mode'), ty(r), operand(r), operand(r), operand(r)];
    case 4: return ['cast', 'exact', ty(r), ty(r), operand(r)];
    case 5: return ['cast', 'truncate', ty(r), ty(r), operand(r)];
    case 6: return ['cast', 'saturate', ty(r), ty(r), operand(r)];
    case 7: return ['cast', 'bits', ty(r), ty(r), operand(r)];
    case 8: { const mode = pick(MODES, r.u8(), 'mode'); return ['cast', 'round', ty(r), ty(r), operand(r), mode]; }
    case 9: return ['choosebits', pick(FORMATS, r.u8(), 'float format'), operand(r)];
    case 10: return ['construct', ty(r), r.u32(), r.list(operand)];
    case 11: return ['extract', operand(r), r.u32(), r.u32()];
    case 12: return ['variantof', operand(r)];
    case 13: return ['load', place(r)];
    case 14: return ['addressof', place(r)];
    case 15: return ['variantat', place(r)];
    case 16: return ['sizeof', ty(r)];
    case 17: return ['alignof', ty(r)];
    case 18: return ['sizefrom', genericArg(r)];
    case 19: return ['alignfrom', genericArg(r)];
    case 20: return ['constvalue', r.u32()];
    case 21: return ['issame', genericArg(r), genericArg(r)];
    case 22: return ['fnpointer', functionRef(r)];
    case 23: return ['cfnpointer', r.u64()];
    case 24: return ['tablepointer', r.u32()];
    case 25: return ['staticpointer', r.u64()];
    case 26: return ['tlspointer', r.u64()];
    case 27: return ['intrinsic', intrinsic(r), r.list(operand)];
    default: return refuse(`unknown value ${tag} in the MIR file`);
  }
}

const VECTOR = ['eachlane', 'allonesif', 'laneindices', 'select', 'fold', 'getlane', 'setlane', 'shuffle', 'shuffleby', 'swizzle', 'tobools', 'tobitmask', 'fromarray', 'toarray', 'reinterpret', 'maskedload', 'gather', 'maskedstore', 'scatter', 'sha256rounds', 'sha256schedule'];
const MASKS = ['truelanes', 'topbits', 'setbits', 'firstlanes'];
const mask = (r) => [pick(MASKS, r.u8(), 'mask'), operand(r)];
function vectorOp(r) {
  const name = pick(VECTOR, r.u8(), 'vector operation');
  switch (name) {
    case 'eachlane': case 'allonesif': return [name, rvalue(r)];
    case 'laneindices': return [name];
    case 'select': return [name, mask(r), operand(r), operand(r)];
    case 'fold': return [name, binaryOp(r), operand(r), operand(r)];
    case 'getlane': case 'sha256rounds': return [name, operand(r), operand(r)];
    case 'setlane': case 'shuffleby': return [name, operand(r), operand(r), operand(r)];
    case 'shuffle': return [name, operand(r), operand(r), r.list((x) => x.u32())];
    case 'swizzle': return [name, r.option(() => r.u32()), operand(r), operand(r)];
    case 'tobools': return [name, mask(r)];
    case 'maskedload': case 'gather': case 'maskedstore': case 'scatter':
      return [name, mask(r), operand(r), operand(r)];
    default: return [name, operand(r)];
  }
}

export function body(r) { return r.list(statement); }

function arm(r) { return { keys: r.list((x) => x.u128()), body: body(r) }; }

function statement(r) {
  const tag = r.u8();
  switch (tag) {
    case 0: return ['assign', r.u32(), rvalue(r)];
    case 1: return ['store', place(r), operand(r)];
    case 2: return ['vector', r.u32(), vectorOp(r)];
    case 3: return ['bulk', r.u32(), pick(BULK_OPS, r.u8(), 'bulk operation'), r.list(operand)];
    case 4: return ['call', r.u32(), functionRef(r), r.list(operand)];
    case 5: return ['readconstant', r.u32(), genericArg(r), r.u64(), r.u32()];
    case 6: return ['withstorage', r.u32(), ty(r), body(r)];
    case 7: return ['withwitness', operand(r), r.u64(), r.list(term), r.list(ty), body(r)];
    case 8: return ['cond', operand(r), body(r), body(r)];
    case 9: return ['switch', operand(r), r.list(arm), body(r)];
    case 10: return ['block', body(r)];
    case 11: return ['loop', body(r)];
    case 12: return ['exit', r.u32()];
    case 13: return ['return', operand(r)];
    case 14: return ['label', r.u32()];
    case 15: return ['abort', pick(ABORTS, r.u8(), 'abort')];
    case 16: return ['unreachable'];
    default: return refuse(`unknown statement ${tag} in the MIR file`);
  }
}

const generics = (r) => ({ count: r.u32(), terms: r.list(term) });

export function decodeFunction(bytes) {
  const r = new Reader(bytes);
  const g = generics(r);
  const parameters = r.list(ty);
  const result = ty(r);
  const variables = r.list(ty);
  const tag = r.u8();
  const entry = tag === 0 ? null : { tag: place(r), local: r.u32(), labels: r.u32() };
  return { generics: g, parameters, result, variables, entry, body: body(r) };
}

function constant(r) {
  const tag = r.u8();
  switch (tag) {
    case 0: return ['scalar', ty(r), r.u128()];
    case 1: return ['aggregate', ty(r), r.u32(), constants(r)];
    case 2: return ['function', r.u64(), indices(r)];
    case 3: return ['table', r.u32()];
    case 4: return ['static', r.u64(), r.u64()];
    case 5: return ['repeat', ty(r), r.u64(), r.list(constant)[0]];
    default: return refuse(`unknown constant ${tag} in the MIR file`);
  }
}
// A list of constants, or the raw bytes of a byte array (count 0 with bytes).
function constants(r) {
  const first = r.u32();
  if (first === 0) return [];
  const bytes = r.counted();
  if (first === 1) return { bytes };
  const inner = new Reader(bytes);
  return Array.from({ length: first - 1 }, () => constant(inner));
}

export function decodeDeclaration(bytes) {
  const r = new Reader(bytes);
  const tag = r.u8();
  switch (tag) {
    case 0: return {
      kind: 'type', generics: generics(r),
      variants: r.list((x) => x.list(ty)),
      repr: {
        orders: r.list((x) => x.list((y) => y.u32())),
        discriminants: r.list((x) => x.i64()),
        tag: r.option(() => pick(INT_TYPES, r.u8(), 'integer type')),
        align: r.u64(),
        valid: r.option(() => [r.u64(), r.u64()]),
      },
      hidesNiche: r.bool(),
    };
    case 1: return {
      kind: 'impl', trait: r.u64(), generics: generics(r), parts: indices(r),
      constants: r.list((x) => {
        const t = x.u8();
        if (t === 0) return ['static', x.u64()];
        if (t === 1) return ['forwarded', x.u32(), x.u64(), x.u32()];
        if (t === 2) return ['constparameter', x.u32()];
        return refuse(`unknown impl constant ${t} in the MIR file`);
      }),
      methods: r.list((x) => ({ function: x.u64(), arguments: indices(x) })),
    };
    case 2: return { kind: 'threadlocal', terms: r.list(term), ty: ty(r) };
    case 3: return { kind: 'static', id: r.u64(), terms: r.list(term), ty: ty(r), initial: constant(r), writable: r.bool() };
    default: return refuse(`unknown declaration ${tag} in the MIR file`);
  }
}

// One file: a header line, the versions, the limits, then the items. Every
// payload ends with 8 bytes of checksum, which this reader doesn't check.
export function readFile(bytes, name, items) {
  const newline = bytes.indexOf(10);
  const header = utf8.decode(bytes.subarray(0, newline)).split(' ');
  if (header[0] !== 'rattle' || header[2] !== 'mir') refuse(`${name} isn't a MIR file of \`rattle mir\``);
  const r = new Reader(bytes, newline + 1);
  r.take(Number(r.u64()));
  r.take(4 + 8);
  const compact = () => r.u32();
  const text = () => utf8.decode(r.bytes(compact()));
  readTables(r, items);
  // The crate's C functions have ids and no MIR; their names come last.
  if (bytes.length - r.p > 8) for (let n = compact(); n > 0; n--) items.foreign.push(text());
  items.compiler ??= header[1];
  if (items.compiler !== header[1]) refuse(`${name} was written by another compiler`);
}

// A crate's two lists: its functions and its declarations.
function readTables(r, items) {
  for (const table of [items.functions, items.declarations]) {
    for (let n = r.u32(); n > 0; n--) {
      const id = r.u64();
      const path = utf8.decode(r.bytes(r.u32()));
      table.set(id, { id, name: path, bytes: r.counted() });
    }
  }
}

// The verdict's whole program, which has no header: the limits and `main`,
// then each crate's lists. Hints for optimizers follow, and aren't read.
export function readProgram(bytes, items) {
  const r = new Reader(bytes, 0);
  r.le32();
  const main = r.u64();
  for (let n = r.u32(); n > 0; n--) readTables(r, items);
  if (!items.functions.has(main)) refuse('not a verdict\'s MIR: its `main` is missing');
}

export function newItems() {
  return { functions: new Map(), declarations: new Map(), foreign: [], compiler: null };
}

// The items of several files, decoded when they're first asked for.
export class Items {
  constructor(files) {
    const items = newItems();
    for (const { name, bytes, whole } of files) whole ? readProgram(bytes, items) : readFile(bytes, name, items);
    this.functions = items.functions;
    this.declarations = items.declarations;
    this.foreign = items.foreign.filter((name) => !name.endsWith('::adapter'));
  }
  function(id) {
    const item = this.functions.get(id);
    if (!item && this.foreign.length) refuse(`a call of a C function (foreign code: \`${this.foreign.join('`, `')}\`) isn't supported`);
    if (!item) refuse(`no MIR for the function with id ${id.toString(16)}; give its crate's MIR file`);
    item.value ??= decodeFunction(item.bytes);
    return item;
  }
  declaration(id) {
    const item = this.declarations.get(id);
    if (!item) refuse(`no MIR for the item with id ${id.toString(16)}; give its crate's MIR file`);
    item.value ??= decodeDeclaration(item.bytes);
    return item;
  }
  named(path) {
    const found = [...this.functions.values()].filter((f) => f.name === path);
    if (found.length !== 1) refuse(`${found.length === 0 ? 'no' : 'more than one'} function named ${path}`);
    return found[0].id;
  }
}
