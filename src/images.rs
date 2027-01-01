//! Check the hosted executable formats produced by our toolchains before publication.
//! Check Mach-O, ELF64 (AArch64 / x86-64) and PE32+ extents and entry points.
use super::Target;
use std::io::{self, Read, Seek, SeekFrom};

fn read_at<const N: usize>(file: &mut (impl Read + Seek), pos: u64) -> io::Result<[u8; N]> {
    let mut bytes = [0; N];
    file.seek(SeekFrom::Start(pos))?;
    file.read_exact(&mut bytes)?;
    Ok(bytes)
}

fn word(b: &[u8], i: usize) -> u64 {
    u32::from_le_bytes(b[i..i + 4].try_into().unwrap()).into()
}

fn wide(b: &[u8], i: usize) -> u64 {
    u64::from_le_bytes(b[i..i + 8].try_into().unwrap())
}

fn short(b: &[u8], i: usize) -> u64 {
    u16::from_le_bytes([b[i], b[i + 1]]).into()
}

pub(super) fn matches(file: &mut (impl Read + Seek), target: Target) -> io::Result<bool> {
    let len = file.seek(SeekFrom::End(0))?;
    match target {
        Target::MacArm64 if len >= 32 => mach(file, len),
        Target::LinuxArm64 if len >= 64 => elf64(file, len, 183),
        Target::LinuxX64 if len >= 64 => elf64(file, len, 62),
        Target::WindowsX64 if len >= 64 => pe(file, len),
        _ => Ok(false),
    }
}

fn elf64(file: &mut (impl Read + Seek), len: u64, machine: u64) -> io::Result<bool> {
    const ET_EXEC: u64 = 2;
    const ET_DYN: u64 = 3;
    const PT_LOAD: u64 = 1;
    const PT_DYNAMIC: u64 = 2;
    const PT_INTERP: u64 = 3;
    const PF_X: u64 = 1;
    const DT_NULL: u64 = 0;
    const DT_FLAGS_1: u64 = 0x6fff_fffb;
    const DF_1_PIE: u64 = 0x0800_0000;

    let head = read_at::<64>(file, 0)?;
    if &head[0..4] != b"\x7fELF"
        || head[4] != 2
        || head[5] != 1
        || head[6] != 1
        || !matches!(head[7], 0 | 3)
        || head[8] != 0
        || head[9..16] != [0; 7]
    {
        return Ok(false);
    }
    let kind = short(&head, 16);
    let e_machine = short(&head, 18);
    let version = word(&head, 20);
    let entry = wide(&head, 24);
    let phoff = wide(&head, 32);
    let shoff = wide(&head, 40);
    let ehsize = short(&head, 52);
    let phentsize = short(&head, 54);
    let phnum = short(&head, 56);
    let shentsize = short(&head, 58);
    let shnum = short(&head, 60);
    if !matches!(kind, ET_EXEC | ET_DYN)
        || e_machine != machine
        || version != 1
        || entry == 0
        || ehsize != 64
        || phentsize != 56
        || !(1..=1024).contains(&phnum)
        || phoff < 64
    {
        return Ok(false);
    }
    if shnum != 0 {
        let Some(sh_end) = shoff.checked_add(shnum * 64) else {
            return Ok(false);
        };
        if shentsize != 64 || shoff < 64 || sh_end > len {
            return Ok(false);
        }
    }
    let Some(ph_end) = phoff.checked_add(phnum * 56) else {
        return Ok(false);
    };
    if ph_end > len {
        return Ok(false);
    }
    let mut has_load = false;
    let mut executable_entry = false;
    let mut has_interp = false;
    let mut has_dynamic = false;
    let mut is_pie = false;
    for index in 0..phnum {
        let ph = read_at::<56>(file, phoff + index * 56)?;
        let p_type = word(&ph, 0);
        let p_flags = word(&ph, 4);
        let p_offset = wide(&ph, 8);
        let p_vaddr = wide(&ph, 16);
        let p_filesz = wide(&ph, 32);
        let p_memsz = wide(&ph, 40);
        match p_type {
            PT_LOAD => {
                if p_filesz > p_memsz
                    || p_offset > len
                    || p_filesz > len - p_offset
                    || p_vaddr.checked_add(p_memsz).is_none()
                {
                    return Ok(false);
                }
                has_load = true;
                if p_flags & PF_X != 0
                    && p_filesz > 0
                    && entry >= p_vaddr
                    && entry - p_vaddr < p_filesz
                    && !(p_offset == 0 && p_vaddr == 0 && entry < 64)
                {
                    executable_entry = true;
                }
            }
            PT_INTERP => {
                if has_interp
                    || !(3..=4096).contains(&p_filesz)
                    || p_filesz > p_memsz
                    || p_offset > len
                    || p_filesz > len - p_offset
                {
                    return Ok(false);
                }
                let mut interp = vec![0u8; p_filesz as usize];
                file.seek(SeekFrom::Start(p_offset))?;
                file.read_exact(&mut interp)?;
                if interp[0] != b'/'
                    || *interp.last().unwrap() != 0
                    || interp[..interp.len() - 1].contains(&0)
                {
                    return Ok(false);
                }
                has_interp = true;
            }
            PT_DYNAMIC => {
                if has_dynamic
                    || p_filesz > p_memsz
                    || p_offset > len
                    || p_filesz > len - p_offset
                    || !p_filesz.is_multiple_of(16)
                {
                    return Ok(false);
                }
                has_dynamic = true;
                if kind == ET_DYN {
                    let entries = (p_filesz / 16).min(4096);
                    for i in 0..entries {
                        let dyn_entry = read_at::<16>(file, p_offset + i * 16)?;
                        let tag = wide(&dyn_entry, 0);
                        let val = wide(&dyn_entry, 8);
                        if tag == DT_NULL {
                            break;
                        }
                        if tag == DT_FLAGS_1 && val & DF_1_PIE != 0 {
                            is_pie = true;
                        }
                    }
                }
            }
            _ => (),
        }
    }
    Ok(has_load && executable_entry && (kind == ET_EXEC || has_interp || is_pie))
}

fn mach(file: &mut (impl Read + Seek), len: u64) -> io::Result<bool> {
    const SEGMENT_64: u64 = 0x19;
    const MAIN: u64 = 0x80000028;
    let header = read_at::<32>(file, 0)?;
    let count = word(&header, 16);
    let end = 32 + word(&header, 20);
    if word(&header, 0) != 0xfeedfacf
        || word(&header, 4) != 0x0100000c
        || word(&header, 12) != 2
        || end > len
        || count * 8 > end - 32
    {
        return Ok(false);
    }
    let mut pos = 32;
    let mut entry = None;
    let mut text = None;
    for _ in 0..count {
        if pos + 8 > end {
            return Ok(false);
        }
        let command = read_at::<8>(file, pos)?;
        let size = word(&command, 4);
        if size < 8 || !size.is_multiple_of(8) || pos + size > end {
            return Ok(false);
        }
        match word(&command, 0) {
            SEGMENT_64 => {
                if size < 72 {
                    return Ok(false);
                }
                let segment = read_at::<72>(file, pos)?;
                let offset = wide(&segment, 40);
                let bytes = wide(&segment, 48);
                if offset > len || bytes > len - offset || size != 72 + word(&segment, 64) * 80 {
                    return Ok(false);
                }
                if &segment[8..15] == b"__TEXT\0" && word(&segment, 60) & 4 != 0 {
                    if text.is_some() || offset != 0 {
                        return Ok(false);
                    }
                    text = Some(end..bytes);
                }
            }
            MAIN => {
                if size != 24 || entry.is_some() {
                    return Ok(false);
                }
                entry = Some(wide(&read_at::<24>(file, pos)?, 8));
            }
            _ => (),
        }
        pos += size;
    }
    Ok(pos == end
        && entry
            .zip(text)
            .is_some_and(|(addr, range)| range.contains(&addr)))
}

fn pe(file: &mut (impl Read + Seek), len: u64) -> io::Result<bool> {
    let dos = read_at::<64>(file, 0)?;
    let start = word(&dos, 60);
    // Signature, COFF header and the fixed 112-byte portion of PE32+.
    if &dos[..2] != b"MZ" || start < 64 || start + 136 > len {
        return Ok(false);
    }
    let head = read_at::<136>(file, start)?;
    let count = short(&head, 6);
    let optional = short(&head, 20);
    let entry = word(&head, 40);
    let headers = word(&head, 84);
    let sections = start + 24 + optional;
    if !head.starts_with(b"PE\0\0\x64\x86")
        || !(1..=96).contains(&count)
        || short(&head, 22) & 0x2002 != 2
        || short(&head, 24) != 0x20b
        || optional < 112 + word(&head, 132) * 8
        || sections + count * 40 > headers
        || headers > len
        || entry < headers
        || entry >= word(&head, 80)
    {
        return Ok(false);
    }
    let mut executable_entry = false;
    for index in 0..count {
        let section = read_at::<40>(file, sections + index * 40)?;
        let size = word(&section, 8);
        let address = word(&section, 12);
        let raw_size = word(&section, 16);
        let offset = word(&section, 20);
        if raw_size != 0 && (offset < headers || offset + raw_size > len) {
            return Ok(false);
        }
        if word(&section, 36) & 0x20000000 != 0
            && (address..address + raw_size.min(size)).contains(&entry)
        {
            executable_entry = true;
        }
    }
    Ok(executable_entry)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;

    fn build_elf(
        e_type: u16,
        e_machine: u16,
        entry: u64,
        interp: Option<&[u8]>,
        pie_flag: bool,
    ) -> Vec<u8> {
        let mut phs: Vec<[u8; 56]> = Vec::new();
        let mut extra: Vec<u8> = Vec::new();
        let ph_count = 1 + usize::from(interp.is_some()) + usize::from(pie_flag);
        let code_off = (64 + ph_count * 56) as u64;
        // PT_LOAD covering headers + code + extra data (updated after layout)
        let mut load = [0u8; 56];
        load[0..4].copy_from_slice(&1u32.to_le_bytes()); // PT_LOAD
        load[4..8].copy_from_slice(&5u32.to_le_bytes()); // PF_R | PF_X
        load[8..16].copy_from_slice(&0u64.to_le_bytes());
        load[16..24].copy_from_slice(&0x400000u64.to_le_bytes());
        phs.push(load);

        // 16 bytes of placeholder code
        extra.extend_from_slice(&[0x90; 16]);
        if let Some(bytes) = interp {
            let off = code_off + extra.len() as u64;
            extra.extend_from_slice(bytes);
            let mut ph = [0u8; 56];
            ph[0..4].copy_from_slice(&3u32.to_le_bytes()); // PT_INTERP
            ph[4..8].copy_from_slice(&4u32.to_le_bytes());
            ph[8..16].copy_from_slice(&off.to_le_bytes());
            ph[16..24].copy_from_slice(&(0x400000 + off).to_le_bytes());
            ph[32..40].copy_from_slice(&(bytes.len() as u64).to_le_bytes());
            ph[40..48].copy_from_slice(&(bytes.len() as u64).to_le_bytes());
            phs.push(ph);
        }
        if pie_flag {
            while !(code_off + extra.len() as u64).is_multiple_of(8) {
                extra.push(0);
            }
            let off = code_off + extra.len() as u64;
            extra.extend_from_slice(&0x6fff_fffbu64.to_le_bytes()); // DT_FLAGS_1
            extra.extend_from_slice(&0x0800_0000u64.to_le_bytes()); // DF_1_PIE
            extra.extend_from_slice(&0u64.to_le_bytes()); // DT_NULL
            extra.extend_from_slice(&0u64.to_le_bytes());
            let mut ph = [0u8; 56];
            ph[0..4].copy_from_slice(&2u32.to_le_bytes()); // PT_DYNAMIC
            ph[4..8].copy_from_slice(&6u32.to_le_bytes());
            ph[8..16].copy_from_slice(&off.to_le_bytes());
            ph[16..24].copy_from_slice(&(0x400000 + off).to_le_bytes());
            ph[32..40].copy_from_slice(&32u64.to_le_bytes());
            ph[40..48].copy_from_slice(&32u64.to_le_bytes());
            phs.push(ph);
        }
        let total = code_off + extra.len() as u64;
        phs[0][32..40].copy_from_slice(&total.to_le_bytes());
        phs[0][40..48].copy_from_slice(&total.to_le_bytes());

        let mut out = vec![0u8; 64];
        out[0..4].copy_from_slice(b"\x7fELF");
        out[4] = 2;
        out[5] = 1;
        out[6] = 1;
        out[16..18].copy_from_slice(&e_type.to_le_bytes());
        out[18..20].copy_from_slice(&e_machine.to_le_bytes());
        out[20..24].copy_from_slice(&1u32.to_le_bytes());
        out[24..32].copy_from_slice(&entry.to_le_bytes());
        out[32..40].copy_from_slice(&64u64.to_le_bytes());
        out[52..54].copy_from_slice(&64u16.to_le_bytes());
        out[54..56].copy_from_slice(&56u16.to_le_bytes());
        out[56..58].copy_from_slice(&(phs.len() as u16).to_le_bytes());
        for ph in phs {
            out.extend_from_slice(&ph);
        }
        out.extend_from_slice(&extra);
        out
    }

    #[test]
    fn elf64_validator_accepts_exec_and_pie_and_rejects_malformed_or_shared() {
        let exec_arm = build_elf(2, 183, 0x400000 + 120, None, false);
        assert!(matches(&mut Cursor::new(&exec_arm), Target::LinuxArm64).unwrap());
        assert!(!matches(&mut Cursor::new(&exec_arm), Target::LinuxX64).unwrap());

        let pie_x64 = build_elf(
            3,
            62,
            0x400000 + 176,
            Some(b"/lib64/ld-linux-x86-64.so.2\0"),
            false,
        );
        assert!(matches(&mut Cursor::new(&pie_x64), Target::LinuxX64).unwrap());
        assert!(!matches(&mut Cursor::new(&pie_x64), Target::LinuxArm64).unwrap());

        let static_pie = build_elf(3, 183, 0x400000 + 176, None, true);
        assert!(matches(&mut Cursor::new(&static_pie), Target::LinuxArm64).unwrap());

        // Shared library (ET_DYN without PT_INTERP or DF_1_PIE) must fail
        let shared = build_elf(3, 183, 0x400000 + 120, None, false);
        assert!(!matches(&mut Cursor::new(&shared), Target::LinuxArm64).unwrap());

        // Relocatable object (ET_REL) must fail
        let reloc = build_elf(1, 183, 0x400000 + 120, None, false);
        assert!(!matches(&mut Cursor::new(&reloc), Target::LinuxArm64).unwrap());

        // Relative, bare-slash, or unterminated interpreter must fail
        let rel_interp = build_elf(3, 62, 0x400000 + 176, Some(b"ld.so\0"), true);
        assert!(!matches(&mut Cursor::new(&rel_interp), Target::LinuxX64).unwrap());
        let slash_interp = build_elf(3, 62, 0x400000 + 176, Some(b"/\0"), true);
        assert!(!matches(&mut Cursor::new(&slash_interp), Target::LinuxX64).unwrap());
        let bad_interp = build_elf(3, 62, 0x400000 + 176, Some(b"/lib/ld.so"), true);
        assert!(!matches(&mut Cursor::new(&bad_interp), Target::LinuxX64).unwrap());

        // Entry outside PT_LOAD or truncated file must fail
        let bad_entry = build_elf(2, 183, 0x500000, None, false);
        assert!(!matches(&mut Cursor::new(&bad_entry), Target::LinuxArm64).unwrap());
        let truncated = &pie_x64[..pie_x64.len() - 1];
        assert!(!matches(&mut Cursor::new(truncated), Target::LinuxX64).unwrap());

        // Truncated section header table and bad e_shentsize must fail
        let mut with_sh = exec_arm.clone();
        let shoff = with_sh.len() as u64;
        with_sh[40..48].copy_from_slice(&shoff.to_le_bytes());
        with_sh[58..60].copy_from_slice(&64u16.to_le_bytes());
        with_sh[60..62].copy_from_slice(&1u16.to_le_bytes());
        with_sh.extend_from_slice(&[0u8; 64]);
        assert!(matches(&mut Cursor::new(&with_sh), Target::LinuxArm64).unwrap());
        assert!(
            !matches(
                &mut Cursor::new(&with_sh[..with_sh.len() - 1]),
                Target::LinuxArm64
            )
            .unwrap()
        );
        let mut bad_shent = with_sh.clone();
        bad_shent[58..60].copy_from_slice(&32u16.to_le_bytes());
        assert!(!matches(&mut Cursor::new(&bad_shent), Target::LinuxArm64).unwrap());

        // Entry inside ELF header at vaddr 0 must fail
        let mut hdr_entry = exec_arm.clone();
        hdr_entry[24..32].copy_from_slice(&16u64.to_le_bytes()); // e_entry = 16
        hdr_entry[64 + 16..64 + 24].copy_from_slice(&0u64.to_le_bytes()); // p_vaddr = 0
        assert!(!matches(&mut Cursor::new(&hdr_entry), Target::LinuxArm64).unwrap());

        // Malformed PT_DYNAMIC (filesz > memsz) must fail
        let mut bad_dyn = static_pie.clone();
        let dyn_ph = 64 + 56; // second program header is PT_DYNAMIC
        bad_dyn[dyn_ph + 40..dyn_ph + 48].copy_from_slice(&16u64.to_le_bytes()); // p_memsz < p_filesz (32)
        assert!(!matches(&mut Cursor::new(&bad_dyn), Target::LinuxArm64).unwrap());
    }
}
