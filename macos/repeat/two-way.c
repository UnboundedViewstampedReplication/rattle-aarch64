// SPDX-License-Identifier: Apache-2.0
/* guest.rs's unix() in C: both ends send 1..100000 bytes at once, shut down, and read to the end.
   two-way SECONDS: stops at the first read that still sleeps 5 s after every writer has shut down. */
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

static int end[2];
static size_t size[2];
static atomic_size_t got[2];
static atomic_long rounds;
static atomic_int shut, over;
static char data[100000];

static void *writer(void *which) {
    int own = (int)(long)which;
    for (size_t done = 0; done < size[own];) {
        ssize_t some = write(end[own], data, size[own] - done);
        if (some <= 0) perror("write"), exit(2);
        done += some;
    }
    if (shutdown(end[own], SHUT_WR)) perror("shutdown"), exit(2);
    ++shut;
    return 0;
}

static void *both(void *which) {
    int own = (int)(long)which;
    pthread_t thread;
    char buffer[8192];
    ssize_t some;
    pthread_create(&thread, NULL, writer, which);
    while ((some = read(end[own], buffer, sizeof buffer)) > 0) got[own] += some;
    ++over;
    pthread_join(thread, NULL);
    return 0;
}

static void *watch(void *unused) {
    for (long last = -1; last != rounds || shut < 2 || over == 2;) last = rounds, sleep(5);
    for (int own = 0; own < 2; ++own) {
        char byte;
        ssize_t some = got[own] == size[!own] ? recv(end[own], &byte, 1, MSG_DONTWAIT) : -2;
        printf("round %ld, end %d: %zu of %zu bytes read; another recv gives %zd\n",
               (long)rounds, own, (size_t)got[own], size[!own], some);
    }
    exit(1);
    return unused;
}

int main(int count, char **words) {
    if (count < 2) return 2;
    time_t stop = time(NULL) + atoi(words[1]);
    pthread_t thread, other;
    srandom(getpid());
    pthread_create(&other, NULL, watch, NULL);
    for (; time(NULL) < stop; ++rounds) {
        shut = over = 0, got[0] = got[1] = 0;
        size[0] = 1 + random() % sizeof data, size[1] = 1 + random() % sizeof data;
        if (socketpair(AF_UNIX, SOCK_STREAM, 0, end)) return perror("socketpair"), 2;
        pthread_create(&thread, NULL, both, (void *)0);
        both((void *)1);
        pthread_join(thread, NULL);
        close(end[0]);
        close(end[1]);
    }
    printf("%ld rounds, no stall\n", (long)rounds);
}
