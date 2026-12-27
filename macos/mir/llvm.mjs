// SPDX-License-Identifier: Apache-2.0
// The typed program as textual LLVM IR, for an AArch64 Mac. It links with
// runtime.c. Every local is a stack slot, so that LLVM's own passes make the
// registers; every function body is its basic blocks from cfg.mjs.
import { blocks } from './cfg.mjs';
import { ABORTS, refuse } from './read.mjs';
import { scalarClass } from './program.mjs';

export const TARGET = 'arm64-apple-macosx26.0';
export const SYSTEM_CALLS = ['read', 'write', 'report', 'exit_group', 'clock_gettime', 'nanosleep', 'open', 'openat', 'close', 'lseek', 'getrandom', 'fstat', 'newfstatat', 'ftruncate', 'readv', 'writev'];

const bytesOf = (type) => type.layout.size;
// The LLVM type of a value of this type, or null if it has no bytes.
export function llvmType(type) {
  switch (scalarClass(type)) {
    case 'none': return null;
    case 'f32': return 'float';
    case 'f64': return 'double';
    case 'mem': return type.k === 'int' ? 'i128' : `[${bytesOf(type)} x i8]`;
    default: return `i${8 * bytesOf(type)}`;
  }
}
const isInt = (type) => scalarClass(type) === 'i32' || scalarClass(type) === 'i64' || type.k === 'int';
const inMemory = (type) => scalarClass(type) === 'mem' && type.k !== 'int';

export const symbol = (fn) => `@"${fn.name.replace(/[^\x20-\x7e]|["\\]/g, '_')}#${fn.index}"`;

export function signature(fn) {
  const params = fn.params.map((type, n) => ({ type, n })).filter((p) => scalarClass(p.type) !== 'none');
  const out = inMemory(fn.result) ? ['ptr'] : [];
  const result = inMemory(fn.result) ? 'void' : llvmType(fn.result) ?? 'void';
  return { result, params: [...out, ...params.map((p) => (inMemory(p.type) ? 'ptr' : llvmType(p.type)))], positions: params };
}

class Body {
  constructor(module, fn) {
    this.m = module;
    this.fn = fn;
    this.lines = [];
    this.slots = [];
    this.next = 0;
    this.labels = 0;
  }
  emit(text) { this.lines.push(`  ${text}`); }
  value_(text) { const name = `%v${this.next++}`; this.emit(`${name} = ${text}`); return name; }
  label(name) { this.lines.push(`${name}:`); }
  fresh() { return `x${this.labels++}`; }
  alloc(size, align) {
    const name = `%a${this.next++}`;
    this.slots.push(`  ${name} = alloca [${Math.max(size, 1)} x i8], align ${Math.max(align, 1)}`);
    return name;
  }
  slot(v) { return `%l${v}`; }
  at(pointer, offset) { return offset === 0 ? pointer : this.value_(`getelementptr i8, ptr ${pointer}, i64 ${offset}`); }
  copy(to, from, size) { if (size) this.emit(`call void @llvm.memmove.p0.p0.i64(ptr ${to}, ptr ${from}, i64 ${size}, i1 false)`); }
  pointer(o) { return this.value_(`inttoptr i64 ${this.value(o)} to ptr`); }

  // A scalar operand as an LLVM value.
  value(o) {
    const type = llvmType(o.type);
    if (inMemory(o.type)) refuse(`a value of type ${this.m.program.types.name(o.type)} used as a number`);
    if (o.v !== undefined) return this.value_(`load ${type}, ptr ${this.slot(o.v)}`);
    if (type === 'float') return this.value_(`bitcast i32 ${o.c} to float`);
    if (type === 'double') return this.value_(`bitcast i64 ${o.c} to double`);
    return `${BigInt.asIntN(8 * bytesOf(o.type), o.c)}`;
  }
  // The address of an operand's bytes.
  address(o) {
    if (o.v !== undefined) return this.slot(o.v);
    const size = bytesOf(o.type);
    const at = this.alloc(size, o.type.layout.align);
    this.emit(`call void @llvm.memset.p0.i64(ptr ${at}, i8 0, i64 ${size}, i1 false)`);
    for (let half = 0; o.c && half * 8 < Math.min(size, 16); half++) {
      this.emit(`store i64 ${BigInt.asIntN(64, o.c >> BigInt(half * 64))}, ptr ${this.at(at, half * 8)}, align 1`);
    }
    return at;
  }
  // Writes an operand's bytes at a pointer.
  write(to, o) {
    if (scalarClass(o.type) === 'none') return;
    if (inMemory(o.type)) this.copy(to, this.address(o), bytesOf(o.type));
    else this.emit(`store ${llvmType(o.type)} ${this.value(o)}, ptr ${to}, align 1`);
  }
  // Reads local `v` from a pointer.
  read(v, from) {
    const type = this.fn.locals[v];
    if (scalarClass(type) === 'none') return;
    if (inMemory(type)) this.copy(this.slot(v), from, bytesOf(type));
    else this.set(v, this.value_(`load ${llvmType(type)}, ptr ${from}, align 1`));
  }
  set(v, value) { this.emit(`store ${llvmType(this.fn.locals[v])} ${value}, ptr ${this.slot(v)}`); }

  place(p) {
    let at = this.pointer(p.base);
    for (const step of p.steps) {
      if (step.offset !== undefined) at = this.at(at, step.offset);
      else {
        const index = this.value(step.index);
        const bytes = this.value_(`mul i64 ${index}, ${step.stride}`);
        at = this.value_(`getelementptr i8, ptr ${at}, i64 ${bytes}`);
      }
    }
    return at;
  }

  // An integer of another width, keeping its value.
  resize(value, from, to, signed) {
    if (from === to) return value;
    const [a, b] = [Number(from.slice(1)), Number(to.slice(1))];
    return this.value_(`${a > b ? 'trunc' : signed ? 'sext' : 'zext'} ${from} ${value} to ${to}`);
  }
  truth(o) { return this.value_(`trunc ${llvmType(o.type)} ${this.value(o)} to i1`); }

  intrinsicCall(name, type, args) {
    const suffix = { float: 'f32', double: 'f64' }[type] ?? type;
    const full = `@llvm.${name}.${suffix}`;
    this.m.declare(`declare ${type} ${full}(${args.map((a) => a[0]).join(', ')})`);
    return this.value_(`call ${type} ${full}(${args.map((a) => a.join(' ')).join(', ')})`);
  }

  binary(op, mode, a, b) {
    const type = llvmType(a.type);
    const x = this.value(a);
    let y = this.value(b);
    const signed = !!a.type.signed;
    if (scalarClass(a.type) === 'f32' || scalarClass(a.type) === 'f64') {
      const compare = { eq: 'oeq', ne: 'une', lt: 'olt', gt: 'ogt', le: 'ole', ge: 'oge' }[op];
      if (compare) return ['i1', this.value_(`fcmp ${compare} ${type} ${x}, ${y}`)];
      const simple = { add: 'fadd', sub: 'fsub', mul: 'fmul', div: 'fdiv', rem: 'frem' }[op];
      if (simple) return [type, this.value_(`${simple} ${type} ${x}, ${y}`)];
      const call = { min: 'minnum', max: 'maxnum', minimum: 'minimum', maximum: 'maximum', copysign: 'copysign' }[op];
      if (call) return [type, this.intrinsicCall(call, type, [[type, x], [type, y]])];
      return refuse(`the operator \`${op}\` on floats isn't supported`);
    }
    const compare = { eq: 'eq', ne: 'ne', lt: signed ? 'slt' : 'ult', gt: signed ? 'sgt' : 'ugt', le: signed ? 'sle' : 'ule', ge: signed ? 'sge' : 'uge' };
    if (compare[op]) return ['i1', this.value_(`icmp ${compare[op]} ${type} ${x}, ${y}`)];
    if (op === 'cmp') {
      const more = this.value_(`zext i1 ${this.value_(`icmp ${compare.gt} ${type} ${x}, ${y}`)} to i8`);
      const less = this.value_(`zext i1 ${this.value_(`icmp ${compare.lt} ${type} ${x}, ${y}`)} to i8`);
      return ['i8', this.value_(`sub i8 ${more}, ${less}`)];
    }
    y = this.resize(y, llvmType(b.type), type, !!b.type.signed);
    const bits = Number(type.slice(1));
    const s = signed ? 's' : 'u';
    if (mode === 'saturating') {
      if (op === 'add' || op === 'sub') return [type, this.intrinsicCall(`${s}${op}.sat`, type, [[type, x], [type, y]])];
      if (op !== 'mul') refuse(`a saturating \`${op}\` isn't supported`);
      const pair = `{ ${type}, i1 }`;
      this.m.declare(`declare ${pair} @llvm.${s}mul.with.overflow.${type}(${type}, ${type})`);
      const both = this.value_(`call ${pair} @llvm.${s}mul.with.overflow.${type}(${type} ${x}, ${type} ${y})`);
      const low = this.value_(`extractvalue ${pair} ${both}, 0`), over = this.value_(`extractvalue ${pair} ${both}, 1`);
      let bound = `${(1n << BigInt(bits)) - 1n}`;
      if (signed) {
        const sign = this.value_(`xor ${type} ${x}, ${y}`);
        const negative = this.value_(`icmp slt ${type} ${sign}, 0`);
        bound = this.value_(`select i1 ${negative}, ${type} ${-(1n << BigInt(bits - 1))}, ${type} ${(1n << BigInt(bits - 1)) - 1n}`);
      }
      return [type, this.value_(`select i1 ${over}, ${type} ${bound}, ${type} ${low}`)];
    }
    if (['add', 'sub', 'mul', 'and', 'or', 'xor'].includes(op)) return [type, this.value_(`${op} ${type} ${x}, ${y}`)];
    if (op === 'nand') return [type, this.value_(`xor ${type} ${this.value_(`and ${type} ${x}, ${y}`)}, -1`)];
    if (op === 'div' || op === 'rem') {
      if (!signed) return [type, this.value_(`u${op} ${type} ${x}, ${y}`)];
      // The least number by -1 wraps natively and is undefined in LLVM.
      const minus = this.value_(`icmp eq ${type} ${y}, -1`);
      const safe = this.value_(`select i1 ${minus}, ${type} 1, ${type} ${y}`);
      const done = this.value_(`s${op} ${type} ${x}, ${safe}`);
      const other = op === 'div' ? this.value_(`sub ${type} 0, ${x}`) : '0';
      return [type, this.value_(`select i1 ${minus}, ${type} ${other}, ${type} ${done}`)];
    }
    if (op === 'min' || op === 'max') return [type, this.intrinsicCall(`${s}${op}`, type, [[type, x], [type, y]])];
    if (op === 'shl' || op === 'shr') {
      const count = this.value_(`and ${type} ${y}, ${bits - 1}`);
      return [type, this.value_(`${op === 'shl' ? 'shl' : signed ? 'ashr' : 'lshr'} ${type} ${x}, ${count}`)];
    }
    if (op === 'rotl' || op === 'rotr') return [type, this.intrinsicCall(op === 'rotl' ? 'fshl' : 'fshr', type, [[type, x], [type, x], [type, y]])];
    return refuse(`the operator \`${op}\` on integers isn't supported`);
  }

  // Puts a result of type `type` into local `v`, whose own width may differ.
  put(v, [type, value], signed = false) {
    const to = llvmType(this.fn.locals[v]);
    if (to === null) return;
    this.set(v, type === to ? value : this.resize(value, type, to, signed));
  }

  unary(v, [name, mode, rounding], a) {
    const type = llvmType(a.type);
    const x = this.value(a);
    if (type === 'float' || type === 'double') {
      if (name === 'isnan') return this.put(v, ['i1', this.value_(`fcmp uno ${type} ${x}, ${x}`)]);
      if (name === 'neg') return this.put(v, [type, this.value_(`fneg ${type} ${x}`)]);
      if (name === 'canonical') return this.put(v, [type, x]);
      const call = name === 'abs' ? 'fabs' : name === 'sqrt' ? 'sqrt' : name === 'towhole' ? { up: 'ceil', down: 'floor', zero: 'trunc', even: 'roundeven', away: 'round' }[rounding] : null;
      if (!call) refuse(`\`${name}\` on floats isn't supported`);
      return this.put(v, [type, this.intrinsicCall(call, type, [[type, x]])]);
    }
    const one = [[type, x]];
    switch (name) {
      case 'not': return this.put(v, [type, this.value_(`xor ${type} ${x}, ${a.type.k === 'bool' ? 1 : -1}`)]);
      case 'neg': return this.put(v, [type, this.value_(`sub ${type} 0, ${x}`)]);
      case 'abs': return this.put(v, [type, this.intrinsicCall('abs', type, [...one, ['i1', 'false']])]);
      case 'ctlz': case 'cttz': return this.put(v, [type, this.intrinsicCall(name, type, [...one, ['i1', 'false']])]);
      case 'ctpop': case 'bswap': case 'bitreverse': return this.put(v, [type, this.intrinsicCall(name, type, one)]);
      default: return refuse(`the operator \`${name}\` isn't supported`);
    }
  }

  cast(v, kind, a, mode) {
    const to = this.fn.locals[v], from = a.type;
    const t = llvmType(to), f = llvmType(from);
    if (t === null) return;
    if (kind === 'bits') return this.transmute(v, a);
    const x = this.value(a);
    const fromFloat = from.k === 'float', toFloat = to.k === 'float';
    if (!fromFloat && !toFloat) {
      if (kind !== 'saturate') return this.set(v, this.resize(x, f, t, !!from.signed));
      // Compare where every value of both types fits.
      const wide = 'i130';
      let value = this.value_(`${from.signed ? 'sext' : 'zext'} ${f} ${x} to ${wide}`);
      const bits = BigInt(Number(t.slice(1)));
      const max = (1n << (bits - (to.signed ? 1n : 0n))) - 1n, min = to.signed ? -(1n << (bits - 1n)) : 0n;
      value = this.intrinsicCall('smin', wide, [[wide, value], [wide, `${max}`]]);
      value = this.intrinsicCall('smax', wide, [[wide, value], [wide, `${min}`]]);
      return this.set(v, this.value_(`trunc ${wide} ${value} to ${t}`));
    }
    if (fromFloat && toFloat) {
      if (f === t) return this.set(v, x);
      return this.set(v, this.value_(`${f === 'double' ? 'fptrunc' : 'fpext'} ${f} ${x} to ${t}`));
    }
    if (toFloat) {
      if (mode && mode !== 'anynan' && mode !== 'strict') refuse('a rounding mode on a cast to a float isn\'t supported');
      return this.set(v, this.value_(`${from.signed ? 's' : 'u'}itofp ${f} ${x} to ${t}`));
    }
    const name = `@llvm.fpto${to.signed ? 's' : 'u'}i.sat.${t}.${f === 'double' ? 'f64' : 'f32'}`;
    this.m.declare(`declare ${t} ${name}(${f})`);
    return this.set(v, this.value_(`call ${t} ${name}(${f} ${x})`));
  }

  transmute(v, a) {
    const to = this.fn.locals[v];
    if (scalarClass(to) === 'none') return;
    const at = this.alloc(Math.max(bytesOf(to), bytesOf(a.type)), 16);
    this.write(at, a);
    this.read(v, at);
  }

  assign(v, r) {
    const to = this.fn.locals[v];
    const none = scalarClass(to) === 'none';
    switch (r[0]) {
      case 'use': if (!none) { if (inMemory(to)) this.copy(this.slot(v), this.address(r[1]), bytesOf(to)); else this.set(v, this.value(r[1])); } return;
      case 'binary': if (!none) this.put(v, this.binary(r[1][0], r[1][1], r[2], r[3])); return;
      case 'unary': if (!none) this.unary(v, r[1], r[2]); return;
      case 'cast': this.cast(v, r[1], r[2], r[3]); return;
      case 'construct': {
        const [, fields, tag] = r;
        if (none) return;
        // Build aside, as a field may be the target itself.
        const at = this.alloc(bytesOf(to), to.layout.align);
        for (const f of fields) this.write(this.at(at, f.offset), f.value);
        if (tag && tag.size) this.emit(`store i${8 * tag.size} ${BigInt.asIntN(8 * tag.size, BigInt(tag.value))}, ptr ${this.at(at, tag.offset)}, align 1`);
        this.copy(this.slot(v), at, bytesOf(to));
        return;
      }
      case 'extract': if (!none) this.read(v, this.at(this.address(r[1]), r[2])); return;
      case 'element': {
        const [, vector, index, stride] = r;
        const bytes = this.value_(`mul i64 ${this.value(index)}, ${stride}`);
        this.read(v, this.value_(`getelementptr i8, ptr ${this.address(vector)}, i64 ${bytes}`));
        return;
      }
      case 'variant': {
        const [, from, t] = r;
        const type = llvmType(to);
        let index = `${t.untagged ?? 0}`;
        if (t.size) {
          const source = from.value ? this.address(from.value) : this.place(from.place);
          const width = `i${8 * t.size}`;
          const tag = this.value_(`load ${width}, ptr ${this.at(source, t.offset)}, align 1`);
          for (const n of t.numbers) {
            const is = this.value_(`icmp eq ${width} ${tag}, ${BigInt.asIntN(8 * t.size, BigInt(n.tag))}`);
            index = this.value_(`select i1 ${is}, ${type} ${n.index}, ${type} ${index}`);
          }
        }
        this.set(v, index);
        return;
      }
      case 'load': this.read(v, this.place(r[1])); return;
      case 'addressof': this.set(v, this.value_(`ptrtoint ptr ${this.place(r[1])} to i64`)); return;
      case 'static': if (!none) this.set(v, this.value_(`add i64 ptrtoint (ptr @s${r[1].index} to i64), ${r[2]}`)); return;
      case 'function': this.set(v, this.value_(`ptrtoint ptr ${symbol(r[1])} to i64`)); return;
      case 'table': this.set(v, `${r[1] + 1}`); return;
      case 'select': {
        const [, test, a, b] = r;
        if (none) return;
        const is = this.truth(test);
        if (inMemory(to)) this.copy(this.slot(v), this.value_(`select i1 ${is}, ptr ${this.address(a)}, ptr ${this.address(b)}`), bytesOf(to));
        else this.set(v, this.value_(`select i1 ${is}, ${llvmType(to)} ${this.value(a)}, ${llvmType(to)} ${this.value(b)}`));
        return;
      }
      case 'muladd': {
        const type = llvmType(to);
        if (type !== 'float' && type !== 'double') refuse('a fused multiply and add on integers isn\'t supported');
        this.set(v, this.intrinsicCall('fma', type, [1, 2, 3].map((i) => [type, this.value(r[i])])));
        return;
      }
      case 'syscall': {
        const [, name, args] = r;
        if (!SYSTEM_CALLS.includes(name)) refuse(`the system call \`${name}\` isn't supported`);
        const values = args.map((a) => `i64 ${this.resize(this.value(a), llvmType(a.type), 'i64', !!a.type.signed)}`);
        this.m.declare(`declare i64 @mir_${name}(${args.map(() => 'i64').join(', ')})`);
        const result = this.value_(`call i64 @mir_${name}(${values.join(', ')})`);
        if (!none) this.put(v, ['i64', result], true);
        return;
      }
      case 'transmute': this.transmute(v, r[1]); return;
      case 'repeat': {
        const [, element, count, stride] = r;
        if (none || scalarClass(element.type) === 'none' || !count) return;
        const at = this.alloc(bytesOf(to), to.layout.align);
        const counter = this.alloc(8, 8);
        const [top, body, done] = [this.fresh(), this.fresh(), this.fresh()];
        this.emit(`store i64 0, ptr ${counter}`);
        this.emit(`br label %${top}`);
        this.label(top);
        const i = this.value_(`load i64, ptr ${counter}`);
        this.emit(`br i1 ${this.value_(`icmp ult i64 ${i}, ${count}`)}, label %${body}, label %${done}`);
        this.label(body);
        this.write(this.value_(`getelementptr i8, ptr ${at}, i64 ${this.value_(`mul i64 ${i}, ${stride}`)}`), element);
        this.emit(`store i64 ${this.value_(`add i64 ${i}, 1`)}, ptr ${counter}`);
        this.emit(`br label %${top}`);
        this.label(done);
        this.copy(this.slot(v), at, bytesOf(to));
        return;
      }
      case 'wide': this.wide(v, r[1], r[2], r[3]); return;
      case 'intrinsic': this.intrinsic(v, r[1], r[2], r[3], r[4]); return;
      default: refuse(`the value \`${r[0]}\` isn't supported`);
    }
  }

  // Operations with two results: a low half, and a high half or a flag.
  wide(v, op, args, offsets) {
    const type = llvmType(args[0].type), bits = Number(type.slice(1));
    const s = args[0].type.signed ? 's' : 'u';
    const values = args.map((a) => this.value(a));
    const results = [];
    if (op === 'widening_mul') {
      const wide = `i${2 * bits}`;
      const [a, b, c, d] = values.map((value, i) => this.resize(value, llvmType(args[i].type), wide, !!args[0].type.signed));
      let product = this.value_(`mul ${wide} ${a}, ${b}`);
      for (const more of [c, d]) if (more !== undefined) product = this.value_(`add ${wide} ${product}, ${more}`);
      results.push(this.resize(product, wide, type), this.resize(this.value_(`lshr ${wide} ${product}, ${bits}`), wide, type));
    } else {
      const kind = { overflowing_add: 'add', overflowing_sub: 'sub', overflowing_mul: 'mul' }[op];
      if (!kind) refuse(`\`${op}\` isn't supported`);
      // In a type two bits wider, the exact result fits.
      const wide = kind === 'mul' ? `i${2 * bits}` : `i${bits + 2}`;
      const [a, b, carry] = values.map((value, i) => this.resize(value, llvmType(args[i].type), wide, i < 2 && s === 's'));
      let exact = this.value_(`${kind} ${wide} ${a}, ${b}`);
      if (carry !== undefined) exact = this.value_(`${kind} ${wide} ${exact}, ${carry}`);
      const low = this.resize(exact, wide, type);
      const back = this.resize(low, type, wide, s === 's');
      results.push(low, this.value_(`zext i1 ${this.value_(`icmp ne ${wide} ${back}, ${exact}`)} to i8`));
    }
    offsets.forEach((field, n) => {
      if (scalarClass(field.type) === 'none') return;
      this.emit(`store ${llvmType(field.type)} ${results[n]}, ptr ${this.at(this.slot(v), field.offset)}, align 1`);
    });
  }

  intrinsic(v, name, args, type, op) {
    const i64 = (o) => this.resize(this.value(o), llvmType(o.type), 'i64', !!o.type.signed);
    const set = (value, from = 'i64') => { if (scalarClass(this.fn.locals[v]) !== 'none') this.put(v, [from, value]); };
    const runtime = (fn, result, values) => {
      this.m.declare(`declare ${result} @mir_${fn}(${values.map(() => 'i64').join(', ')})`);
      const call = `call ${result} @mir_${fn}(${values.map((x) => `i64 ${x}`).join(', ')})`;
      if (result === 'void') this.emit(call); else set(this.value_(call));
    };
    switch (name) {
      case 'offset': set(this.value_(`add i64 ${i64(args[0])}, ${i64(args[1])}`)); return;
      case 'distance': set(this.value_(`sub i64 ${i64(args[0])}, ${i64(args[1])}`)); return;
      case 'addr': case 'expose': case 'with_exposed': set(i64(args[0])); return;
      case 'with_addr': set(i64(args[1])); return;
      case 'map_pages': runtime('map', 'i64', [i64(args[0])]); return;
      case 'unmap_pages': runtime('unmap', 'void', [i64(args[0]), i64(args[1])]); return;
      case 'remap_pages': runtime('remap', 'i64', [i64(args[0]), i64(args[1]), i64(args[2])]); return;
      // There is one thread, so an atomic access is a plain one.
      case 'atomic_load': this.read(v, this.pointer(args[0])); return;
      case 'atomic_store': this.write(this.pointer(args[0]), args[1]); return;
      case 'swap': case 'compare_exchange': case 'fetch': {
        const at = this.pointer(args[0]), t = llvmType(type);
        const old = this.value_(`load ${t}, ptr ${at}, align 1`);
        if (name === 'swap') this.write(at, args[1]);
        else if (name === 'compare_exchange') {
          const [then, done] = [this.fresh(), this.fresh()];
          this.emit(`br i1 ${this.value_(`icmp eq ${t} ${old}, ${this.value(args[1])}`)}, label %${then}, label %${done}`);
          this.label(then);
          this.write(at, args[2]);
          this.emit(`br label %${done}`);
          this.label(done);
        } else {
          // The new value, by the same code as the operator.
          const before = this.alloc(bytesOf(type), type.layout.align);
          this.emit(`store ${t} ${old}, ptr ${before}`);
          const l = this.fn.locals.length;
          this.fn.locals.push(type);
          this.lines.push(`  %l${l} = getelementptr i8, ptr ${before}, i64 0`);
          const [result, value] = this.binary(op, 'wrapping', { v: l, type }, args[1]);
          this.emit(`store ${result} ${value}, ptr ${at}, align 1`);
          this.fn.locals.length = l;
        }
        set(old, t);
        return;
      }
      case 'wake': return;
      case 'wait': this.abort(ABORTS.length); this.label(this.fresh()); return;
      default: refuse(`the intrinsic \`${name}\` isn't supported`);
    }
  }

  abort(kind) {
    this.emit(`call void @mir_abort(i32 ${kind})`);
    this.emit('unreachable');
  }

  call(v, callee, args) {
    const fn = callee.fn;
    const params = fn ? fn.params : args.map((a) => a.type);
    const result = fn ? fn.result : this.fn.locals[v];
    const list = [];
    if (inMemory(result)) list.push(`ptr ${this.slot(v)}`);
    args.forEach((a, n) => {
      if (scalarClass(params[n]) === 'none') return;
      list.push(inMemory(a.type) ? `ptr ${this.address(a)}` : `${llvmType(a.type)} ${this.value(a)}`);
    });
    const returns = inMemory(result) ? 'void' : llvmType(result) ?? 'void';
    const target = fn ? symbol(fn) : this.pointer(callee.pointer);
    const call = `call ${returns} ${target}(${list.join(', ')})`;
    if (returns === 'void') this.emit(call);
    else {
      const value = this.value_(call);
      if (scalarClass(this.fn.locals[v]) !== 'none') this.set(v, value);
    }
  }

  statement(s) {
    switch (s[0]) {
      case 'assign': this.assign(s[1], s[2]); return;
      case 'store': this.write(this.place(s[1]), s[2]); return;
      case 'bulk': {
        const [, v, op, [first, second, size]] = s;
        const length = this.resize(this.value(size), llvmType(size.type), 'i64', false);
        if (op === 'compare') {
          this.m.declare('declare i32 @memcmp(ptr, ptr, i64)');
          const order = this.value_(`call i32 @memcmp(ptr ${this.pointer(first)}, ptr ${this.pointer(second)}, i64 ${length})`);
          const sign = this.intrinsicCall('smax', 'i32', [['i32', order], ['i32', '-1']]);
          this.put(v, ['i32', this.intrinsicCall('smin', 'i32', [['i32', sign], ['i32', '1']])], true);
        } else if (op === 'fill') {
          this.emit(`call void @llvm.memset.p0.i64(ptr ${this.pointer(first)}, i8 ${this.value(second)}, i64 ${length}, i1 false)`);
        } else {
          this.emit(`call void @llvm.memmove.p0.p0.i64(ptr ${this.pointer(first)}, ptr ${this.pointer(second)}, i64 ${length}, i1 false)`);
        }
        return;
      }
      case 'call': this.call(s[1], s[2], s[3]); return;
      case 'storage': {
        const [, v, type] = s;
        const at = this.alloc(bytesOf(type), type.layout.align);
        this.set(v, this.value_(`ptrtoint ptr ${at} to i64`));
        return;
      }
      default: refuse(`the statement \`${s[0]}\` isn't supported`);
    }
  }

  end(terminator, labels) {
    const to = (block) => `label %b${block}`;
    switch (terminator[0]) {
      case 'jump': this.emit(`br ${to(terminator[1])}`); return;
      case 'branch': this.emit(`br i1 ${this.truth(terminator[1])}, ${to(terminator[2])}, ${to(terminator[3])}`); return;
      case 'switch': case 'switchtable': {
        const [kind, o, arms, other] = terminator;
        const type = llvmType(o.type);
        if (!isInt(o.type)) refuse('a switch on something that isn\'t an integer');
        const bits = Number(type.slice(1));
        const cases = [];
        const seen = new Set();
        for (const arm of arms) {
          for (const key of kind === 'switch' ? arm.keys : [BigInt(arm.number + 1)]) {
            const value = BigInt.asIntN(bits, key);
            if (!seen.has(value)) cases.push(`${type} ${value}, ${to(arm.block)}`);
            seen.add(value);
          }
        }
        this.emit(`switch ${type} ${this.value(o)}, ${to(other)} [ ${cases.join(' ')} ]`);
        return;
      }
      case 'resume': {
        const [, state, count] = terminator;
        const bad = this.fresh();
        const type = llvmType(state.type);
        const cases = [...labels].filter(([label]) => label < count).map(([label, block]) => `${type} ${label}, ${to(block)}`);
        this.emit(`switch ${type} ${this.value(state)}, label %${bad} [ ${cases.join(' ')} ]`);
        this.label(bad);
        this.abort(ABORTS.indexOf('user'));
        return;
      }
      case 'return': {
        const o = terminator[1];
        if (inMemory(this.fn.result)) { this.copy('%out', this.address(o), bytesOf(this.fn.result)); this.emit('ret void'); }
        else if (llvmType(this.fn.result) === null) this.emit('ret void');
        else this.emit(`ret ${llvmType(this.fn.result)} ${this.value(o)}`);
        return;
      }
      case 'abort': this.abort(ABORTS.indexOf(terminator[1])); return;
      case 'unreachable': this.emit('unreachable'); return;
      default: refuse(`the end \`${terminator[0]}\` isn't supported`);
    }
  }
}

function define(module, fn) {
  const body = new Body(module, fn);
  const { result, params, positions } = signature(fn);
  const names = [...(inMemory(fn.result) ? ['%out'] : []), ...positions.map((p) => `%p${p.n}`)];
  const own = fn.locals.length;
  try {
    const { blocks: list, labels } = blocks(fn.body);
    list.forEach(({ code, end }, k) => {
      body.label(`b${k}`);
      for (const s of code) body.statement(s);
      body.end(end, labels);
    });
  } catch (error) {
    if (error.name === 'Refused' && !error.located) { error.message = `${fn.name}: ${error.message}`; error.located = true; }
    throw error;
  }
  fn.locals.length = own;
  const entry = ['start:'];
  fn.locals.forEach((type, v) => {
    if (scalarClass(type) !== 'none') entry.push(`  %l${v} = alloca [${Math.max(bytesOf(type), 1)} x i8], align ${Math.max(type.layout.align, 1)}`);
  });
  entry.push(...body.slots);
  for (const { type, n } of positions) {
    if (inMemory(type)) entry.push(`  call void @llvm.memcpy.p0.p0.i64(ptr %l${n}, ptr %p${n}, i64 ${bytesOf(type)}, i1 false)`);
    else entry.push(`  store ${llvmType(type)} %p${n}, ptr %l${n}`);
  }
  entry.push('  br label %b0');
  return `define ${result} ${symbol(fn)}(${params.map((t, i) => `${t} ${names[i]}`).join(', ')}) {\n${entry.join('\n')}\n${body.lines.join('\n')}\n}\n`;
}

// Static data as a packed struct: runs of bytes, and the addresses between.
function global(program, s) {
  const relocations = [...s.relocations].sort((a, b) => a.offset - b.offset);
  const fields = [];
  let at = 0;
  const bytes = (end) => {
    if (end > at) fields.push([`[${end - at} x i8]`, `c"${[...s.bytes.slice(at, end)].map((b) => `\\${b.toString(16).padStart(2, '0')}`).join('')}"`]);
    at = end;
  };
  for (const r of relocations) {
    bytes(r.offset);
    const value = r.function ? `ptrtoint (ptr ${symbol(r.function)} to i64)` : r.table !== undefined ? `${r.table + 1}` : `add (i64 ptrtoint (ptr @s${r.static.index} to i64), i64 ${r.addend})`;
    fields.push(['i64', value]);
    at += 8;
  }
  bytes(s.size);
  const name = s === program.inputs ? '@mir_inputs' : `@s${s.index}`;
  return `${name} = ${s === program.inputs ? '' : 'internal '}global <{ ${fields.map((f) => f[0]).join(', ')} }> <{ ${fields.map((f) => `${f[0]} ${f[1]}`).join(', ')} }>, align ${Math.max(s.align, 1)}`;
}

// `exports` maps a C name to a function of the program.
export function emit(program, exports) {
  const declarations = new Set([
    'declare void @llvm.memcpy.p0.p0.i64(ptr, ptr, i64, i1)',
    'declare void @llvm.memmove.p0.p0.i64(ptr, ptr, i64, i1)',
    'declare void @llvm.memset.p0.i64(ptr, i8, i64, i1)',
    'declare void @mir_abort(i32)',
  ]);
  const module = { program, declare: (line) => declarations.add(line) };
  const functions = program.functions.map((fn) => define(module, fn));
  const globals = program.statics.map((s) => global(program, s));
  // The inputs' static has its own name, as the runtime writes it.
  if (program.inputs) globals.push(`@s${program.inputs.index} = internal alias i8, ptr @mir_inputs`);
  else globals.push('@mir_inputs = global [48 x i8] zeroinitializer, align 8');
  const wrappers = [...exports].map(([name, fn]) => {
    const { result, params } = signature(fn);
    const list = params.map((t, i) => `${t} %a${i}`).join(', ');
    const call = `call ${result} ${symbol(fn)}(${list})`;
    return `define ${result} @${name}(${list}) {\n${result === 'void' ? `  ${call}\n  ret void` : `  %r = ${call}\n  ret ${result} %r`}\n}\n`;
  });
  return [`target triple = "${TARGET}"`, ...declarations, ...globals, ...functions, ...wrappers].join('\n') + '\n';
}
