// SPDX-License-Identifier: Apache-2.0
// Add a Darwin implementation to the temporary antt-elab build copy.

/// Hash the actual signed bytes, checking that the opened file still has
/// the mapped main image's load commands, including its nonzero LC_UUID.
/// Any error keeps AnTT's original per-process stamp and no cache sharing.
#[cfg(all(target_os = "macos", target_arch = "aarch64"))]
fn linker_build_id() -> Result<String, String> {
    use std::io::Read;
    let header = antt_process_sys::darwin_main_commands().ok_or("missing loaded header")?;
    let count = u32::from_le_bytes(header[16..20].try_into().unwrap());
    let mut commands = &header[32..];
    let mut seen = false;
    for _ in 0..count {
        let prefix = commands.get(..8).ok_or("truncated load command")?;
        let tag = u32::from_le_bytes(prefix[..4].try_into().unwrap());
        let size = u32::from_le_bytes(prefix[4..8].try_into().unwrap()) as usize;
        if size < 8 || size % 8 != 0 || size > commands.len() {
            return Err("invalid load command".into());
        }
        if tag == 0x1b {
            if seen || size != 24 || commands[8..24] == [0; 16] {
                return Err("invalid executable UUID".into());
            }
            seen = true;
        }
        commands = &commands[size..];
    }
    if !commands.is_empty() || !seen {
        return Err("missing executable UUID".into());
    }
    let mut file = std::env::current_exe().and_then(std::fs::File::open)
        .map_err(|e| e.to_string())?;
    let mut disk = vec![0; header.len()];
    file.read_exact(&mut disk).map_err(|e| e.to_string())?;
    if disk != header {
        return Err("executable changed since launch".into());
    }
    let mut hash = antt_bytes::hash::Sha256::new();
    hash.update(&disk);
    let mut block = vec![0; 128 * 1024];
    loop {
        let n = file.read(&mut block).map_err(|e| e.to_string())?;
        if n == 0 {
            return Ok(hash.finish().to_hex());
        }
        hash.update(&block[..n]);
    }
}
