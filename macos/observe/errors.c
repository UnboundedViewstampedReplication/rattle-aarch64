// SPDX-License-Identifier: Apache-2.0
// The calls of errors.rt made with libSystem: each line is the call, errno and its name.
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>

#define N(x) case x: return #x;
static const char *name(int number) {
    switch (number) {
    N(ENOENT) N(ENOTDIR) N(EISDIR) N(EEXIST) N(ENOTEMPTY) N(ENAMETOOLONG) N(ELOOP)
    N(EAGAIN) N(ESPIPE) N(EADDRINUSE) N(ECONNREFUSED)
    default: return "other";
    }
}

static void say(const char *call, long result) {
    int number = errno;
    if (result >= 0)
        printf("%s succeeded\n", call);
    else
        printf("%s %d %s\n", call, number, name(number));
}

static struct sockaddr_in loopback(in_port_t port) {
    struct sockaddr_in a = {.sin_len = sizeof a, .sin_family = AF_INET, .sin_port = port};
    a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    return a;
}

static int bound(int kind, int nonblocking, in_port_t *port) {
    struct sockaddr_in a = loopback(0);
    socklen_t length = sizeof a;
    int s = socket(AF_INET, kind, 0);
    if (nonblocking) fcntl(s, F_SETFL, O_NONBLOCK);
    bind(s, (struct sockaddr *)&a, sizeof a);
    getsockname(s, (struct sockaddr *)&a, &length);
    *port = a.sin_port;
    return s;
}

int main(void) {
    char bytes[8], long_name[301];
    in_port_t port, taken, silent;
    mkdir("dir", 0777);
    mkdir("dir/inner", 0777);
    close(open("file", O_WRONLY | O_CREAT, 0666));
    symlink("loop", "loop");
    memset(long_name, 'n', 300);
    long_name[300] = 0;

#ifdef PLANT
    say("open_missing", open("file/missing", O_RDONLY)); // the wrong failure
#else
    say("open_missing", open("missing", O_RDONLY));
#endif
    say("open_through_file", open("file/x", O_RDONLY));
    say("open_directory_to_write", open("dir", O_WRONLY));
    say("create_new_existing", open("file", O_WRONLY | O_CREAT | O_EXCL, 0666));
    say("mkdir_existing", mkdir("dir", 0777));
    say("rmdir_not_empty", rmdir("dir"));
    say("name_too_long", open(long_name, O_RDONLY));
    say("link_loop", open("loop", O_RDONLY));

    int datagram = bound(SOCK_DGRAM, 1, &port);
    say("udp_receive_empty", recv(datagram, bytes, sizeof bytes, 0));
    int listener = bound(SOCK_STREAM, 1, &port);
    listen(listener, 4);
    say("accept_nobody", accept(listener, 0, 0));
    struct sockaddr_in to = loopback(port);
    int client = socket(AF_INET, SOCK_STREAM, 0);
    connect(client, (struct sockaddr *)&to, sizeof to);
    int peer = -1;
    for (int tries = 0; peer < 0 && tries < 1000000; tries++)
        peer = accept(listener, 0, 0);
    fcntl(peer, F_SETFL, O_NONBLOCK);
    say("tcp_read_empty", read(peer, bytes, sizeof bytes));

    int ends[2];
    pipe(ends);
    say("pipe_read_at", pread(ends[0], bytes, sizeof bytes, 0));
    say("pipe_write_at", pwrite(ends[1], "x", 1, 0));

    bound(SOCK_STREAM, 0, &taken);
    to = loopback(taken);
    int second = socket(AF_INET, SOCK_STREAM, 0);
    say("bind_port_in_use", bind(second, (struct sockaddr *)&to, sizeof to));
    // A port that was just free, with nothing listening on it any more.
    close(bound(SOCK_STREAM, 0, &silent));
    to = loopback(silent);
    int refused = socket(AF_INET, SOCK_STREAM, 0);
    say("connect_refused", connect(refused, (struct sockaddr *)&to, sizeof to));
    return 0;
}
