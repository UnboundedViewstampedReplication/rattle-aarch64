// SPDX-License-Identifier: Apache-2.0
/* Runs a Linux program and writes down each write that it asks of the kernel, and how many system
   calls it makes from its first instruction to its end. It works for a static program too.
     trace RECORD SHORT INTERRUPT PROGRAM [ARGUMENT...]
   RECORD is an existing file with room for the records. No write takes more than SHORT bytes, and
   every write of the number INTERRUPT ends with EINTR and does nothing. 0 leaves either out. */
#include <elf.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/ptrace.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/uio.h>
#include <sys/user.h>
#include <sys/wait.h>
#include <unistd.h>

#include "record.h"

#ifdef __aarch64__
typedef struct user_regs_struct registers;
#define COUNT(r) (r).regs[2]
#define ANSWER(r) (r).regs[0]
#else
typedef struct user_regs_struct registers;
#define COUNT(r) (r).rdx
#define ANSWER(r) (r).rax
#endif

static __attribute__((noreturn)) void stop(const char *what) {
    perror(what);
    exit(125);
}
static void move(int request, pid_t pid, registers *r) {
    struct iovec part = {r, sizeof *r};
    if (ptrace(request, pid, NT_PRSTATUS, &part)) stop("registers");
}
/* Makes the kernel skip the call that is about to begin. */
static void skip(pid_t pid, registers *r) {
#ifdef __aarch64__
    int none = -1;
    struct iovec part = {&none, sizeof none};
    (void)r;
    if (ptrace(PTRACE_SETREGSET, pid, NT_ARM_SYSTEM_CALL, &part)) stop("skip");
#else
    r->orig_rax = -1;
    move(PTRACE_SETREGSET, pid, r);
#endif
}

/* The bytes of a list of buffers, which the program's memory holds. */
static uint64_t listed(pid_t pid, uint64_t at, uint64_t count) {
    uint64_t all = 0;
    for (uint64_t i = 0; i < count; ++i) {
        errno = 0;
        all += (uint64_t)ptrace(PTRACE_PEEKDATA, pid, at + 16 * i + 8, 0);
        if (errno) stop("list");
    }
    return all;
}

int main(int count, char **words) {
    struct stat status;
    if (count < 5) return 125;
    int fd = open(words[1], O_RDWR | O_CLOEXEC);
    if (fd < 0 || fstat(fd, &status)) stop(words[1]);
    struct header *header = mmap(NULL, status.st_size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (header == MAP_FAILED) stop("map");
    struct record *records = (struct record *)(header + 1), *it = NULL;
    uint64_t room = (status.st_size - sizeof *header) / sizeof *records;
    uint64_t most = strtoull(words[2], NULL, 10), interrupt = strtoull(words[3], NULL, 10), calls = 0;

    pid_t pid = fork();
    if (pid < 0) stop("fork");
    if (!pid) {
        if (ptrace(PTRACE_TRACEME, 0, 0, 0)) stop("trace");
        execv(words[4], words + 4);
        stop(words[4]);
    }
    int state, inside = 0, skipped = 0, sent = 0;
    if (waitpid(pid, &state, 0) != pid || !WIFSTOPPED(state)) return 125;
    if (ptrace(PTRACE_SETOPTIONS, pid, 0, PTRACE_O_TRACESYSGOOD | PTRACE_O_EXITKILL)) stop("options");
    registers r;
    uint64_t asked = 0;
    for (;;) {
        if (ptrace(PTRACE_SYSCALL, pid, 0, sent) && errno != ESRCH) stop("go on");
        if (waitpid(pid, &state, 0) != pid) stop("wait");
        if (WIFEXITED(state) || WIFSIGNALED(state)) break;
        sent = 0;
        if (WSTOPSIG(state) != (SIGTRAP | 0x80)) {
            sent = WSTOPSIG(state);
            continue;
        }
        inside = !inside;
        if (inside) {
            struct __ptrace_syscall_info info;
            if (ptrace(PTRACE_GET_SYSCALL_INFO, pid, sizeof info, &info) <= 0) stop("call");
            if (info.op != PTRACE_SYSCALL_INFO_ENTRY) stop("not the start of a call");
            ++calls;
            uint64_t number = info.entry.nr;
            if (number == SYS_clone) stop("a second thread");
            if (number != SYS_write && number != SYS_pwrite64 && number != SYS_writev) continue;
            if (header->writes == room) stop("no room for records");
            it = &records[header->writes++];
            it->fd = (int)info.entry.args[0];
            asked = info.entry.args[2];
            it->asked = number == SYS_writev ? listed(pid, info.entry.args[1], asked) : asked;
            skipped = interrupt && header->writes % interrupt == 0;
            if (!skipped && !(most && number != SYS_writev && asked > most)) continue;
            move(PTRACE_GETREGSET, pid, &r);
            if (skipped) {
                skip(pid, &r);
            } else {
                COUNT(r) = most;
                move(PTRACE_SETREGSET, pid, &r);
            }
        } else if (it) {
            move(PTRACE_GETREGSET, pid, &r);
            if (skipped) ANSWER(r) = -EINTR;
            COUNT(r) = asked; /* a system call leaves the program this register */
            move(PTRACE_SETREGSET, pid, &r);
            int64_t answer = (int64_t)ANSWER(r);
            it->taken = answer < 0 ? -1 : answer;
            it->error = answer < 0 ? (int)-answer : 0;
            it = NULL;
        }
    }
    header->calls = calls;
    if (WIFEXITED(state)) return WEXITSTATUS(state);
    /* End the same way, without a second core file. */
    signal(WTERMSIG(state), SIG_DFL);
    kill(getpid(), WTERMSIG(state));
    return 125;
}
