// SPDX-License-Identifier: Apache-2.0
// What the program finds of its own launch: the registers at its entry, the slide, its segments'
// protections and bytes, what each imported pointer points at, and the stack's layout.
#include <dlfcn.h>
#include <mach-o/dyld.h>
#include <mach-o/loader.h>
#include <mach/mach.h>
#include <mach/mach_vm.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

uint64_t entry_registers[8]; // x0 x1 x2 x3 sp x29 x30 pc

static int protection(uint64_t at) {
    mach_vm_address_t address = at;
    mach_vm_size_t size;
    vm_region_basic_info_data_64_t info;
    mach_msg_type_number_t count = VM_REGION_BASIC_INFO_COUNT_64;
    mach_port_t object;
    if (mach_vm_region(mach_task_self(), &address, &size, VM_REGION_BASIC_INFO_64,
                       (vm_region_info_t)&info, &count, &object) || address > at)
        return -1;
    return info.protection;
}

void report(void) {
    int argc = (int)entry_registers[0];
    char **argv = (char **)entry_registers[1], **envp = (char **)entry_registers[2];
    const struct mach_header_64 *header = (const void *)_dyld_get_image_header(0);
    intptr_t slide = _dyld_get_image_vmaddr_slide(0);
    static const char *names[] = {"x0", "x1", "x2", "x3", "sp", "x29", "x30", "pc"};
    for (int i = 0; i < 8; i++) printf("register %s %llu\n", names[i], entry_registers[i]);
    printf("slide %llu\n", (unsigned long long)slide);
    size_t n = 0;
    while (envp[n]) n++;
    printf("stack argc %d argv_end_null %d envp_after_argv %d apple_after_envp %d sp_aligned %d "
           "sp_below_argv %d protection %d\n",
           argc, argv[argc] == NULL, envp == argv + argc + 1,
           (char **)entry_registers[3] == envp + n + 1, entry_registers[4] % 16 == 0,
           entry_registers[4] < entry_registers[1], protection(entry_registers[4]));
    const struct load_command *command = (const void *)(header + 1);
    int segment = 0;
    for (uint32_t i = 0; i < header->ncmds; i++) {
        if (command->cmd == LC_SEGMENT_64) {
            const struct segment_command_64 *s = (const void *)command;
            uint64_t start = s->vmaddr + slide;
            if (s->filesize) {
                printf("segment %d %s protection %d\n", segment, s->segname, protection(start));
                char path[1024];
                snprintf(path, sizeof path, "%s/segment%d", argv[1], segment);
                FILE *out = fopen(path, "wb");
                if (!out || fwrite((const void *)start, 1, s->filesize, out) != s->filesize) exit(3);
                fclose(out);
            }
            const struct section_64 *section = (const void *)(s + 1);
            for (uint32_t j = 0; j < s->nsects; j++, section++) {
                int type = section->flags & SECTION_TYPE;
                if (type != S_NON_LAZY_SYMBOL_POINTERS && type != S_LAZY_SYMBOL_POINTERS) continue;
                for (uint64_t at = 0; at < section->size; at += 8) {
                    void *value = *(void **)(section->addr + slide + at);
                    Dl_info found = {0};
                    dladdr(value, &found);
                    printf("slot %d %llu %s %s\n", segment,
                           (unsigned long long)(section->addr + at - s->vmaddr),
                           found.dli_sname ? found.dli_sname : "?",
                           found.dli_fname ? found.dli_fname : "?");
                }
            }
            segment++;
        }
        command = (const void *)((const char *)command + command->cmdsize);
    }
    exit(0);
}
