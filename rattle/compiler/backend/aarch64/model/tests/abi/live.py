#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
"""live.py WORK: compares the facts of the generated model in WORK/model with the running kernel,
which the programs `live`, `entry` and `svc` in WORK show, and the call tables of the runtime and of
stage 0 with the model's numbers. check.sh runs it."""
import gzip
import os
import re
import struct
import subprocess
import sys

import gen

HERE = os.path.dirname(os.path.abspath(__file__))
RATTLE = os.path.normpath(os.path.join(HERE, '..', '..', '..', '..', '..', '..'))
HEADERS = '/usr/include:/usr/include/aarch64-linux-gnu'

# Name of a fact and its AnTT expression.
FACTS = [('pageBytes', 'pageBytes')]
FACTS += [(n, 'Limits.' + n) for n in
          ('taskSize', 'userPages', 'TASK_UNMAPPED_BASE', 'ELF_ET_DYN_BASE', 'maxShift', 'ARCH_MMAP_RND_BITS_MAX',
           'stackJitter', 'stackShift', 'brkShift', 'hugePage', 'NR_syscalls', 'auxvEntries')]
FACTS += [(n, 'Sigframe.' + n) for n in
          ('uc', 'regs', 'sp', 'pc', 'pstate', 'reserved', 'fpsimdBytes', 'frameBytes')]
FACTS += [(n, 'Signal.' + n) for n in ('SIGTRAP', 'SIGILL', 'SIGSEGV')]
FACTS += [(n, 'Bits.toNat Signal.' + n) for n in
          ('FPSIMD_MAGIC', 'TRAP_BRKPT', 'ILL_ILLOPC', 'SEGV_MAPERR', 'SEGV_ACCERR')]
FACTS += [('EM_AARCH64', 'ElfNumbers.EM_AARCH64')]


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def write(path, text):
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)


def numbers(text):
    return [int(x) for x in re.findall(r'\d+', text)]


def run(cmd, binary=False, cwd=None):
    r = subprocess.run(cmd, capture_output=True, text=not binary, cwd=cwd)
    if r.returncode:
        sys.exit('error: %s: %s' % (' '.join(cmd[:4]), (r.stderr or r.stdout)[-3000:]))
    return r.stdout


def nf(user, module, name):
    out = run([os.environ.get('ANTT', 'antt'), 'nf', '--whole', 'src/%s.antt' % module, name], cwd=user)
    return '\n'.join(l for l in out.splitlines() if not l.startswith('src/'))


def live_module(user, vdso):
    """`Live`: the facts, and the vDSO of this kernel as the Elf and Host modules read it."""
    data = ',\n'.join('  ' + ', '.join('%d # 8' % b for b in vdso[i:i + 16]) for i in range(0, len(vdso), 16))
    write(os.path.join(user, 'src', 'Live.antt'), """use X86.Base.Address.{pageBytes}
use X86.Base.Bits
use X86.Base.Bits.{Byte}
use X86.Init.{Bool, List, Nat, Option, [], addNat, eqNat, false, none, some, true, if◌then◌else◌, ◌#◌, ◌==◌, ◌∷◌, ◌++◌, ◌+◌}
use X86.Std.List
use X86.Std.Option
use X86User.Abi.Elf
use X86User.Abi.Elf.{eqKind}
use X86User.Abi.ElfNumbers
use X86User.Abi.Limits
use X86User.Abi.Sigframe
use X86User.Abi.Signal
use X86User.Abi.Sysno
use X86User.Abi.Vdso.{vdsoNames, vdsoPrefix}
use X86User.Linux.Host.{Vdso-valid}
use X86User.Linux.State.{Vdso}

unfoldable pub facts : List Nat
facts = [ %s ]

unfoldable pub unimplemented : List Nat
unimplemented = Sysno.unimplemented

unfoldable pub unassigned : List Nat
unassigned = List.flatMap (λ r. [ r.0, r.1 ]) Sysno.unassigned

unfoldable pub file : Elf.File
file = Elf.File-ofList [
%s
]

unfoldable pub addr : Option Nat → Nat
addr none = 99999999
addr (some a) = a

-- The names of `vdsoNames`, each ended by a zero, and the address of each in the file.
unfoldable pub vdsoFlat : List Nat
vdsoFlat = List.flatMap (λ p. List.map Bits.toNat (vdsoPrefix ++ p.1) ++ [ 0 ]) vdsoNames

unfoldable pub symbolAddrs : List Nat
symbolAddrs = List.map (λ p. addr (Elf.findSymbol file (vdsoPrefix ++ p.1))) vdsoNames

-- This kernel's vDSO as a `Vdso` of the model, and whether a host may hold it.
unfoldable pub vdso : Vdso
vdso = record {
  size = Bits.ofNat 30 %d;
  byte = Elf.File-get file;
  entries = List.map (λ p. (addr (Elf.findSymbol file (vdsoPrefix ++ p.1)), p.0)) vdsoNames;
  aboveStack = false;
}

unfoldable pub valid : Nat
valid = if Vdso-valid vdso then 1 else 0

unfoldable pub isElf : Nat
isElf = if Elf.isElf file then 1 else 0

unfoldable pub isDyn : Nat
isDyn = if Option.any (λ e. e.kind == Elf.Kind.dyn) (Elf.parse file) then 1 else 0
""" % (', '.join(e for _, e in FACTS), data, len(vdso)))


def kernel_calls(work):
    """name -> number of the system calls in the headers, and the newer ones of newer.txt."""
    out = ['#include <stdio.h>', '#include <asm/unistd.h>', 'int main(void) {']
    for c in gen.all_calls(HEADERS):
        out += ['#ifdef __NR_%s' % c, '  printf("%s %%d\\n", __NR_%s);' % (c, c), '#endif']
    write(os.path.join(work, 'nr.c'), '\n'.join(out + ['  return 0;', '}']) + '\n')
    run(['gcc', '-w', '-o', os.path.join(work, 'nr'), os.path.join(work, 'nr.c')])
    calls = {k: int(v) for k, v in (l.split() for l in run([os.path.join(work, 'nr')]).splitlines())}
    for name, number in gen.table(os.path.join(HERE, 'newer.txt')).items():
        calls.setdefault(name, int(number))
    return calls


def table_numbers(sysno):
    return [(int(n), name.rstrip('_')) for n, name in re.findall(r'^\s+\((\d+), (\w+)\),', sysno, re.M)]


def call_tables(work, user, calls_rt):
    """Compares the numbers in the runtime's table of calls and in stage 0's with the model's."""
    number = {name: n for n, name in table_numbers(read(os.path.join(user, 'src', 'Abi', 'Sysno.antt'))) if n < 2 ** 32}
    name_of = {n: c for c, n in number.items()}
    kernel = set(kernel_calls(work).values())
    x86 = table_numbers(read(os.path.join(RATTLE, 'build', 'x86-model', 'x86-user', 'Abi', 'Sysno.antt')))
    rows = re.findall(r'\("([a-z0-9_]+)", (\d+), (\d+), ([A-Z_0-9]+)\)', read(calls_rt))
    if not rows or not x86:
        sys.exit('error: no rows in calls.rt or in x86-64\'s Sysno')
    wrong = same = standins = 0
    for name, n, _, form in rows:
        n = int(n)
        if n not in kernel:
            print('error: runtime row %s: number %d is no call of Linux' % (name, n))
            wrong += 1
        elif form == 'PLAIN' and name in number:
            if number[name] != n:
                print('error: runtime row %s: %d, and Sysno has %d' % (name, n, number[name]))
                wrong += 1
            else:
                same += 1
        elif n not in name_of:
            print('note: runtime row %s (%s): number %d is a call that Sysno does not have' % (name, form, n))
        else:
            standins += 1
    print('runtime table calls.rt: %d rows, %d plain rows are the call of that name, %d name another call, %d differ'
          % (len(rows), same, standins, wrong))
    s0 = numbers(nf(user, 'Stage0Table', 'stage0'))
    if len(s0) != 470:
        sys.exit('error: stage 0\'s table gave %d numbers' % len(s0))
    agree = differ = 0
    for x, name in x86:
        a, mine = s0[x], number.get(name)
        if mine is not None and a == mine:
            agree += 1
        elif a == 99999 or (mine is None and a != 99999):
            if a != 99999:
                print('note: stage 0 gives x86-64 call %s (%d) the number %d (%s), and Sysno has no call of that name'
                      % (name, x, a, name_of.get(a, 'no call in Sysno')))
        else:
            print('error: stage 0 gives %s (%d) the number %d, and Sysno has %d' % (name, x, a, mine))
            differ += 1
    print('stage 0 table Numbers.antt: %d of the x86-64 calls have the number that Sysno has, %d differ' % (agree, differ))
    return wrong + differ


def main():
    work = sys.argv[1]
    user = os.path.join(work, 'model', 'user')
    live = os.path.join(work, 'live')
    vdso = list(bytes(numbers(run([live, 'vdso-bytes']))))
    live_module(user, vdso)
    write(os.path.join(user, 'src', 'Stage0.antt'),
          read(os.path.join(RATTLE, 'bootstrap', 'backend-aarch64', 'src', 'Runtime', 'Numbers.antt')))
    write(os.path.join(user, 'src', 'Stage0Table.antt'), """use X86User.Stage0
from Prim.Native.Nat use ℕ
from std.List use List, map
from std.Option use Option, none, some
use X86.Std.List

unfoldable pub code : Option ℕ → ℕ
code none = 99999
code (some n) = n

unfoldable pub stage0 : List ℕ
stage0 = map (λ n. code (Stage0.a64_number n)) (List.range 470)
""")
    with open(os.path.join(user, 'src', 'Lib.antt'), 'a') as f:
        f.write('\npub mod Live\npub mod Stage0\npub mod Stage0Table\n')

    values = numbers(nf(user, 'Live', 'facts'))
    if len(values) != len(FACTS):
        sys.exit('error: AnTT gave %d facts for %d names' % (len(values), len(FACTS)))
    f = dict(zip((n for n, _ in FACTS), values))
    one = lambda name: numbers(nf(user, 'Live', name))
    bad = checks = 0

    def need(ok, what):
        nonlocal bad, checks
        checks += 1
        if not ok:
            print('error: %s' % what)
            bad += 1

    # The configuration of this kernel.
    if os.path.exists('/proc/config.gz'):
        cfg = gzip.open('/proc/config.gz', 'rt').read()
        need('CONFIG_ARM64_VA_BITS=48' in cfg and 'CONFIG_ARM64_4K_PAGES=y' in cfg,
             'the kernel is not built for 48-bit addresses and 4 KiB pages, as `Limits` assumes')
        m = re.search(r'CONFIG_ARCH_MMAP_RND_BITS_MAX=(\d+)', cfg)
        need(m and int(m.group(1)) == f['ARCH_MMAP_RND_BITS_MAX'], 'ARCH_MMAP_RND_BITS_MAX')
    else:
        print('note: no /proc/config.gz, so the configuration is not checked')
    # The frame of a handler, and its first registers.
    out = dict(l.split(None, 1) for l in run([live, 'sigframe']).splitlines() if ' ' in l)
    at = lambda k: int(out[k])
    for key, want in [('frame_uc_offset', f['uc']), ('frame_regs_offset', f['regs']), ('frame_sp_offset', f['sp']),
                      ('frame_pc_offset', f['pc']), ('frame_fpsimd_offset', f['reserved']),
                      ('frame_vregs_offset', f['reserved'] + 16), ('entry_x2_minus_x1', f['uc']),
                      ('entry_x29_minus_sp', f['frameBytes'])]:
        need(at(key) == want, '%s is %d, and the model has %d' % (key, at(key), want))
    need(out['frame_pstate_follows_pc'].strip() == '1' and f['pc'] + 8 == f['pstate'], 'pstate does not follow pc')
    for k in ('entry_x0_is_signo', 'entry_x1_is_sp', 'entry_sp_aligned16', 'entry_x30_is_vdso_sigreturn'):
        need(out[k].strip() == '1', k)
    # What the frame shows of an exception.
    fs = {}
    for l in run([live, 'faultstate']).splitlines():
        w = l.split()
        if w[0] == 'fs':
            fs[int(w[1])] = dict(zip(w[2::2], w[3::2]))
    address = lambda step: int(fs[step]['fault_address'], 16)
    esr = int(fs[2]['esr'], 16)
    need(address(2) == 16 and esr >> 26 == 0x24 and esr >> 25 & 1 and esr >> 6 & 1,
         'a store to page 0 gives address %s and status %s' % (fs[2]['fault_address'], fs[2]['esr']))
    need(fs[4]['si_addr_is_pc'] == '1', 'the address of brk is not the instruction')
    need(address(5) == 0 and fs[5]['esr'] == '0xffffffffffffffff' and fs[5]['si_addr_is_pc'] == '1',
         'an undefined instruction gives address %s and status %s' % (fs[5]['fault_address'], fs[5]['esr']))
    # A system call keeps every register but x0, the flags and the vector registers.
    sv = subprocess.run([os.path.join(work, 'svc')], capture_output=True).stdout
    need(len(sv) == 768, 'the program of `svc.s` wrote %d bytes' % len(sv))
    if len(sv) == 768:
        word = lambda k: int.from_bytes(sv[8 * k:8 * k + 8], 'little')
        need(word(0) > 0, 'getpid gave %d' % word(0))
        for k in range(1, 31):
            want = 172 if k == 8 else 0xA5A5000000000100 + k
            need(word(k) == want, 'after a system call x%d is %#x, not %#x' % (k, word(k), want))
        need(word(31) == 0xA0000000, 'after a system call the flags are %#x' % word(31))
        for k in range(32):
            need(sv[256 + 16 * k:272 + 16 * k] == bytes([k + 1]) * 16, 'after a system call v%d has changed' % k)
    # The faults.
    trap = {}
    for l in run([live, 'traps', str(f['pc'])]).splitlines():
        w = l.split()
        if w[1] != 'sdiv_by_zero':
            trap[w[1]] = (int(w[3]), int(w[5]))
        else:
            need(w[3] == '0' and w[5] == '0', 'an integer division by zero gives %s and signal %s' % (w[3], w[5]))
    for what, sig, code in [('brk', 'SIGTRAP', 'TRAP_BRKPT'), ('udf', 'SIGILL', 'ILL_ILLOPC'),
                            ('load_unmapped', 'SIGSEGV', 'SEGV_MAPERR'), ('store_readonly', 'SIGSEGV', 'SEGV_ACCERR')]:
        need(trap[what] == (f[sig], f[code]), '%s gives %s' % (what, trap[what]))
    # The vDSO.
    vd = run([live, 'vdso']).splitlines()
    funcs = {l.split()[1]: int(l.split()[2], 16) for l in vd if l.startswith('vdso_function')}
    names = bytes(one('vdsoFlat')).decode().split('\0')[:-1]
    need(set(names) == set(funcs), 'the vDSO has %s, and Vdso names %s' % (sorted(funcs), names))
    for n, a in zip(names, one('symbolAddrs')):
        need(funcs.get(n) == a, 'Elf.findSymbol gives %d for %s, and the vDSO has %s' % (a, n, funcs.get(n)))
    machine = int([l for l in vd if l.startswith('vdso_machine')][0].split()[1])
    need(machine == f['EM_AARCH64'], 'the vDSO is for machine %d' % machine)
    need(one('isElf') == [1] and one('isDyn') == [1], 'Elf does not read the vDSO as a shared object')
    need(one('valid') == [1], 'Host.Vdso-valid refuses the vDSO of this kernel')
    # The numbers of no call.
    nums = one('unimplemented')
    gaps = one('unassigned')
    for lo, hi in zip(gaps[0::2], gaps[1::2]):
        nums += range(lo, hi)
    r = run([live, 'enosys'] + [str(n) for n in nums])
    n_enosys, n_eperm, n_other = map(int, re.search(r'enosys_counts enosys (\d+) eperm (\d+) other (\d+)', r).groups())
    need(n_other == 0 and n_enosys + n_eperm == len(nums),
         'unassigned numbers that do not fail with ENOSYS: %s' % r.replace('\n', ' ')[:300])
    if n_eperm:
        print('note: %d of the %d unassigned numbers answer EPERM, from a seccomp filter, so what Linux says of them '
              'is not seen' % (n_eperm, len(nums)))
    # The registers that `execve` leaves (`EntryRegs`).
    entry = run([os.path.join(work, 'entry'), 'a', 'b'], binary=True)
    w = struct.unpack('<%dQ' % (len(entry) // 8), entry)
    need(len(w) == 101, 'entry.s printed %d words' % len(w))
    if len(w) == 101:
        need(not any(w[:31]), 'x0 to x30 at the first instruction are not all zero')
        need(w[31] % 16 == 0, 'sp at the first instruction is %#x' % w[31])
        need(not any(w[32:36]), 'nzcv, tpidr_el0, fpcr and fpsr are %s' % (w[32:36],))
        need(not any(w[36:100]), 'the vector registers are not all zero')
        need(w[100] == 3, 'argc is %d' % w[100])
    # The number of calls.
    top = max(n for n, _ in table_numbers(read(os.path.join(user, 'src', 'Abi', 'Sysno.antt'))) if n < 2 ** 32)
    need(f['NR_syscalls'] == top + 1, 'NR_syscalls is %d, and the last call is %d' % (f['NR_syscalls'], top))
    # The address space.
    space = lambda cmd: dict(l.split() for l in run(cmd).splitlines())
    sp = space([live, 'space'])
    need(int(sp['space_pagesize']) == f['pageBytes'], 'the page is %s bytes' % sp['space_pagesize'])
    need(sp['space_last_page_maps'] == '1' and sp['space_page_at_2_48_maps'] == '0' and f['taskSize'] == 2 ** 48,
         'the address space does not end at 2^48')
    need(f['userPages'] == f['taskSize'] // f['pageBytes'], 'userPages is not the pages below taskSize')
    need(int(sp['space_minsigstksz']) >= f['fpsimdBytes'], 'AT_MINSIGSTKSZ is %s' % sp['space_minsigstksz'])
    need(int(sp['space_auxv_entries']) < f['auxvEntries'], 'the auxiliary vector has %s entries' % sp['space_auxv_entries'])
    huge = '/sys/kernel/mm/transparent_hugepage/hpage_pmd_size'
    if os.path.exists(huge):
        need(int(read(huge)) == f['hugePage'], 'hugePage')
    # ASLR, over many runs. The legacy layout is the one of an unlimited stack.
    stacks, bases, brks, legacy = [], [], [], []
    for _ in range(200):
        o = space([live, 'space'])
        stacks.append(2 ** 48 - int(o['space_stack'], 16))
        bases.append(int(o['space_load_base'], 16))
        brks.append(int(o['space_brk_above_end']))
        legacy.append(int(space(['bash', '-c', 'ulimit -s unlimited && %s space' % live])['space_first_mmap'], 16))
    room = 2 ** 20  # the strings and the auxiliary vector below the top of the stack, and main's frame
    need(0.9 * f['stackShift'] <= max(stacks) <= f['stackShift'] + f['stackJitter'] + room,
         'the stack tops are up to 2^48 - %#x below' % max(stacks))
    need(min(bases) >= f['ELF_ET_DYN_BASE'] & ~0xFFFF and min(bases) - f['ELF_ET_DYN_BASE'] < 2 ** 27
         and max(bases) < f['ELF_ET_DYN_BASE'] + f['maxShift'],
         'a program loads from %#x to %#x' % (min(bases), max(bases)))
    need(0.9 * f['brkShift'] <= max(brks) <= f['brkShift'] + 2 ** 20, 'the heap starts up to %#x above' % max(brks))
    need(min(legacy) >= f['TASK_UNMAPPED_BASE'] and min(legacy) - f['TASK_UNMAPPED_BASE'] < 2 ** 27
         and max(legacy) < f['TASK_UNMAPPED_BASE'] + f['maxShift'],
         'the legacy layout maps from %#x to %#x' % (min(legacy), max(legacy)))
    print('live: %d facts about this kernel checked, %d differ' % (checks, bad))
    calls_rt = os.path.join(RATTLE, 'compiler', 'backend', 'aarch64', 'runtime', 'src', 'calls.rt')
    wrong = call_tables(work, user, calls_rt)
    sys.exit(1 if bad or wrong else 0)


main()
