// SPDX-License-Identifier: Apache-2.0
// How a program ends in each of its trap cases:  stops PROGRAM CLASS FIRST END
//
// It traces the program, so that it sees the signal of a panic before macOS writes a crash
// report for it. It prints one line for each case: the number, `signal` or `exit` with its
// number, how many bytes went to stdout, and stderr in hexadecimal.

#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/ptrace.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

#ifdef __APPLE__
static void trace_me(void) { ptrace(PT_TRACE_ME, 0, 0, 0); }
static int go_on(pid_t child, int signal) { return ptrace(PT_CONTINUE, child, (caddr_t)1, signal); }
#else
static void trace_me(void) { ptrace(PTRACE_TRACEME, 0, 0, 0); }
static int go_on(pid_t child, int signal) { return ptrace(PTRACE_CONT, child, 0, (long)signal); }
#endif

/// How many seconds a case may take before it starts again.
#define LIMIT 20

static void fail(const char *what) {
    perror(what);
    exit(1);
}

/// Reads what is in the pipe. No case writes more than a pipe holds.
static size_t drain(int from, unsigned char *into, size_t room) {
    size_t length = 0;
    ssize_t count;
    while (length < room && (count = read(from, into + length, room - length)) > 0) {
        length += (size_t)count;
    }
    close(from);
    return length;
}

static void run(char *program, char *class, int number) {
    int out[2], err[2], status, signal = 0;
    char text[16];
    snprintf(text, sizeof text, "%d", number);
    if (pipe(out) || pipe(err)) fail("pipe");
    pid_t child = fork();
    if (child < 0) fail("fork");
    if (child == 0) {
        dup2(out[1], 1);
        dup2(err[1], 2);
        close(out[0]), close(out[1]), close(err[0]), close(err[1]);
        alarm(60);
        trace_me();
        execl(program, program, class, "trap", text, (char *)0);
        _exit(127);
    }
    close(out[1]), close(err[1]);

    // The first stop is the end of `execl`.
    if (waitpid(child, &status, 0) != child) fail("waitpid");
    if (!WIFSTOPPED(status) || WSTOPSIG(status) != SIGTRAP) {
        fprintf(stderr, "case %d did not start\n", number);
        exit(1);
    }
    // Rust handles a fault itself, to say that the stack overflowed.
    int faults = 0, pass = 0;
    for (;;) {
        if (go_on(child, pass)) fail("ptrace");
        if (waitpid(child, &status, 0) != child) fail("waitpid");
        if (!WIFSTOPPED(status)) break;
        signal = WSTOPSIG(status);
        if ((signal == SIGSEGV || signal == SIGBUS) && faults++ == 0) {
            pass = signal;
            continue;
        }
        // On macOS, a stopped child can outlive a SIGKILL until its tracer ends, so this doesn't
        // wait for its end. What it wrote is in the pipes already.
        kill(child, SIGKILL);
        fcntl(out[0], F_SETFL, O_NONBLOCK), fcntl(err[0], F_SETFL, O_NONBLOCK);
        break;
    }

    alarm(0);
    static unsigned char bytes[1 << 16];
    size_t shown = drain(out[0], bytes, sizeof bytes);
    if (signal) printf("%d signal %d %zu ", number, signal, shown);
    else if (WIFSIGNALED(status)) printf("%d signal %d %zu ", number, WTERMSIG(status), shown);
    else printf("%d exit %d %zu ", number, WEXITSTATUS(status), shown);
    size_t length = drain(err[0], bytes, sizeof bytes);
    printf("x");
    for (size_t at = 0; at < length; at++) printf("%02x", bytes[at]);
    printf("\n");
}

int main(int count, char **words) {
    if (count != 5) {
        fprintf(stderr, "usage: stops PROGRAM CLASS FIRST END\n");
        return 2;
    }
    setvbuf(stdout, 0, _IOLBF, 0);
    for (int number = atoi(words[3]); number < atoi(words[4]); number++) {
        // Each case has a tracer of its own, whose end takes the case with it. On a busy Mac, a
        // case rarely stays suspended after its first `PT_CONTINUE`, before any of its own code
        // ran. So a tracer has a time limit, and the case then starts again.
        int status, tries = 0;
        do {
            pid_t tracer = fork();
            if (tracer < 0) fail("fork");
            if (tracer == 0) {
                alarm(LIMIT);
                run(words[1], words[2], number);
                fflush(stdout);
                _exit(0);
            }
            if (waitpid(tracer, &status, 0) != tracer) fail("waitpid");
        } while (WIFSIGNALED(status) && WTERMSIG(status) == SIGALRM && ++tries < 5);
        if (tries) fprintf(stderr, "case %d: %d tries ended by the time limit\n", number, tries);
        if (!WIFEXITED(status) || WEXITSTATUS(status)) return 1;
    }
    return 0;
}
