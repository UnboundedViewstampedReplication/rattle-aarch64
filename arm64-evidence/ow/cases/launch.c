// SPDX-License-Identifier: Apache-2.0
// Seeded byte oracle for a Linux execve of a static AArch64 entry probe.
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <sys/utsname.h>
#include <unistd.h>

static unsigned long long seed = 20261227;
static unsigned draw(unsigned n) {
    seed = seed * 6364136223846793005ULL + 1442695040888963407ULL;
    return (seed >> 32) % n;
}

static char expected[2000000], *args[20010], *vars[20010];
static size_t used;

static char *string(size_t n) {
    if (used + n + 1 > sizeof expected) abort();
    char *start = expected + used;
    for (size_t j = 0; j < n; ++j) expected[used++] = (char)(1 + draw(255));
    expected[used++] = 0;
    return start;
}

static int launch(unsigned ac, unsigned ec, size_t alen, size_t elen, int random, int execute) {
    used = 0;
    for (unsigned i = 0; i < ac; ++i)
        args[i] = string(random ? draw(241) : alen);
    args[ac] = NULL;
    if (!ac) string(0); // Linux supplies an empty argv[0].
    for (unsigned i = 0; i < ec; ++i) {
        size_t n = random ? draw(241) : elen;
        char *v = vars[i] = string(n);
        if (n && i % 4) v[n/2] = '=';
    }
    vars[ec] = NULL;
    if (!execute) return 0; // Consume the same random draws in every shard.
    int fd[2];
    if (pipe(fd)) { perror("pipe"); return 1; }
    pid_t pid = fork();
    if (pid < 0) { perror("fork"); return 1; }
    if (!pid) {
        close(fd[0]);
        if (dup2(fd[1], 1) == -1) _exit(125);
        close(fd[1]);
        execve("./inspect", args, vars);
        perror("execve");
        _exit(126);
    }
    close(fd[1]);
    FILE *input = fdopen(fd[0], "rb");
    if (!input) { perror("fdopen"); return 1; }
    unsigned long head[5] = {0};
    int bad = fread(head, sizeof head, 1, input) != 1
        || head[0] != (ac ? ac : 1) || head[1] != ec
        || head[2] != (unsigned long)sysconf(_SC_PAGESIZE)
        || head[3] != used || head[4] != 0;
    for (size_t pos = 0; pos < used;) {
        char part[8192];
        size_t n = used - pos > sizeof part ? sizeof part : used - pos;
        if (fread(part, 1, n, input) != n || memcmp(part, expected + pos, n)) {
            bad = 1;
            break;
        }
        pos += n;
    }
    if (fgetc(input) != EOF || ferror(input)) bad = 1;
    fclose(input);
    int status;
    if (waitpid(pid, &status, 0) != pid || !WIFEXITED(status) || WEXITSTATUS(status)) bad = 1;
    if (bad) fprintf(stderr, "FAIL argc=%u envc=%u input=%zu observed=%lu/%lu/%lu/%lu xmask=0x%lx\n",
                     ac, ec, used, head[0], head[1], head[2], head[3], head[4]);
    return bad;
}

int main(int argc, char **argv) {
    if (argc != 2 && argc != 4) return 2;
    unsigned shard = argc == 4 ? strtoul(argv[2], NULL, 10) : 0;
    unsigned shards = argc == 4 ? strtoul(argv[3], NULL, 10) : 1;
    if (shards > 64 || shard >= shards) return 2;
    if (shards > 1) printf("shard=%u/%u\n", shard, shards);
    unsigned runs = strtoul(argv[1], NULL, 10);
    if (!runs || runs > 100000) return 2;
    struct utsname kernel;
    if (uname(&kernel)) return 1;
    printf("kernel=%s arch=%s pages=%ld seed=%llu\n", kernel.release,
           kernel.machine, sysconf(_SC_PAGESIZE), seed);
    const unsigned fixed[][4] = {
        {0,0,0,0}, {1,0,0,0}, {2,3,0,0}, {4,4,1,1}, {8,5,255,255},
        {1,0,131071,0}, {1,1,4,131071}, {2000,16,50,12},
        {4,2000,3,50}, {16000,16000,0,0}, {9,9,100000,100000}
    };
    for (size_t i = 0; i < sizeof fixed / sizeof fixed[0]; ++i) {
        const unsigned *a = fixed[i];
        if (launch(a[0], a[1], a[2], a[3], 0, shard == 0)) return 1;
        if (shard) continue;
        printf("PASS argv=%u env=%u arg_len=%u env_len=%u bytes=%zu\n", a[0],a[1],a[2],a[3],used);
    }
    unsigned long long bytes = 0;
    unsigned completed = 0;
    for (unsigned i = 0; i < runs; ++i) {
        unsigned ac = draw(64);
        unsigned ec = draw(64);
        int execute = i % shards == shard;
        if (launch(ac, ec, 0, 0, 1, execute)) { fprintf(stderr, "index=%u\n", i); return 1; }
        if (execute) {
            ++completed;
            bytes += used;
        }
    }
    printf("PASS random_starts=%u bytes=%llu registers=x0..x30 zero aligned_sp stack_bounds auxv\n", completed, bytes);
    return 0;
}
