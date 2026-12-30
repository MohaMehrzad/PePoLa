//! Check the two hosted formats produced by our toolchains before publication.
//! Check Mach-O segment and PE section extents and their entry points.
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
        Target::WindowsX64 if len >= 64 => pe(file, len),
        _ => Ok(false),
    }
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
