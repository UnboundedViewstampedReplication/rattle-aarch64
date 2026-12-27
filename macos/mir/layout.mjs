// SPDX-License-Identifier: Apache-2.0
// Concrete types and their layouts, after rattle/compiler/backend/abi/layout.
// A layout is {size, align, niche, inhabited}; sizes are numbers of bytes.
import { refuse } from './read.mjs';

const NO_NICHE = { offset: 0, size: 0, first: 0n, count: 0n };
const MAX_BYTES = 2 ** 40;
const modulus = (size) => 1n << BigInt(8 * size);
const wrapTo = (n, count) => ((n % count) + count) % count;
const roundUp = (n, align) => Math.ceil(n / align) * align;
const INT_SIZE = { u8: 1, u16: 2, u32: 4, u64: 8, u128: 16, i8: 1, i16: 2, i32: 4, i64: 8, i128: 16 };

const number = (size, niche = NO_NICHE) => ({ size, align: size || 1, niche, inhabited: true });

function scalarType(key, k, extra, layout) { return { key, k, layout, ...extra }; }

export class Types {
  constructor(items) {
    this.items = items;
    this.interned = new Map();
    this.unit = this.intern(scalarType('unit', 'unit', {}, number(0)));
    this.bool = this.intern(scalarType('bool', 'bool', {}, number(1, { offset: 0, size: 1, first: 2n, count: 254n })));
    this.ptr = this.intern(scalarType('ptr', 'ptr', {}, number(8, { offset: 0, size: 8, first: 0n, count: 0n })));
    this.nonnull = this.intern(scalarType('nonnull', 'ptr', {}, number(8, { offset: 0, size: 8, first: 0n, count: 1n })));
    this.definitions = new Map();
  }
  intern(type) {
    const found = this.interned.get(type.key);
    if (found) return found;
    type.id = this.interned.size;
    this.interned.set(type.key, type);
    return type;
  }
  int(name) {
    return this.interned.get(name) ?? this.intern(scalarType(name, 'int', { bits: 8 * INT_SIZE[name], signed: name[0] === 'i' }, number(INT_SIZE[name])));
  }
  float(name, maybeNan) {
    const key = (maybeNan ? 'maybenan ' : '') + name;
    return this.interned.get(key) ?? this.intern(scalarType(key, 'float', { bits: name === 'f32' ? 32 : 64 }, number(name === 'f32' ? 4 : 8)));
  }
  // A MIR type, with the item's terms already made concrete in `env`.
  resolve(t, env) {
    switch (t[0]) {
      case 'unit': return this.unit;
      case 'bool': return this.bool;
      case 'ptr': return this.ptr;
      case 'nonnull': return this.nonnull;
      case 'usize': return this.int('u64');
      case 'isize': return this.int('i64');
      case 'int': return this.int(t[1]);
      case 'float': return this.float(t[1], false);
      case 'maybenan': return this.float(t[1], true);
      default: {
        const found = env[t[1]];
        if (!found) refuse(`type parameter ${t[1]} has no value here`);
        return found;
      }
    }
  }
  constant(value) {
    const key = `const ${value}`;
    return this.interned.get(key) ?? this.intern({ key, k: 'const', value: BigInt(value) });
  }
  array(element, length, simd = false) {
    const key = `${simd ? 'simd' : 'array'} ${element.id} ${length}`;
    let found = this.interned.get(key);
    if (found) return found;
    const e = this.layout(element);
    const count = Number(length);
    let layout;
    if (count === 0) layout = { size: 0, align: e.align, niche: NO_NICHE, inhabited: true };
    else if (e.size * count > MAX_BYTES) refuse('an array is too large');
    else layout = { ...e, size: e.size * count };
    if (simd) layout = { ...layout, align: layout.size || 1 };
    return this.intern({ key, k: simd ? 'simd' : 'array', element, count, stride: e.size, layout });
  }
  maybeUninit(inner) {
    const key = `uninit ${inner.id}`;
    return this.interned.get(key) ?? this.intern({ key, k: 'maybeuninit', inner, layout: { ...this.layout(inner), niche: NO_NICHE, inhabited: true } });
  }
  instance(id, args) {
    const key = `named ${id} ${args.map((a) => a.id)}`;
    return this.interned.get(key) ?? this.intern({ key, k: 'instance', item: id, args, layout: null });
  }
  witness(id, args) {
    const key = `impl ${id} ${args.map((a) => a.id)}`;
    return this.interned.get(key) ?? this.intern({ key, k: 'witness', item: id, args, layout: null });
  }
  declaration(id) { return this.items.declaration(id).value; }
  // The values of all of an item's terms, parameters first.
  instantiate(generics, args) {
    if (args.length !== generics.count) refuse(`an item takes ${generics.count} generic arguments and got ${args.length}`);
    const env = args.slice();
    for (const term of generics.terms) env.push(this.term(term, env));
    return env;
  }
  term(term, env) {
    const at = (i) => env[i] ?? refuse(`term ${i} has no value`);
    switch (term[0]) {
      case 'type': return this.resolve(term[1], env);
      case 'fixedarray': return this.array(this.resolve(term[1], env), term[2]);
      case 'fixedsimd': return this.array(this.resolve(term[1], env), term[2], true);
      case 'maybeuninit': return this.maybeUninit(this.resolve(term[1], env));
      case 'named': return this.instance(term[1], term[2].map(at));
      case 'const': return this.constant(term[1]);
      case 'array': return this.array(at(term[1]), at(term[2]).value);
      case 'simd': return this.array(at(term[1]), at(term[2]).value, true);
      case 'impl': return this.witness(term[1], term[2].map(at));
      case 'part': return this.part(at(term[1]), term[2]);
      case 'apply': { const w = at(term[1]); return this.witness(w.item, [...w.args, ...term[2].map(at)]); }
      default: return refuse(`unknown term ${term[0]}`);
    }
  }
  impl(witness) {
    if (witness.k !== 'witness') refuse(`${witness.key} isn't a witness`);
    const d = this.declaration(witness.item);
    if (d.kind !== 'impl') refuse(`${this.items.declaration(witness.item).name} isn't an impl`);
    return d;
  }
  implEnv(witness) {
    witness.env ??= this.instantiate(this.impl(witness).generics, witness.args);
    return witness.env;
  }
  part(witness, index) {
    const at = this.impl(witness).parts[index];
    return this.implEnv(witness)[at] ?? refuse('a witness has no such part');
  }
  layout(type) {
    if (type.layout) return type.layout;
    if (type.k !== 'instance') refuse(`${type.key} has no layout`);
    if (type.busy) refuse(`${this.name(type)} contains itself`);
    type.busy = true;
    const d = this.declaration(type.item);
    if (d.kind !== 'type') refuse(`${this.items.declaration(type.item).name} isn't a type`);
    const env = this.instantiate(d.generics, type.args);
    const variants = d.variants.map((fields, index) => this.variant(fields.map((f) => this.resolve(f, env)), d.repr, index));
    type.variants = variants;
    this.arrange(type, d);
    type.busy = false;
    return type.layout;
  }
  name(type) {
    if (type.k === 'instance' || type.k === 'witness') return this.items.declaration(type.item).name;
    return type.key;
  }
  variant(types, repr, index) {
    const fields = types.map((type) => ({ type, layout: this.layout(type), offset: 0 }));
    let order = repr.orders[index] ?? [];
    if (order.length && (order.length !== fields.length || new Set(order).size !== fields.length)) refuse('a field order isn\'t a permutation');
    if (!order.length) order = fields.map((_, i) => i);
    const v = { fields, order, index, discriminant: repr.discriminants[index] ?? BigInt(index), tag: null };
    place(v, 0);
    const align = Math.max(Number(repr.align), 1, ...fields.map((f) => f.layout.align));
    const size = roundUp(end(fields), align);
    const inhabited = fields.every((f) => f.layout.inhabited);
    v.layout = { size, align, niche: bestNiche(size, fields), inhabited };
    v.absent = !inhabited && fields.every((f) => f.layout.size === 0 && f.layout.align === 1);
    return v;
  }
  arrange(type, d) {
    const variants = type.variants;
    let plan;
    if (d.repr.tag) plan = tagInFront(variants, INT_SIZE[d.repr.tag]);
    else {
      const present = variants.filter((v) => !v.absent);
      if (present.length <= 1) plan = noTag(variants);
      else {
        const size = tagSize(variants);
        const inNiche = tagInNiche(variants);
        const plain = tagInFront(variants, size);
        plan = plain;
        if (inNiche && (inNiche.size < plain.size || (inNiche.size === plain.size && plain.niche.count < inNiche.niche.count))) {
          plan = inNiche;
          for (const v of variants) follow(v, inNiche);
        }
      }
    }
    let niche = plan.niche;
    if (d.repr.valid) niche = restrict(variants, plan, d.repr.valid);
    type.layout = { size: plan.size, align: plan.align, niche: d.hidesNiche ? NO_NICHE : niche, inhabited: variants.some((v) => v.layout.inhabited) };
    type.tag = plan.tag;
    type.untagged = plan.untagged;
  }
  // The offset and type of a field, for any aggregate.
  field(type, variant, index) {
    this.layout(type);
    if (type.k === 'array' || type.k === 'simd') {
      if (index >= type.count) refuse('a constant index is past the end of an array');
      return { offset: index * type.stride, type: type.element };
    }
    const found = type.k === 'instance' && type.variants[variant]?.fields[index];
    if (!found) refuse(`${this.name(type)} has no field ${index} in variant ${variant}`);
    return found;
  }
}

function place(variant, start) {
  let at = start;
  for (const i of variant.order) {
    const field = variant.fields[i];
    field.offset = roundUp(at, field.layout.align);
    at = field.offset + field.layout.size;
  }
}
const end = (fields) => fields.reduce((m, f) => Math.max(m, f.offset + f.layout.size), 0);

function bestNiche(size, fields) {
  let first = NO_NICHE, last = NO_NICHE;
  for (const f of fields) {
    const gap = { ...f.layout.niche, offset: f.offset + f.layout.niche.offset };
    if (gap.count > first.count) first = last = gap;
    else if (gap.count === first.count && gap.count !== 0n) {
      const afterFirst = size - gap.offset < size - first.offset;
      if (!afterFirst) first = gap;
      if (!(gap.offset < last.offset)) last = gap;
    }
  }
  return first.offset > 0 && size - first.offset - first.size < last.offset ? last : first;
}

function tagNumber(discriminant, size) { return wrapTo(discriminant, modulus(size)); }

function longestGap(size, used) {
  const count = modulus(size);
  const gap = (first, free) => ({ offset: 0, size, first: BigInt.asUintN(64, first), count: BigInt.asUintN(64, free) });
  const taken = BigInt(used.length);
  if (taken === 0n) return gap(1n, count - 1n);
  if (taken > count) return null;
  if (used.every((n, i) => n === BigInt(i))) return gap(wrapTo(taken, count), count - taken);
  if (new Set(used).size !== used.length) return null;
  const steps = (from, to) => wrapTo(to + count - from - 1n, count);
  const greatest = used.reduce((a, b) => (a > b ? a : b));
  const after = (from) => ({ from, free: used.reduce((m, n) => (steps(from, n) < m ? steps(from, n) : m), count) });
  const score = (g) => g.free * count + steps(g.from, greatest);
  let best = after(used[0]);
  for (const n of used.slice(1)) {
    const later = after(n);
    if (!(score(later) < score(best))) best = later;
  }
  return gap(wrapTo(best.from + 1n, count), best.free);
}

function follow(variant, plan) {
  const { tag } = plan;
  let start = 0, value = null;
  if (plan.kind === 'front') {
    start = tag.size;
    if (variant.layout.inhabited) value = tagNumber(variant.discriminant, tag.size);
  } else {
    start = startBeside(plan.host, tag, variant);
    const i = variant.index;
    if (i !== plan.host && i >= plan.lowest && i - plan.lowest < plan.count) value = wrapTo(plan.first + BigInt(i - plan.lowest), modulus(tag.size));
  }
  place(variant, start);
  variant.tag = value;
}

function startBeside(host, tag, variant) {
  if (variant.index === host || variant.layout.size <= tag.offset) return 0;
  return roundUp(tag.offset + tag.size, variant.layout.align);
}

function tagInFront(variants, size) {
  const used = variants.filter((v) => v.layout.inhabited).map((v) => tagNumber(v.discriminant, size));
  const gap = longestGap(size, used);
  if (!gap) refuse('an enum has two variants with one discriminant');
  const align = Math.max(Math.min(size, 16), 1, ...variants.map((v) => v.layout.align));
  const plan = { kind: 'front', align, niche: gap, tag: { offset: 0, size }, untagged: null };
  for (const v of variants) follow(v, plan);
  plan.size = roundUp(Math.max(size, ...variants.map((v) => end(v.fields))), align);
  return plan;
}

function noTag(variants) {
  const align = Math.max(1, ...variants.map((v) => v.layout.align));
  const size = roundUp(Math.max(0, ...variants.map((v) => v.layout.size)), align);
  const sole = variants.find((v) => !v.absent);
  return { kind: 'none', size, align, niche: sole ? sole.layout.niche : NO_NICHE, tag: { offset: 0, size: 0 }, untagged: sole ? sole.index : null };
}

function tagSize(variants) {
  let room = 32;
  for (const v of variants) {
    const first = v.order.map((i) => v.fields[i]).find((f) => !(f.layout.size === 0 && f.layout.align === 1));
    room = Math.min(room, first ? first.layout.align : 32);
  }
  let below = 0n, above = 0n;
  for (const v of variants) {
    if (!v.layout.inhabited) continue;
    const d = v.discriminant;
    if (d < 0n && -d > below) below = -d;
    if (d > above) above = d;
  }
  const fits = (size) => (below === 0n ? above < modulus(size) : below <= modulus(size) / 2n && above < modulus(size) / 2n);
  const narrowest = [1, 2, 4].find(fits) ?? 8;
  return room > 16 ? narrowest : Math.max(narrowest, Math.min(room, 8));
}

function tagInNiche(variants) {
  let host = variants[0];
  for (const v of variants) if (v.layout.size >= host.layout.size) host = v;
  const align = Math.max(1, ...variants.map((v) => v.layout.align));
  const size = roundUp(host.layout.size, align);
  const gap = host.layout.niche;
  const guests = variants.filter((v) => !v.absent && v.index !== host.index).map((v) => v.index);
  const lowest = Math.min(...guests);
  const count = Math.max(...guests) + 1 - lowest;
  const tag = { offset: gap.offset, size: gap.size };
  if (BigInt(count) > gap.count) return null;
  for (const v of variants) {
    const start = startBeside(host.index, tag, v);
    if (start > size || v.layout.size > size - start) return null;
  }
  const [first, left] = takeTags(gap, BigInt(count));
  return { kind: 'niche', size, align, niche: left, tag, untagged: host.index, host: host.index, lowest, count, first };
}

// Takes `wanted` numbers from one end of a niche. `first` may pass 2^64.
function takeTags(gap, wanted) {
  const count = modulus(gap.size);
  const start = gap.first;
  const past = start + gap.count;
  const left = gap.count - wanted;
  const firstValid = wrapTo(past, count);
  const lastValid = wrapTo(start + count - 1n, count);
  const fromZero = (n) => { const w = wrapTo(n, count); return w < count - w ? w : count - w; };
  let atEnd;
  if (wanted === 1n && (firstValid !== 0n || lastValid !== 1n)) atEnd = fromZero(past - 1n) <= fromZero(start);
  else if (firstValid > lastValid) atEnd = false;
  else if (firstValid + lastValid < count) atEnd = wanted <= firstValid;
  else atEnd = count < lastValid + wanted;
  if (atEnd) return [start + left, { ...gap, count: left }];
  return [start, { ...gap, first: BigInt.asUintN(64, start + wanted), count: left }];
}

function restrict(variants, plan, [first, last]) {
  const only = variants.length === 1 && variants[0].fields.length === 1 && variants[0].fields[0].type;
  if (!only || only.k !== 'int' || only.layout.size !== plan.size || plan.size > 8 || first > last) return refuse('a repr has a valid range that doesn\'t fit its type');
  const count = modulus(plan.size);
  if (first >= count) return refuse('a repr has a valid range that doesn\'t fit its type');
  const past = last + 1n < count ? last + 1n : count;
  return { offset: 0, size: plan.size, first: wrapTo(past, count), count: count - (past - first) };
}
