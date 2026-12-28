// SPDX-License-Identifier: Apache-2.0
/* Calls the library, and reads the process's number of threads while the call runs: a timer
   interrupts it, and the handler reads /proc/self/status. */
#include <fcntl.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>
#include <unistd.h>

uint64_t sum_squares(uint32_t count);

static volatile sig_atomic_t inside, samples, most;

static void sample(int signal) {
    (void)signal;
    if (!inside) return;
    char status[8192];
    int file = open("/proc/self/status", O_RDONLY);
    ssize_t length = read(file, status, sizeof status - 1);
    close(file);
    if (length <= 0) return;
    status[length] = 0;
    char *line = strstr(status, "\nThreads:");
    if (!line) return;
    int threads = atoi(line + 9);
    if (threads > most) most = threads;
    samples++;
}

int main(void) {
    struct sigaction action = {.sa_handler = sample, .sa_flags = SA_RESTART};
    sigaction(SIGALRM, &action, NULL);
    struct itimerval every = {{0, 1000}, {0, 1000}};
    setitimer(ITIMER_REAL, &every, NULL);
    uint64_t total = 0;
    for (int call = 0; call < 1000 && samples < 5; call++) {
        inside = 1;
        uint64_t got = sum_squares(100000000);
        inside = 0;
        if (call && got != total) return 1;
        total = got;
    }
    printf("sum %llu\nsmall %llu\nsampled %d\nthreads %d\n", (unsigned long long)total,
           (unsigned long long)sum_squares(10), samples >= 5, (int)most);
    return 0;
}
