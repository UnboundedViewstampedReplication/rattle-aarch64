// SPDX-License-Identifier: Apache-2.0
// Added to the native copy of antt-process-sys, the low level OS boundary.

/// Header and load commands for the main image as mapped at process start.
#[cfg(all(target_os = "macos", target_arch = "aarch64"))]
pub fn darwin_main_commands() -> Option<&'static [u8]> {
    // SAFETY: dyld index zero names the main executable. Its loader-validated
    // Mach-O header and load commands remain read-only for the process lifetime.
    let header = unsafe { libc::_dyld_get_image_header(0).cast::<libc::mach_header_64>().as_ref()? };
    if header.magic != 0xfeedfacf || header.filetype != 2 || header.sizeofcmds > 1_048_576 {
        return None;
    }
    let bytes = size_of::<libc::mach_header_64>() + header.sizeofcmds as usize;
    // SAFETY: the main image cannot be unloaded. sizeofcmds describes the
    // contiguous array immediately following its 64-bit header.
    Some(unsafe { std::slice::from_raw_parts(std::ptr::from_ref(header).cast(), bytes) })
}
