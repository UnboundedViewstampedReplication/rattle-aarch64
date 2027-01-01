// SPDX-License-Identifier: Apache-2.0
#include <mach/mach.h>
#include <mach/mach_vm.h>
#include <stdint.h>

// Query this process's map. No data at the address is read.
int mapped(uintptr_t address) {
    mach_vm_address_t start = address;
    mach_vm_size_t size;
    vm_region_basic_info_data_64_t info;
    mach_msg_type_number_t count = VM_REGION_BASIC_INFO_COUNT_64;
    mach_port_t object = MACH_PORT_NULL;
    kern_return_t rc = mach_vm_region(mach_task_self(), &start, &size,
        VM_REGION_BASIC_INFO_64, (vm_region_info_t)&info, &count, &object);
    if (rc == KERN_INVALID_ADDRESS) return 0;
    if (rc != KERN_SUCCESS) return -1;
    if (object != MACH_PORT_NULL) mach_port_deallocate(mach_task_self(), object);
    // A query in a gap returns the next region.
    return start <= address && address - start < size;
}
