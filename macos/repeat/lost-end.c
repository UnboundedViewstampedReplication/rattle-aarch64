// SPDX-License-Identifier: Apache-2.0
/* cc lost-end.c -o lost-end && ./lost-end SECONDS [poll]
   A fault of macOS 27.3, without Rattle: a read from a Unix stream can sleep on after the other end's
   shutdown. One reader and one shutdown are enough. With a poll before each read it wasn't seen. */
#include <poll.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

static int end[2], polls;
static atomic_long rounds;
static atomic_int shut;

static void *reader(void *unused) {
    char buffer[8192];
    struct pollfd wait = {end[0], POLLIN, 0};
    do if (polls) poll(&wait, 1, -1);
    while (read(end[0], buffer, sizeof buffer) > 0);
    return unused;
}

static void *watch(void *unused) {
    for (long last = -1; last != rounds || !shut;) last = rounds, sleep(5);
    char byte;
    printf("round %ld: the reader still sleeps 5 s after shutdown, while another recv gives %zd\n", (long)rounds,
           recv(end[0], &byte, 1, MSG_DONTWAIT));
    exit(1);
    return unused;
}

int main(int count, char **words) {
    static char data[4000];
    pthread_t thread, other;
    if (count < 2) return fprintf(stderr, "lost-end SECONDS [poll]\n"), 2;
    time_t stop = time(NULL) + atoi(words[1]);
    polls = count > 2;
    pthread_create(&other, NULL, watch, NULL);
    for (; time(NULL) < stop; ++rounds) {
        shut = 0;
        if (socketpair(AF_UNIX, SOCK_STREAM, 0, end)) return perror("socketpair"), 2;
        pthread_create(&thread, NULL, reader, NULL);
        ssize_t size = 1 + random() % sizeof data;
        if (write(end[1], data, size) != size) return perror("write"), 2;
        if (shutdown(end[1], SHUT_WR)) return perror("shutdown"), 2;
        shut = 1;
        pthread_join(thread, NULL);
        close(end[0]);
        close(end[1]);
    }
    printf("%ld rounds, no stall\n", (long)rounds);
}
