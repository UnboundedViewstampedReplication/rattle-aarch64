/* The same program as process.rt. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;

static int start(void) {
    int pid = fork();
    if (pid < 0) abort();
    return pid;
}

static int child(const char *this, char *const args[], char *const env[]) {
    int pid = start();
    if (pid == 0) {
        execve(this, args, env);
        printf("child could not start: %d\n", errno);
        _exit(126);
    }
    return pid;
}

static int leaving(int code) {
    int pid = start();
    if (pid == 0) _exit(code);
    return pid;
}

static int raising(int signal) {
    int pid = start();
    if (pid == 0) {
        raise(signal);
        _exit(99);
    }
    return pid;
}

static void report(const char *name, int pid) {
    int status = 0;
    int got = wait4(pid, &status, 0, NULL);
    printf("%s: same child %s, status 0x%04x\n", name, got == pid ? "true" : "false", status);
}

static void pipe_of(int ends[2], int flags) {
    if (pipe2(ends, flags)) abort();
}

static int as_child(int argc, char **argv) {
    if (!strcmp(argv[2], "descriptors")) {
        const char *text = "through the inherited descriptor";
        printf("child wrote %zd bytes\n", write(atoi(argv[3]), text, strlen(text)));
        int flags = fcntl(atoi(argv[4]), F_GETFD);
        printf("child finds the private descriptor: %d, error %d\n", flags, flags < 0 ? errno : 0);
        return 10;
    }
    if (!strcmp(argv[2], "arguments")) {
        for (int i = 3; i < argc; i++)
            printf("argument %d: %zu bytes [%s]\n", i - 2, strlen(argv[i]), argv[i]);
        return 11;
    }
    for (char **v = environ; *v; v++) {
        char *equals = strchr(*v, '=');
        printf("variable [%.*s] = [%s]\n", (int)(equals - *v), *v, equals + 1);
    }
    printf("HOME present: %s\n", getenv("HOME") ? "true" : "false");
    return 12;
}

int main(int argc, char **argv) {
    setvbuf(stdout, NULL, _IOLBF, 0);
    char *this = argv[0];
    if (argc > 2 && !strcmp(argv[1], "child")) return as_child(argc, argv);

    int kept[2], private[2];
    pipe_of(kept, 0);
    pipe_of(private, O_CLOEXEC);
    char kept_in[16], private_in[16];
    snprintf(kept_in, sizeof kept_in, "%d", kept[1]);
    snprintf(private_in, sizeof private_in, "%d", private[1]);
    char *none[] = {NULL};
    char *first[] = {this, "child", "descriptors", kept_in, private_in, NULL};
    int pid = child(this, first, none);
    close(kept[1]);
    report("descriptors", pid);
    char data[100];
    int n = read(kept[0], data, sizeof data);
    printf("parent read %d: %.*s\n", n, n, data);
    close(kept[0]);
    close(private[0]);
    close(private[1]);

    char *second[] = {this, "child", "arguments", "", "two words", "λόγος", "-n", "a=b", NULL};
    report("arguments", child(this, second, none));
    char *third[] = {this, "child", "environment", NULL};
    char *env[] = {"ONE=1", "EMPTY=", "SPACE=a b", "EQUALS=x=y", NULL};
    report("environment", child(this, third, env));

    const char *names[] = {"missing", "not executable"};
    char *paths[] = {"/no/such/program", "/etc/passwd"};
    for (int i = 0; i < 2; i++) {
        pid = start();
        if (pid == 0) {
            char *args[] = {paths[i], NULL};
            execve(paths[i], args, none);
            printf("%s: execve returned, error %d\n", names[i], errno);
            _exit(errno == 2 ? 127 : 126);
        }
        report(names[i], pid);
    }

    const char *labels[] = {"exit 7", "exit 0", "exit 255", "exit 259", "SIGKILL", "SIGTERM"};
    int children[] = {leaving(7), leaving(0), leaving(255), leaving(259), raising(SIGKILL), raising(SIGTERM)};
    for (int i = 5; i >= 0; i--) report(labels[i], children[i]);

    int gate[2];
    pipe_of(gate, O_CLOEXEC);
    pid = start();
    if (pid == 0) {
        char byte;
        close(gate[1]);
        if (read(gate[0], &byte, 1) < 0) _exit(1);
        _exit(5);
    }
    int status = 0;
    printf("running child, not waiting: %d\n", (int)wait4(pid, &status, WNOHANG, NULL));
    close(gate[0]);
    close(gate[1]);
    report("released", pid);

    int pids[] = {leaving(1), leaving(2), leaving(3), raising(SIGTERM)};
    int seen[4] = {-1, -1, -1, -1};
    for (int i = 0; i < 4; i++) {
        int got = wait4(-1, &status, 0, NULL);
        for (int at = 0; at < 4; at++)
            if (pids[at] == got) seen[at] = status;
    }
    for (int i = 0; i < 4; i++) printf("any child %d: status 0x%04x\n", i, seen[i]);
    int got = wait4(-1, &status, 0, NULL);
    printf("no child left: %d, error %d\n", got, errno);
    got = wait4(getppid(), &status, 0, NULL);
    printf("not our child: %d, error %d\n", got, errno);
    return 0;
}
