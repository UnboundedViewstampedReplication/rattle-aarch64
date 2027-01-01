// SPDX-License-Identifier: Apache-2.0
// Runs a program and prints how it ended: `exit N` or `signal N`. The program is traced, so a signal
// stops it before macOS writes a crash report.
#include <signal.h>
#include <stdio.h>
#include <sys/ptrace.h>
#include <sys/wait.h>
#include <unistd.h>

int main(int count, char **words) {
    if (count < 2) return 2;
    pid_t child = fork();
    if (child == 0) {
        alarm(20);
        if (ptrace(PT_TRACE_ME, 0, 0, 0) == 0) execv(words[1], words + 1);
        _exit(127);
    }
    int status;
    if (child < 0 || waitpid(child, &status, 0) != child) return 2;
    // The first stop is the start of the program itself.
    if (!WIFSTOPPED(status) || WSTOPSIG(status) != SIGTRAP) return 2;
    if (ptrace(PT_CONTINUE, child, (caddr_t)1, 0) || waitpid(child, &status, 0) != child) return 2;
    if (WIFEXITED(status)) return printf("exit %d\n", WEXITSTATUS(status)) < 0;
    int signal = WIFSTOPPED(status) ? WSTOPSIG(status) : WTERMSIG(status);
    if (WIFSTOPPED(status)) {
        ptrace(PT_CONTINUE, child, (caddr_t)1, SIGKILL);
        waitpid(child, &status, 0);
    }
    return printf("signal %d\n", signal) < 0;
}
