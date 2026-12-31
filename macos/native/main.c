// SPDX-License-Identifier: Apache-2.0
// Standalone .rt build driver, and the linker for a trusted compiler image. Its only child before --run is the kit's own
// native Rattle compiler. Keep stdin untouched for the resulting program.
#include "link.h"
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#define LIBS "core,os,access,heap,global,alloc,std"
#define COMMON "--library-crates", LIBS, "--crate-name", "app"
static char work[PATH_MAX];
static const char *names[] = {"app.object", "app.elf", "program"};

static void cleanup(void) {
    if (!work[0]) return;
    int dir = open(work, O_RDONLY | O_DIRECTORY | O_NOFOLLOW);
    if (dir >= 0) {
        for (size_t i = 0; i < sizeof(names)/sizeof(*names); i++)
            unlinkat(dir, names[i], 0);
        close(dir);
    }
    rmdir(work);
    work[0] = 0;
}

static char *join(const char *dir, const char *name) {
    char *result;
    if (asprintf(&result, "%s/%s", dir, name) < 0) err(1, "path");
    return result;
}

static byte *read_file(const char *path, size_t *len) {
    int fd = open(path, O_RDONLY | O_NONBLOCK);
    if (fd < 0) err(1, "%s", path);
    struct stat s;
    if (fstat(fd, &s)) err(1, "%s", path);
    if (!S_ISREG(s.st_mode) || s.st_size <= 0 || (size_t)s.st_size > max_file)
        errx(1, "expected a nonempty regular file of at most %zu MiB at %s", max_file >> 20, path);
    *len = (size_t)s.st_size;
    byte *data = malloc(*len);
    if (!data) err(1, "allocate file");
    for (size_t pos = 0; pos < *len;) {
        ssize_t n = read(fd, data + pos, *len - pos);
        if (n < 0 && errno == EINTR) continue;
        if (n < 0) err(1, "%s", path);
        if (!n) errx(1, "short input at %s", path);
        pos += n;
    }
    close(fd);
    return data;
}

static void write_file(const char *path, const byte *data, size_t len, mode_t mode) {
    int fd = open(path, O_WRONLY | O_CREAT | O_EXCL, mode);
    if (fd < 0) err(1, "%s", path);
    while (len) {
        ssize_t n = write(fd, data, len);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) err(1, "write %s", path);
        data += n;
        len -= n;
    }
    if (close(fd)) err(1, "close %s", path);
}

static void compile(const char *dir, char **args) {
    pid_t pid = fork();
    if (pid < 0) err(1, "fork");
    if (pid == 0) {
        int fd = open("/dev/null", O_RDONLY);
        if (fd < 0 || dup2(fd, STDIN_FILENO) < 0 || chdir(dir)) _exit(126);
        if (fd != STDIN_FILENO) close(fd);
        execv(args[0], args);
        _exit(127);
    }
    int status;
    while (waitpid(pid, &status, 0) < 0)
        if (errno != EINTR) err(1, "waitpid");
    if (WIFSIGNALED(status))
        errx(1, "bootstrap %s terminated by signal %d", args[1], WTERMSIG(status));
    if (!WIFEXITED(status) || WEXITSTATUS(status))
        errx(1, "bootstrap %s failed (status %d)", args[1], WEXITSTATUS(status));
}

static void fresh(const char *out) {
    struct stat s;
    if (!*out || !lstat(out, &s) || errno != ENOENT) errx(1, "choose a new output file");
}

// A private directory next to the output, so that publishing is one hard link.
static void begin(const char *out) {
    char *dir = strdup(out);
    if (!dir) err(1, "path");
    char *slash = strrchr(dir, '/');
    if (slash) slash[1] = 0;
    int count = snprintf(work, sizeof(work), "%s.rattle.XXXXXX", slash ? dir : "");
    if (count < 0 || (size_t)count >= sizeof(work)) errx(1, "output path too long");
    if (!mkdtemp(work)) err(1, "create build directory");
    // The compiler runs elsewhere, so it needs the whole path.
    char whole[PATH_MAX];
    if (!realpath(work, whole)) err(1, "%s", work);
    strcpy(work, whole);
    if (atexit(cleanup)) {
        cleanup();
        errx(1, "cannot register cleanup");
    }
}

// The folder of this driver.
static const char *home(void) {
    static char bin[PATH_MAX];
    char path[PATH_MAX];
    uint32_t n = sizeof(path);
    if (_NSGetExecutablePath(path, &n) || !realpath(path, bin))
        errx(1, "cannot locate installed driver");
    *strrchr(bin, '/') = 0;
    return bin;
}

// Set by --checked: the caller records that the file was checked, so a missing checker refuses.
static bool must_check;

// Run the reader of the Mac file theorem on the file that this writer made. It refuses: nothing
// is published.
static void check(const char *image_path, const char *program) {
    char *checker = join(home(), "../share/rattle/host/rattle-mac-check");
    if (access(checker, F_OK)) {
        if (errno != ENOENT || must_check) err(1, "%s", checker);
        warnx("not checked: there is no %s", checker);
        free(checker);
        return;
    }
    char word[4][24];
    for (int i = 0; i < 4; i++) snprintf(word[i], sizeof(word[i]), "%llu", (unsigned long long)hint[i]);
    pid_t pid = fork();
    if (pid < 0) err(1, "fork");
    if (pid == 0) {
        execv(checker, (char *[]){checker, (char *)image_path, (char *)program,
                                  word[0], word[1], word[2], word[3], NULL});
        _exit(127);
    }
    int status;
    while (waitpid(pid, &status, 0) < 0)
        if (errno != EINTR) err(1, "waitpid");
    if (!WIFEXITED(status) || WEXITSTATUS(status))
        errx(1, "the checker did not accept the file, so nothing is published");
    free(checker);
}

static void finish(const char *image_path, const char *out, bool hosted, bool compiler) {
    size_t size;
    byte *elf = read_file(image_path, &size);
    const byte *fixed = NULL, *guest_elf = elf;
    size_t fixed_size = 0;
    if (hosted) {
        if (size <= HOSTED) errx(1, "expected a hosted compiler's image");
        fixed = elf + TABLE_AT;
        fixed_size = HOSTED / 2 - TABLE_AT; // the table is within the first page
        guest_elf = elf + HOSTED;
        size -= HOSTED;
    }
    Guest guest = parse(guest_elf, size);
    byte *image = link_image(guest, &size, fixed, fixed_size);
    free(elf);
    char *program = join(work, names[2]);
    write_file(program, image, size, 0755);
    free(image);
    if (hosted || compiler) warnx("not checked: the checker takes a user's program, not a compiler");
    else check(image_path, program);
    // Publish a finished executable on the same filesystem without overwriting.
    if (link(program, out)) err(1, "publish %s", out);
    cleanup();
}

static void build(const char *src, const char *out) {
    const char *ext = strrchr(src, '.');
    if (!ext || strcmp(ext, ".rt")) errx(1, "expected one standalone .rt input");
    fresh(out);
    const char *bin = home();
    char *compiler = join(bin, "rattle-bootstrap");
    char *lib = join(bin, "../lib");
    if (access(compiler, X_OK)) err(1, "%s", compiler);
    // The source is compiled where it is, as the Linux command does, so that `mod` finds
    // the files beside it and messages name the file that was given.
    size_t size;
    free(read_file(src, &size));
    char *folder = strdup(src);
    if (!folder) err(1, "path");
    char *slash = strrchr(folder, '/');
    const char *base = slash ? src + (slash - folder) + 1 : src;
    if (slash) slash[1] = 0;
    // "./" keeps a name that begins with a dash from being read as an option.
    char *input = *base == '-' ? join(".", base) : strdup(base);
    if (!input) err(1, "path");
    begin(out);
    char *object = join(work, names[0]);

    compile(slash ? folder : ".", (char *[]){
        compiler, "object", COMMON, "--output", object, "--baseline",
        "--interface", join(lib, "core.interface"),
        "--codegen-interface", join(lib, "core.codegen-interface"),
        "--interface", join(lib, "std.interface"),
        "--codegen-interface", join(lib, "std.codegen-interface"), input, NULL
    });
    compile(work, (char *[]){
        compiler, "link", COMMON, "--output", "app.elf", "--unproved",
        join(lib, "core.object"), join(lib, "os.object"), join(lib, "access.object"),
        join(lib, "heap.object"), join(lib, "global.object"), join(lib, "alloc.object"),
        join(lib, "std.object"), "app.object", NULL
    });

    finish(join(work, names[1]), out, false, false);
}

int main(int argc, char **argv) {
    const char *usage = "usage: rattle-native INPUT.rt -o OUTPUT [--run [-- ARG...]]\n"
        "       rattle-native --image IMAGE.elf -o OUTPUT [--checked]\n"
        "       rattle-native --compiler-image IMAGE.elf -o OUTPUT\n"
        "       rattle-native --hosted IMAGE.elf --runtime RUNTIME -o OUTPUT";
    template_at = runtime_start;
    template_size = (uintptr_t)runtime_end - (uintptr_t)runtime_start;
    if (argc == 2 && !strcmp(argv[1], "--help")) {
        puts(usage);
        return 0;
    }
    // Link an image that a compiler's `link --unproved` or `build --unproved` wrote.
    must_check = argc == 6 && !strcmp(argv[5], "--checked");
    if ((argc == 5 || must_check) && !strcmp(argv[1], "--image") && !strcmp(argv[3], "-o")) {
        fresh(argv[4]);
        begin(argv[4]);
        finish(argv[2], argv[4], false, false);
        return 0;
    }
    // The same for a compiler's image, which may be larger than a user's program.
    if (argc == 5 && !strcmp(argv[1], "--compiler-image") && !strcmp(argv[3], "-o")) {
        max_file = 4 * (size_t)MAX_FILE;
        fresh(argv[4]);
        begin(argv[4]);
        finish(argv[2], argv[4], false, true);
        return 0;
    }
    // The same for a hosted compiler's image, around its runtime, which binds the bridge.
    if (argc == 7 && !strcmp(argv[1], "--hosted") && !strcmp(argv[3], "--runtime") &&
        !strcmp(argv[5], "-o")) {
        max_file = 4 * (size_t)MAX_FILE;
        template_at = read_file(argv[4], &template_size);
        fresh(argv[6]);
        begin(argv[6]);
        finish(argv[2], argv[6], true, false);
        return 0;
    }
    if (argc < 4 || strcmp(argv[2], "-o") ||
        (argc > 4 && strcmp(argv[4], "--run")) || (argc > 5 && strcmp(argv[5], "--")))
        errx(2, "%s", usage);
    build(argv[1], argv[3]);
    if (argc > 4) {
        char **args = argv + (argc > 5 ? 5 : 4);
        args[0] = argv[3];
        execv(argv[3], args);
        err(1, "%s", argv[3]);
    }
    return 0;
}
