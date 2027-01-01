// SPDX-License-Identifier: Apache-2.0
#include "process.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define CHECK(test) do { if (!(test)) { \
    fprintf(stderr, "%s:%d: %s failed (errno %d)\n", __FILE__, __LINE__, #test, errno); \
    exit(1); } } while (0)

int main(int argc, char **argv) {
    if (argc == 2 && !strcmp(argv[1], "pipe")) {
        raise(SIGPIPE);
        return 2;
    }
    if (argc == 3 && !strcmp(argv[1], "args")) {
        sigset_t mask;
        CHECK(sigprocmask(SIG_SETMASK, NULL, &mask) == 0);
        CHECK(!sigismember(&mask, SIGUSR1));
        CHECK(!strcmp(argv[0], "literal argv0") && !strcmp(argv[2], "$HOME * 'two words'"));
        CHECK(getenv("RAT_TEST_CHILD") && !strcmp(getenv("RAT_TEST_CHILD"), "inherited"));
        return 42;
    }
    CHECK(argc == 1);
    alarm(10);
    char *program = realpath(argv[0], NULL);
    CHECK(program);
    CHECK(setenv("RAT_TEST_CHILD", "inherited", 1) == 0);
    CHECK(signal(SIGPIPE, SIG_IGN) != SIG_ERR);
    sigset_t mask;
    sigemptyset(&mask);
    sigaddset(&mask, SIGUSR1);
    CHECK(sigprocmask(SIG_BLOCK, &mask, NULL) == 0);

    char *args[] = {"literal argv0", "args", "$HOME * 'two words'", NULL};
    char *other[] = {"signal", "pipe", NULL};
    CHECK(rat_mac_spawn(NULL, args) == -14 && rat_mac_spawn(program, NULL) == -14);
    CHECK(rat_mac_spawn("relative", args) == -22);
    CHECK(rat_mac_spawn("/dev/null/nonexistent", args) == -20);
    CHECK(rat_mac_wait(0) == -22 && rat_mac_wait(UINT64_MAX) == -22);
    int64_t first = rat_mac_spawn(program, args);
    int64_t second = rat_mac_spawn(program, other);
    CHECK(first > 0 && second > 0 && first != second);
    CHECK(rat_mac_wait(second) == 0x100 + SIGPIPE);
    CHECK(rat_mac_wait(first) == 42);
    CHECK(rat_mac_wait(first) == -10);
    free(program);
    puts("PASS posix_spawn, literal argv, environment, signal defaults, waitpid and errno");
}
