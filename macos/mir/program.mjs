// SPDX-License-Identifier: Apache-2.0
// The typed program that both back ends read. Starting from the entry points,
// each function is specialized to its generic arguments; each local, operand
// and place gets a concrete type with a layout. Tables (witnesses used at run
// time) become numbers, and code that depends on one becomes a switch over the
// tables that the program can make.
//
// An operand is {v: local, type} or {c: bits, type}. A place is
// {base, steps: [{offset} | {index, stride}], type}. See `statement` and
// `rvalue` below for the rest; anything not handled there is a refusal that
// names it.
import { refuse } from './read.mjs';
import { Types } from './layout.mjs';

const MAX_FUNCTIONS = 200000;

export function scalarClass(type) {
  switch (type.k) {
    case 'unit': return 'none';
    case 'bool': return 'i32';
    case 'ptr': return 'i64';
    case 'int': return type.bits <= 32 ? 'i32' : type.bits === 64 ? 'i64' : 'mem';
    case 'float': return type.bits === 32 ? 'f32' : 'f64';
    default: return type.layout?.size === 0 ? 'none' : 'mem';
  }
}

export class Program {
  // With `trapThreads`, a program that only may start a thread, or make a
  // system call that the host lacks, is built and stops if it does. It is for
  // the front end, which is told to use one thread.
  constructor(items, { trapThreads = false } = {}) {
    this.trapThreads = trapThreads;
    this.items = items;
    this.types = new Types(items);
    this.functions = [];
    this.byKey = new Map();
    this.queue = [];
    this.statics = [];
    this.staticsByKey = new Map();
    this.tables = [];
    this.tablesByWitness = new Map();
    this.tablesByTrait = new Map();
    this.sites = new Map();
    this.pending = [];
  }

  // The instance of an item with these generic arguments.
  instance(id, args) {
    const key = `${id} ${args.map((a) => a.id)}`;
    let fn = this.byKey.get(key);
    if (fn) return fn;
    if (this.functions.length >= MAX_FUNCTIONS) refuse('more than 200000 specializations; is the recursion polymorphic?');
    fn = { index: this.functions.length, id, args, name: this.items.function(id).name };
    this.byKey.set(key, fn);
    this.functions.push(fn);
    this.queue.push(fn);
    return fn;
  }

  // Lowers every function that is reached, until no new one is.
  complete() {
    while (this.queue.length || this.pending.length) {
      if (this.pending.length) this.pending.pop()();
      else this.lower(this.queue.shift());
    }
  }

  lower(fn) {
    const item = this.items.function(fn.id);
    try {
      const source = item.value;
      const env = this.types.instantiate(source.generics, fn.args);
      fn.params = source.parameters.map((t) => this.concrete(t, env));
      fn.result = this.concrete(source.result, env);
      fn.locals = [...fn.params, ...source.variables.map((t) => this.concrete(t, env))];
      fn.body = this.body(source.body, { fn, env, map: fn.locals.map((_, i) => i) });
      if (source.entry) {
        // A coroutine's body is entered at the label that its state names.
        const cx = { fn, env, map: fn.locals.map((_, i) => i) };
        const state = this.local(source.entry.local, cx), place = this.place(source.entry.tag, cx);
        fn.body.unshift(['assign', state, ['load', place]], ['resume', { v: state, type: fn.locals[state] }, source.entry.labels]);
        fn.resumes = true;
      }
    } catch (error) {
      if (error.name === 'Refused' && !error.located) { error.message = `${item.name}: ${error.message}`; error.located = true; }
      throw error;
    }
  }

  concrete(t, env) {
    const type = this.types.resolve(t, env);
    if (type.k === 'witness' || type.k === 'const') refuse('a value has no type with a layout');
    this.types.layout(type);
    return type;
  }

  body(statements, cx) {
    const out = [];
    for (const s of statements) this.statement(s, cx, out);
    return out;
  }

  // The number here of a MIR variable that is in scope.
  local(n, cx) {
    return cx.map[n] ?? refuse(`there is no local ${n}`);
  }

  operand(o, cx) {
    if ('local' in o) {
      const v = this.local(o.local, cx);
      const value = { v, type: cx.fn.locals[v] };
      // Inside a vector operation, a vector stands for one of its lanes.
      return cx.lane && value.type.k === 'simd' ? this.lane(value, cx.lane.index, cx.fn, cx.lane.out) : value;
    }
    const type = this.concrete(o.ty, cx.env);
    if (scalarClass(type) === 'none') return { c: 0n, type };
    if (type.k === 'maybeuninit' && o.bits === 0n) return { c: 0n, type };
    if (!['bool', 'ptr', 'int', 'float'].includes(type.k)) refuse(`a constant of type ${this.types.name(type)}`);
    return { c: o.bits, type };
  }

  place(p, cx) {
    const base = this.operand(p.pointer, cx);
    let type = this.concrete(p.ty, cx.env);
    const steps = [];
    let unaligned = false;
    for (const projection of p.projections) {
      switch (projection[0]) {
        case 'field': {
          const field = this.types.field(type, projection[1], projection[2]);
          steps.push({ offset: field.offset });
          type = field.type;
          break;
        }
        case 'element': {
          if (type.k !== 'array' && type.k !== 'simd') refuse('an element of something that isn\'t an array');
          steps.push({ index: this.operand(projection[1], cx), stride: type.stride });
          type = type.element;
          break;
        }
        case 'further':
          steps.push({ index: this.operand(projection[1], cx), stride: this.types.layout(type).size });
          break;
        default: unaligned = true;
      }
      this.types.layout(type);
    }
    return { base, steps, type, unaligned };
  }

  // A witness that the code names, either a term or one read from a table.
  // `use` gets it and returns statements; with a table, they go into a switch.
  generic(argument, trait, cx, out, use) {
    if (argument[0] === 'known') { out.push(...use(cx.env[argument[1]])); return; }
    const table = this.operand(argument[1], cx);
    if (argument[0] === 'table') { this.switchTable(table, trait, out, use); return; }
    // A part of a table: any table may be the one here, and only those whose
    // part is what's wanted get an arm.
    this.switchTable(table, null, out, (w) => {
      const d = this.types.impl(w);
      if (argument[2] >= d.parts.length) return [];
      const part = this.types.part(w, argument[2]);
      if (trait !== null && (part.k !== 'witness' || this.types.impl(part).trait !== trait)) return [];
      return use(part);
    });
  }

  // A switch over the tables of a trait, which gains an arm for each table
  // that the program turns out to make.
  switchTable(table, trait, out, lower) {
    const node = ['switchtable', table, []];
    out.push(node);
    const site = (number) => () => node[2].push({ number, body: lower(this.tables[number]) });
    if (!this.sites.has(trait)) this.sites.set(trait, []);
    this.sites.get(trait).push(site);
    // With no trait, as for a size read from a `dyn` value's table, any table may be it.
    const made = trait === null ? this.tables.keys() : this.tablesByTrait.get(trait) ?? [];
    for (const number of made) this.pending.push(site(number));
  }

  // The type that a table is for: the table of a `dyn` value has it as its
  // first part, and an `Identity` impl takes it as its first argument.
  typeOf(found) {
    if (found.k !== 'witness') return found;
    return this.types.impl(found).parts.length ? this.types.part(found, 0) : this.types.implEnv(found)[0];
  }

  table(witness) {
    let number = this.tablesByWitness.get(witness);
    if (number !== undefined) return number;
    const { trait } = this.types.impl(witness);
    number = this.tables.length;
    this.tables.push(witness);
    this.tablesByWitness.set(witness, number);
    if (!this.tablesByTrait.has(trait)) this.tablesByTrait.set(trait, []);
    this.tablesByTrait.get(trait).push(number);
    for (const site of [...(this.sites.get(trait) ?? []), ...(this.sites.get(null) ?? [])]) this.pending.push(site(number));
    return number;
  }

  method(witness, trait, index, more) {
    const impl = this.types.impl(witness);
    if (impl.trait !== trait || !impl.methods[index]) refuse('a method that the impl doesn\'t have');
    const env = this.types.implEnv(witness);
    const method = impl.methods[index];
    return this.instance(method.function, [...method.arguments.map((i) => env[i]), ...more]);
  }

  // Calls `use` with each function that a callee may be.
  callee(ref, cx, out, use) {
    const known = (args) => args.map((a) => (a[0] === 'known' ? cx.env[a[1]] : refuse('a generic argument read from a table')));
    switch (ref[0]) {
      case 'function': out.push(...use({ fn: this.instance(ref[1], known(ref[2])) })); return;
      case 'method': {
        const more = known(ref[4]);
        this.generic(ref[1], ref[2], cx, out, (w) => use({ fn: this.method(w, ref[2], ref[3], more) }));
        return;
      }
      case 'indirect': out.push(...use({ pointer: this.operand(ref[1], cx) })); return;
      default: refuse('a call of a C function (foreign code) isn\'t supported');
    }
  }

  statement(s, cx, out) {
    const local = (n) => this.local(n, cx);
    switch (s[0]) {
      case 'assign': this.rvalue(local(s[1]), s[2], cx, out); return;
      case 'store': {
        const to = this.place(s[1], cx);
        out.push(['store', to, this.operand(s[2], cx)]);
        return;
      }
      case 'bulk': out.push(['bulk', local(s[1]), s[2], s[3].map((o) => this.operand(o, cx))]); return;
      case 'call': {
        const target = local(s[1]);
        const args = s[3].map((o) => this.operand(o, cx));
        this.callee(s[2], cx, out, (callee) => [['call', target, callee, args]]);
        return;
      }
      case 'readconstant': {
        const target = local(s[1]);
        this.generic(s[2], s[3], cx, out, (w) => [this.implConstant(target, w, s[3], s[4], cx)]);
        return;
      }
      case 'withstorage': {
        const type = this.concrete(s[2], cx.env);
        out.push(['storage', local(s[1]), type, this.body(s[3], cx)]);
        return;
      }
      case 'withwitness': {
        const [, table, trait, terms, variables, inner] = s;
        const operand = this.operand(table, cx);
        // Each arm gives the new variables their own types, so they get their
        // own numbers, after all that are in use.
        this.switchTable(operand, trait, out, (w) => {
          const args = [...cx.env, w];
          const env = this.types.instantiate({ count: args.length, terms }, args);
          const own = cx.fn.locals.length;
          cx.fn.locals.push(...variables.map((t) => this.concrete(t, env)));
          return this.body(inner, { fn: cx.fn, env, map: [...cx.map, ...variables.map((_, i) => own + i)] });
        });
        return;
      }
      case 'cond': out.push(['cond', this.operand(s[1], cx), this.body(s[2], cx), this.body(s[3], cx)]); return;
      case 'switch':
        out.push(['switch', this.operand(s[1], cx), s[2].map((arm) => ({ keys: arm.keys, body: this.body(arm.body, cx) })), this.body(s[3], cx)]);
        return;
      case 'block': case 'loop': out.push([s[0], this.body(s[1], cx)]); return;
      case 'exit': out.push(['exit', s[1]]); return;
      case 'return': out.push(['return', this.operand(s[1], cx)]); return;
      case 'label': out.push(['label', s[1]]); return;
      case 'abort': out.push(['abort', s[1]]); return;
      case 'unreachable': out.push(['unreachable']); return;
      case 'vector': this.vector(local(s[1]), s[2], cx, out); return;
      default: refuse(`the statement \`${s[0]}\` isn't supported`);
    }
  }

  temp(type, fn, out, value) {
    const v = fn.locals.length;
    fn.locals.push(type);
    this.types.layout(type);
    out.push(['assign', v, value]);
    return { v, type };
  }

  lane(vector, index, fn, out) {
    const { element, stride, count } = vector.type;
    if (index >= count) refuse('a lane past the end of a vector');
    return this.temp(element, fn, out, ['extract', vector, index * stride, element]);
  }

  // Vector operations become operations on their lanes.
  vector(target, op, cx, out) {
    const [name] = op;
    const { fn } = cx;
    const to = fn.locals[target];
    const set = (value) => out.push(['assign', target, value]);
    const operand = (o) => this.operand(o, cx);
    const u64 = this.types.int('u64');
    const bool = this.types.bool;
    const number = (n, type = u64) => ({ c: BigInt.asUintN(type.bits ?? 8, BigInt(n)), type });
    const binary = (type, kind, a, b) => this.temp(type, fn, out, ['binary', kind, a, b]);
    const widen = (o) => this.temp(u64, fn, out, ['cast', 'exact', o]);
    // The bit of an integer at a position that is known only when it runs.
    const bit = (value, position) => {
      const shifted = binary(u64, ['shr', 'wrapping'], widen(value), position);
      return binary(bool, ['ne'], binary(u64, ['and'], shifted, number(1)), number(0));
    };
    const topBit = (value) => bit(value, number(value.type.bits - 1));
    const active = ([kind, source], index) => {
      const o = operand(source);
      if (kind === 'truelanes') return this.lane(o, index, fn, out);
      if (kind === 'topbits') return topBit(this.lane(o, index, fn, out));
      if (kind === 'setbits') return bit(o, number(index));
      return binary(bool, ['lt'], number(index), widen(o));
    };
    const build = (lane) => {
      const fields = [];
      for (let i = 0; i < Number(to.count); i++) fields.push({ offset: i * to.stride, value: lane(i, to.element) });
      set(['construct', fields, null]);
    };
    const at = (vector, index) => this.temp(vector.type.element, fn, out, ['element', vector, index, vector.type.stride]);
    const inLane = (rvalue, index, type) => {
      const v = fn.locals.length;
      fn.locals.push(type);
      this.types.layout(type);
      this.rvalue(v, rvalue, { ...cx, map: cx.map, lane: { index, out } }, out);
      return { v, type };
    };
    switch (name) {
      case 'eachlane': build((i, type) => inLane(op[1], i, type)); return;
      case 'allonesif': build((i, type) => {
        const holds = inLane(op[1], i, bool);
        return this.temp(type, fn, out, ['select', holds, number(-1, type), number(0, type)]);
      }); return;
      case 'laneindices': build((i, type) => number(i, type)); return;
      case 'select': build((i, type) => {
        const holds = active(op[1], i);
        const a = this.lane(operand(op[2]), i, fn, out);
        const b = this.lane(operand(op[3]), i, fn, out);
        return this.temp(type, fn, out, ['select', holds, a, b]);
      }); return;
      case 'tobools': build((i) => active(op[1], i)); return;
      case 'fold': {
        const source = operand(op[3]);
        let total = operand(op[2]);
        for (let i = 0; i < Number(source.type.count); i++) total = binary(total.type, op[1], total, this.lane(source, i, fn, out));
        set(['use', total]);
        return;
      }
      case 'getlane': set(['element', operand(op[1]), widen(operand(op[2])), operand(op[1]).type.stride]); return;
      case 'setlane': {
        const source = operand(op[1]), position = widen(operand(op[2])), value = operand(op[3]);
        build((i, type) => this.temp(type, fn, out, ['select', binary(bool, ['eq'], position, number(i)), value, this.lane(source, i, fn, out)]));
        return;
      }
      case 'shuffle': {
        const a = operand(op[1]), b = operand(op[2]);
        const n = Number(a.type.count);
        build((i) => (op[3][i] < n ? this.lane(a, op[3][i], fn, out) : this.lane(b, op[3][i] - n, fn, out)));
        return;
      }
      case 'shuffleby': {
        const a = operand(op[1]), b = operand(op[2]), indices = operand(op[3]);
        const n = Number(a.type.count);
        build((i, type) => {
          const index = widen(this.lane(indices, i, fn, out));
          const low = binary(u64, ['and'], index, number(n - 1));
          return this.temp(type, fn, out, ['select', binary(bool, ['lt'], index, number(n)), at(a, low), at(b, low)]);
        });
        return;
      }
      case 'swizzle': {
        const [, block, t, ix] = op;
        const table = operand(t), indices = operand(ix);
        const size = block ?? Number(table.type.count);
        build((i, type) => {
          const index = widen(this.lane(indices, i, fn, out));
          const start = block === null ? 0 : i - (i % block);
          const where = binary(u64, ['add', 'wrapping'], number(start), binary(u64, ['rem', 'wrapping'], index, number(size)));
          return this.temp(type, fn, out, ['select', binary(bool, ['lt'], index, number(size)), at(table, where), number(0, type)]);
        });
        return;
      }
      case 'tobitmask': {
        const mask = operand(op[1]);
        let bits = number(0);
        for (let i = 0; i < Number(mask.type.count); i++) {
          const lane = this.lane(mask, i, fn, out);
          const holds = lane.type === bool ? lane : topBit(lane);
          const one = this.temp(u64, fn, out, ['select', holds, number(1n << BigInt(i)), number(0)]);
          bits = binary(u64, ['or'], bits, one);
        }
        set(['use', bits]);
        return;
      }
      case 'fromarray': case 'toarray': case 'reinterpret': set(['transmute', operand(op[1])]); return;
      default: refuse(`the SIMD operation \`${name}\` isn't supported`);
    }
  }

  implConstant(target, witness, trait, index, cx) {
    for (;;) {
      const impl = this.types.impl(witness);
      const constant = impl.trait === trait ? impl.constants[index] : null;
      if (!constant) refuse('a constant that the impl doesn\'t have');
      const type = cx.fn.locals[target];
      if (constant[0] === 'static') {
        const base = { static: this.static(constant[1]), type: this.types.ptr };
        return ['assign', target, ['load', { base, steps: [], type, unaligned: false }]];
      }
      if (constant[0] === 'constparameter') return ['assign', target, ['use', { c: this.argument(witness, constant[1]).value, type }]];
      witness = this.argument(witness, constant[1]);
      trait = constant[2];
      index = constant[3];
    }
  }

  argument(witness, parameter) {
    return this.types.implEnv(witness)[parameter] ?? refuse('a witness has no such argument');
  }

  rvalue(target, r, cx, out) {
    const to = cx.fn.locals[target];
    const set = (value) => out.push(['assign', target, value]);
    const number = (n) => set(['use', { c: BigInt(n), type: to }]);
    const operand = (o) => this.operand(o, cx);
    switch (r[0]) {
      case 'use': set(['use', operand(r[1])]); return;
      case 'unary': set(['unary', r[1], operand(r[3])]); return;
      case 'binary': set(['binary', r[1], operand(r[3]), operand(r[4])]); return;
      case 'muladd': set(['muladd', operand(r[3]), operand(r[4]), operand(r[5])]); return;
      case 'cast': set(['cast', r[1], operand(r[4]), r[5]]); return;
      case 'choosebits': set(['use', operand(r[2])]); return;
      case 'construct': {
        const type = this.concrete(r[1], cx.env);
        const fields = r[3].map((o, i) => ({ offset: this.types.field(type, r[2], i).offset, value: operand(o) }));
        const variant = type.k === 'instance' ? type.variants[r[2]] : null;
        const tag = variant && variant.tag !== null ? { offset: type.tag.offset, size: type.tag.size, value: variant.tag } : null;
        set(['construct', fields, tag]);
        return;
      }
      case 'extract': {
        const from = operand(r[1]);
        if (from.v === undefined) refuse('a field of a constant');
        const field = this.types.field(from.type, r[2], r[3]);
        set(['extract', from, field.offset, field.type]);
        return;
      }
      case 'variantof': {
        const from = operand(r[1]);
        set(['variant', { value: from }, tagging(this.types, from.type)]);
        return;
      }
      case 'variantat': {
        const place = this.place(r[1], cx);
        set(['variant', { place }, tagging(this.types, place.type)]);
        return;
      }
      case 'load': set(['load', this.place(r[1], cx)]); return;
      case 'addressof': set(['addressof', this.place(r[1], cx)]); return;
      case 'sizeof': number(this.concrete(r[1], cx.env).layout.size); return;
      case 'alignof': number(this.concrete(r[1], cx.env).layout.align); return;
      case 'sizefrom': this.generic(r[1], null, cx, out, (t) => [['assign', target, ['use', { c: BigInt(this.types.layout(this.typeOf(t)).size), type: to }]]]); return;
      case 'alignfrom': this.generic(r[1], null, cx, out, (t) => [['assign', target, ['use', { c: BigInt(this.types.layout(this.typeOf(t)).align), type: to }]]]); return;
      case 'constvalue': number(cx.env[r[1]].value); return;
      case 'issame': this.generic(r[1], null, cx, out, (a) => { const found = []; this.generic(r[2], null, cx, found, (b) => [['assign', target, ['use', { c: a === b ? 1n : 0n, type: to }]]]); return found; }); return;
      case 'fnpointer': this.callee(r[1], cx, out, (c) => (c.fn ? [['assign', target, ['function', c.fn]]] : [['assign', target, ['use', c.pointer]]])); return;
      case 'cfnpointer': refuse('a pointer to a C function (foreign code) isn\'t supported'); return;
      case 'tablepointer': set(['table', this.table(cx.env[r[1]])]); return;
      case 'staticpointer': set(['static', this.static(r[1]), 0]); return;
      case 'tlspointer': set(['static', this.threadLocal(r[1]), 0]); return;
      case 'intrinsic': this.intrinsic(target, r[1], r[2].map(operand), cx, out); return;
      default: refuse(`the value \`${r[0]}\` isn't supported`);
    }
  }

  intrinsic(target, i, args, cx, out) {
    const set = (value) => out.push(['assign', target, value]);
    switch (i.name) {
      case 'black_box': set(['use', args[0]]); return;
      case 'prefetch': case 'spin_loop': case 'fence': return;
      case 'select': set(['select', args[0], args[1], args[2]]); return;
      case 'spawn':
        if (!this.trapThreads) refuse('threads (`spawn`) aren\'t supported');
        out.push(['abort', 'user']);
        return;
      case 'syscall': set(['syscall', i.call, args]); return;
      case 'transmute': set(['transmute', args[0]]); return;
      case 'repeat': {
        const to = this.concrete(i.ty, cx.env);
        set(['repeat', args[0], Number(to.count), to.stride]);
        return;
      }
      case 'wide': {
        const pair = this.concrete(i.ty, cx.env);
        const offsets = [0, 1].map((n) => this.types.field(pair, 0, n));
        set(['wide', i.op, args, offsets]);
        return;
      }
      default: {
        const type = i.ty ? this.concrete(i.ty, cx.env) : null;
        set(['intrinsic', i.name, args, type, i.op]);
      }
    }
  }

  static(id) {
    // The runtime defines this one: where the arguments and the environment
    // start. The host fills it before `main`.
    if (id === 2001n) {
      this.inputs ??= this.data('inputs', 'inputs', { size: 48, align: 8 });
      return this.inputs;
    }
    const key = `static ${id}`;
    let found = this.staticsByKey.get(key);
    if (found) return found;
    const d = this.items.declaration(id).value;
    if (d.kind !== 'static') refuse(`${this.items.declaration(id).name} isn't a static`);
    const env = this.types.instantiate({ count: 0, terms: d.terms }, []);
    const type = this.concrete(d.ty, env);
    found = this.data(key, this.items.declaration(id).name, type.layout);
    this.pending.push(() => this.encode(found, 0, d.initial, type, env));
    return found;
  }

  threadLocal(id) {
    const key = `local ${id}`;
    let found = this.staticsByKey.get(key);
    if (found) return found;
    const d = this.items.declaration(id).value;
    if (d.kind !== 'threadlocal') refuse(`${this.items.declaration(id).name} isn't a thread local`);
    const type = this.concrete(d.ty, this.types.instantiate({ count: 0, terms: d.terms }, []));
    return this.data(key, this.items.declaration(id).name, type.layout);
  }

  data(key, name, layout) {
    const found = { index: this.statics.length, name, size: layout.size, align: layout.align, bytes: new Uint8Array(layout.size), relocations: [] };
    this.statics.push(found);
    this.staticsByKey.set(key, found);
    return found;
  }

  // Writes a constant into a static's first bytes.
  encode(to, at, constant, type, env) {
    const put = (offset, size, bits) => {
      for (let n = 0; n < size; n++) to.bytes[offset + n] = Number((bits >> BigInt(8 * n)) & 255n);
    };
    switch (constant[0]) {
      case 'scalar': if (type.layout.size && type.k !== 'maybeuninit') put(at, type.layout.size, constant[2]); return;
      case 'aggregate': {
        const [, , variant, fields] = constant;
        if (fields.bytes) { to.bytes.set(fields.bytes, at); return; }
        fields.forEach((f, i) => {
          const field = this.types.field(type, variant, i);
          this.encode(to, at + field.offset, f, field.type, env);
        });
        const v = type.k === 'instance' ? type.variants[variant] : null;
        if (v && v.tag !== null) put(at + type.tag.offset, type.tag.size, v.tag);
        return;
      }
      case 'function': to.relocations.push({ offset: at, function: this.instance(constant[1], constant[2].map((i) => env[i])) }); return;
      case 'table': to.relocations.push({ offset: at, table: this.table(env[constant[1]]) }); return;
      case 'static': to.relocations.push({ offset: at, static: this.static(constant[1]), addend: Number(constant[2]) }); return;
      case 'repeat': {
        const [, , count, element] = constant;
        for (let n = 0; n < Number(count); n++) this.encode(to, at + n * type.stride, element, type.element, env);
        return;
      }
      default: refuse(`the constant \`${constant[0]}\` isn't supported`);
    }
  }
}

// How to read which variant a value of this type has.
function tagging(types, type) {
  types.layout(type);
  if (type.k !== 'instance') refuse('the variant of something that isn\'t an enum');
  const numbers = type.variants.map((v, index) => ({ index, tag: v.tag })).filter((v) => v.tag !== null);
  return { offset: type.tag.offset, size: type.tag.size, numbers, untagged: type.untagged };
}

