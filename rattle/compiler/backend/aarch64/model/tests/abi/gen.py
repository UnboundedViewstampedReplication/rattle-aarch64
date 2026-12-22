#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""gen.py: the C programs with which `../../a64-linux/abi.py` asks the headers of the machine."""

import os
import re

# The types whose widths say how to read a C macro that is negative.
WIDTHS = {"U8": 8, "U16": 16, "U32": 32, "U64": 64, "ℕ": None, "Errno": None, "Signo": None}

# The headers of each group, which are compiled by themselves: kernel headers only, so that glibc's
# own definitions of the same names do not come in.
GROUPS = {
    "errno": ["asm/errno.h"],
    "mman": ["asm/mman.h", "linux/mman.h", "asm/fcntl.h", "linux/fcntl.h", "linux/sched.h", "linux/futex.h",
             "linux/membarrier.h", "linux/rseq.h", "linux/random.h", "linux/time.h", "linux/pidfd.h",
             "linux/kcmp.h", "linux/landlock.h", "linux/capability.h", "linux/personality.h"],
    "prctl": ["linux/prctl.h", "linux/keyctl.h", "linux/seccomp.h", "linux/syslog.h",
              "linux/mount.h", "linux/close_range.h", "linux/memfd.h"],
    "ioctl": ["asm/ioctls.h", "linux/fs.h", "linux/fiemap.h", "linux/hdreg.h", "linux/fd.h",
              "linux/cdrom.h", "linux/kd.h", "linux/vt.h", "linux/sockios.h", "linux/if.h",
              "linux/ethtool.h", "linux/nsfs.h", "linux/pidfd.h", "linux/random.h", "linux/f2fs.h",
              "linux/blkzoned.h", "linux/major.h", "asm/termbits.h", "linux/serial.h", "linux/termios.h",
              "linux/blkpg.h", "linux/fsverity.h", "linux/btrfs.h"],
    "ipc": ["linux/ipc.h", "linux/sem.h", "linux/shm.h", "linux/msg.h", "linux/eventpoll.h",
            "linux/limits.h", "linux/uio.h", "linux/resource.h", "linux/poll.h", "linux/quota.h",
            "linux/sched/types.h", "linux/mqueue.h", "linux/socket.h", "linux/sock_diag.h", "linux/net.h",
            "linux/fsconfig.h", "linux/bpf_common.h", "linux/posix_types.h", "linux/lsm.h"],
    "signal": ["asm/signal.h", "asm/siginfo.h", "asm/sigcontext.h", "asm/ucontext.h", "linux/signal.h"],
    "elf": ["linux/elf.h", "linux/elf-em.h", "asm/auxvec.h", "linux/auxvec.h", "asm/ptrace.h",
            "linux/audit.h", "linux/filter.h", "linux/binfmts.h", "linux/limits.h"],
    "wait": ["linux/wait.h", "asm/siginfo.h"],
    "socket": ["asm/socket.h"],
    "netfilter": ["linux/netfilter_ipv4.h", "linux/netfilter_ipv6/ip6_tables.h"],
    "net": ["linux/in.h", "linux/in6.h", "linux/if_packet.h", "linux/tcp.h", "linux/wireless.h", "linux/eventfd.h",
            "linux/icmpv6.h", "linux/udp.h"],
    "mptcp": ["linux/mptcp.h"],
    "misc": ["linux/limits.h", "linux/types.h", "asm/param.h"],
    # glibc's own names, for the few that the kernel keeps to itself.
    "glibc": ["sys/wait.h", "sys/socket.h", "netinet/in.h", "netinet/tcp.h", "fcntl.h", "sys/stat.h"],
}



def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def table(path):
    """The lines `name value` of a file, without comments."""
    out = {}
    for line in read(path).splitlines():
        line = line.split("#")[0].strip()
        if line:
            k, _, v = line.partition(" ")
            out[k] = v.strip()
    return out


def aliases_of(path):
    """The lines `name group expression`: what the name is in the headers of that group."""
    out = {}
    for line in read(path).splitlines():
        line = line.split("#")[0].strip()
        if line:
            k, g, e = line.split(None, 2)
            out[k] = (g, e.strip())
    return out


def c_sources(work, headers_dir, here):
    rows = [line.rstrip("\n").split("\t") for line in open(os.path.join(work, "names.txt"), encoding="utf-8")]
    enums = table(os.path.join(here, "enums.txt"))      # name, group: constants of an enum, which #ifdef does not see
    aliases = aliases_of(os.path.join(here, "aliases.txt"))  # name, group, C expression
    widths = table(os.path.join(here, "widths.txt"))    # name, bits that the value has (a negative C value is cut to them)
    for g, hs in GROUPS.items():
        out = ["/* generated */", "#include <stdio.h>", "#include <stddef.h>"]
        out += ["#include <%s>" % h for h in hs if any(os.path.exists(os.path.join(d, h)) for d in headers_dir.split(":"))]
        out += ["int main(void) {"]
        for (m, n, ty) in rows:
            w = WIDTHS[ty]
            if n in widths:
                w = int(widths[n])
            mask = "" if w is None else " & %s" % ("0xFFFFFFFFFFFFFFFFULL" if w == 64 else "((1ULL << %d) - 1)" % w)
            e = aliases[n][1] if n in aliases else n
            show = '  printf("%s %%llu\\n", (unsigned long long)(%s)%s);' % (n, e, mask)
            if n in enums:
                if enums[n] == g:
                    out += [show]
            elif n in aliases:
                if aliases[n][0] == g:
                    out += ["#ifdef %s" % e, show, "#endif"] if re.fullmatch(r"\w+", e) else [show]
            elif g != "glibc":
                out += ["#ifdef %s" % n, show, "#endif"]
        out += ["  return 0;", "}"]
        with open(os.path.join(work, "consts_%s.c" % g), "w") as f:
            f.write("\n".join(out) + "\n")
    lay = [l.rstrip("\n").split("\t") for l in open(os.path.join(work, "layouts.txt"), encoding="utf-8")]
    out = ["/* generated */", "#include <stdio.h>", "#include <stddef.h>", "#include <linux/types.h>",
           "#include <asm/stat.h>", "#include <linux/eventpoll.h>", "#include <linux/sem.h>", "#include <asm/siginfo.h>",
           "#include <asm/signal.h>", "#include <asm/sigcontext.h>", "#include <asm/ucontext.h>", "int main(void) {"]
    for (m, n, e) in lay:
        out += ['  printf("%s.%s %%llu\\n", (unsigned long long)(%s));' % (m, n, e)]
    out += ["  return 0;", "}"]
    with open(os.path.join(work, "layouts.c"), "w") as f:
        f.write("\n".join(out) + "\n")
    calls = [c.strip() for c in open(os.path.join(work, "calls.txt"), encoding="utf-8")]
    out = ["/* generated */", "#include <stdio.h>", "#include <asm/unistd.h>", "int main(void) {"]
    for c in all_calls(headers_dir):
        out += ["#ifdef __NR_%s" % c, '  printf("all_%s %%d\\n", __NR_%s);' % (c, c), "#endif"]
    for c in calls:
        out += ["#ifdef __NR_%s" % c, '  printf("%s %%d\\n", __NR_%s);' % (c, c), "#else", '  printf("%s absent\\n");' % c, "#endif"]
    out += ["  return 0;", "}"]
    with open(os.path.join(work, "sysno.c"), "w") as f:
        f.write("\n".join(out) + "\n")


def all_calls(headers_dir):
    """The names of all `__NR_` in the headers."""
    for d in headers_dir.split(":"):
        p = os.path.join(d, "asm-generic", "unistd.h")
        if os.path.exists(p):
            return sorted(set(re.findall(r"#\s*define\s+__NR(?:3264)?_(\w+)", read(p))) - {"syscalls", "arch_specific_syscall"})
    return []
