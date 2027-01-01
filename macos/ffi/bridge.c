// SPDX-License-Identifier: Apache-2.0
/* Synchronous, process-isolated transport. Each call owns one child and one
   socket. Only the host sees the callback address and context pointer. */
#include "rattle.h"
#include <crt_externs.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static int64_t now_ms(void) {
    return (int64_t)(clock_gettime_nsec_np(CLOCK_MONOTONIC) / 1000000);
}

static int launch(const char *path, int fd, pid_t *pid) {
    posix_spawnattr_t attr;
    posix_spawn_file_actions_t files;
    if (posix_spawnattr_init(&attr)) return RAT_SYSTEM;
    if (posix_spawn_file_actions_init(&files)) {
        posix_spawnattr_destroy(&attr);
        return RAT_SYSTEM;
    }
    int status = RAT_SYSTEM;
    if (!posix_spawnattr_setflags(&attr, POSIX_SPAWN_CLOEXEC_DEFAULT) &&
        !posix_spawn_file_actions_adddup2(&files, fd, 0) &&
        !posix_spawn_file_actions_adddup2(&files, fd, 1) &&
        !posix_spawn_file_actions_addopen(&files, 2, "/dev/null", O_WRONLY, 0)) {
        char *argv[] = {(char *)path, NULL};
        status = posix_spawn(pid, path, &files, &attr, argv, *_NSGetEnviron()) ? RAT_SPAWN : 0;
    }
    posix_spawn_file_actions_destroy(&files);
    posix_spawnattr_destroy(&attr);
    return status;
}

static int transfer(int fd, void *buffer, size_t count, int writing, int64_t deadline) {
    unsigned char *p = buffer;
    while (count) {
        int64_t left = deadline - now_ms();
        if (left <= 0) return RAT_TIMEOUT;
        struct pollfd event = {fd, writing ? POLLOUT : POLLIN, 0};
        int ready = poll(&event, 1, (int)left);
        if (!ready) return RAT_TIMEOUT;
        if (ready < 0) {
            if (errno == EINTR) continue;
            return RAT_SYSTEM;
        }
        ssize_t n = writing ? send(fd, p, count, 0) : recv(fd, p, count, 0);
        if (n < 0 && (errno == EINTR || errno == EAGAIN)) continue;
        if (n <= 0) return RAT_PROTOCOL;
        count -= (size_t)n;
        p += n;
    }
    return 0;
}

static int exchange(int fd, uint64_t word, rat_callback callback, void *data,
                    int64_t deadline, uint64_t *answer) {
    for (unsigned i = 0; i <= 64; ++i) {
        int error = transfer(fd, &word, sizeof word, 1, deadline);
        if (error) return error;
        uint64_t frame[2];
        error = transfer(fd, frame, sizeof frame, 0, deadline);
        if (error) return error;
        if (!frame[0]) {
            *answer = frame[1];
            return 0;
        }
        if (frame[0] != 1 || i == 64) return RAT_PROTOCOL;
        if (!callback || callback(data, frame[1], &word)) return RAT_CALLBACK;
    }
    return RAT_PROTOCOL;
}

static int finish(pid_t pid, int error, int64_t deadline) {
    int status;
    for (;;) {
        int64_t left = deadline - now_ms();
        if (left <= 0 && (!error || error == RAT_PROTOCOL)) error = RAT_TIMEOUT;
        int stop = error && error != RAT_PROTOCOL;
        if (stop) kill(pid, SIGKILL);
        pid_t done = waitpid(pid, &status, stop ? 0 : WNOHANG);
        if (done == pid) break;
        if (done < 0 && errno != EINTR) return RAT_SYSTEM;
        if (!done) nanosleep(&(struct timespec){0, 1000000}, NULL);
    }
    if (error && error != RAT_PROTOCOL) return error;
    if (WIFSIGNALED(status)) return 256 + WTERMSIG(status);
    if (!WIFEXITED(status)) return RAT_SYSTEM;
    return WEXITSTATUS(status) ? WEXITSTATUS(status) : error;
}

int rat_call_u64(const char *path, uint64_t word, rat_callback callback,
                 void *data, uint32_t timeout, uint64_t *result) {
    if (!path || *path != '/' || !result || !timeout || timeout > INT_MAX) return RAT_ARGUMENT;
    int64_t deadline = now_ms() + timeout;
    int sockets[2];
    if (socketpair(AF_UNIX, SOCK_STREAM, 0, sockets)) return RAT_SYSTEM;
    int fd = sockets[0];
    // Ensure file actions work even if a caller closed its standard streams.
    int child = fcntl(sockets[1], F_DUPFD_CLOEXEC, 3);
    close(sockets[1]);
    int error = RAT_SYSTEM;
    pid_t pid;
    if (child >= 0 && !fcntl(fd, F_SETFD, FD_CLOEXEC) &&
        !setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &(int){1}, sizeof(int)) &&
        !fcntl(fd, F_SETFL, O_NONBLOCK)) {
        error = launch(path, child, &pid);
    }
    if (child >= 0) close(child);
    uint64_t answer = 0;
    if (!error) {
        error = exchange(fd, word, callback, data, deadline, &answer);
        shutdown(fd, SHUT_RDWR);
        error = finish(pid, error, deadline);
    }
    close(fd);
    if (!error) *result = answer;
    return error;
}
