// SPDX-License-Identifier: Apache-2.0
#include "signals.h"
#include <assert.h>
#include <stdio.h>
int main(void) {
    uint64_t mask = (1ULL << 9) | (1ULL << 14);
    uint64_t args[9] = {UINT32_MAX, (uint64_t)&mask, 8, 0x80000, [8] = 74};
    int fd = rat_signal_call(args);
    assert(fd >= 0 && (fcntl(fd, F_GETFD) & FD_CLOEXEC));
    uint64_t block[9] = {0, (uint64_t)&mask, 0, 8, [8] = 135};
    assert(!rat_signal_call(block));
    alarm(4);
    unsigned char record[128];
    assert(!kill(getpid(), SIGUSR1));
    assert(rat_read(fd, record, sizeof record) == 128 && record[0] == 10);
    assert(!kill(getpid(), SIGTERM));
    assert(rat_read(fd, record, sizeof record) == 128 && record[0] == 15);
    assert(close(fd) == 0);
    assert(rat_read(-1, record, sizeof record) == -9);
    mask = 1ULL << 35;
    assert(rat_signal_call(args) == -22);
    puts("PASS signal subscription, delivery and invalid requests");
}
