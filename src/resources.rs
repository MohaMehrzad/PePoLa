//! Bounded allocation, owned byte buffers, scoped file handles, deterministic
//! fault injection, and per-identity resource conservation accounting.
use crate::data::{DEFAULT_MAX_BYTES, IO_ERRORS, MAX_BUF_BYTES};
use crate::report::{Outcome, issue, json};
use crate::value::Value;
use std::fs::File;
use std::io::Read;
use std::path::Path;

pub const MAX_BUFS: usize = 64;
pub const MAX_FILES: usize = 8;
pub const MAX_RECOVERY: usize = 8;
pub const MAX_FIXTURE_BYTES: usize = 65_535;

pub const ERR_OPEN_DENIED: usize = 0;
pub const ERR_OPEN_FAILED: usize = 1;
pub const ERR_READ_FAILED: usize = 2;
pub const ERR_CLOSE_UNCERTAIN: usize = 4;
pub const ERR_CANCELLED: usize = 5;
pub const ERR_ALLOC_FAILED: usize = 6;
pub const ERR_QUOTA_EXCEEDED: usize = 7;

#[derive(Clone, Debug)]
pub struct HostConfig {
    pub max_bytes: u32,
    pub read_files: Vec<(u32, String)>,
    pub io_fixture: Option<String>,
    pub resource_trace: bool,
}

impl Default for HostConfig {
    fn default() -> Self {
        Self {
            max_bytes: DEFAULT_MAX_BYTES as u32,
            read_files: Vec::new(),
            io_fixture: None,
            resource_trace: false,
        }
    }
}

#[derive(Clone, Debug, Default)]
struct SlotFixture {
    present: bool,
    bytes: Vec<u8>,
    open_error: Option<usize>,
    read_error: Option<usize>,
    read_error_after: Option<usize>,
    close_error: Option<usize>,
    close_uncertain: bool,
    cancel_on_read: bool,
}

#[derive(Clone, Debug, Default)]
struct Fixture {
    fail_alloc_at: Option<u32>,
    cancelled: bool,
    slots: [SlotFixture; MAX_FILES],
}

fn parse_io_error_name(name: &str) -> Option<usize> {
    IO_ERRORS.iter().position(|&v| v == name)
}

fn parse_hex(s: &str) -> Option<Vec<u8>> {
    if !s.len().is_multiple_of(2) {
        return None;
    }
    let mut out = Vec::with_capacity(s.len() / 2);
    let bytes = s.as_bytes();
    for pair in bytes.chunks_exact(2) {
        let hi = (pair[0] as char).to_digit(16)?;
        let lo = (pair[1] as char).to_digit(16)?;
        out.push(((hi << 4) | lo) as u8);
    }
    Some(out)
}

fn load_fixture(path: &str) -> Outcome<Fixture> {
    let mut file = crate::package::open_regular(Path::new(path), true)
        .map_err(|e| issue("H001", "io", format!("cannot open fixture {path:?}: {e}")))?;
    let mut raw = Vec::new();
    file.by_ref()
        .take((MAX_FIXTURE_BYTES + 1) as u64)
        .read_to_end(&mut raw)
        .map_err(|e| issue("H001", "io", e.to_string()))?;
    if raw.len() > MAX_FIXTURE_BYTES {
        return Err(issue("L001", "io", "io fixture exceeds 65535 bytes"));
    }
    if raw.contains(&0) {
        return Err(issue("input", "io", "io fixture cannot contain NUL bytes"));
    }
    let text = std::str::from_utf8(&raw)
        .map_err(|_| issue("input", "io", "io fixture must be valid UTF-8"))?;
    let mut fixture = Fixture::default();
    let mut active_slot: Option<usize> = None;
    for (lineno, raw_line) in text.lines().enumerate() {
        let line = raw_line.trim();
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        let Some((key, val)) = line.split_once('=') else {
            return Err(issue(
                "input",
                "io",
                format!("invalid fixture line {}", lineno + 1),
            ));
        };
        let (key, val) = (key.trim(), val.trim());
        match key {
            "fail_alloc_at" => {
                let n = crate::value::decimal(val)
                    .ok_or_else(|| issue("input", "io", "fail_alloc_at expects a decimal u32"))?;
                if n == 0 {
                    return Err(issue("input", "io", "fail_alloc_at must be >= 1"));
                }
                fixture.fail_alloc_at = Some(n);
            }
            "cancel" => {
                fixture.cancelled = match val {
                    "0" | "false" => false,
                    "1" | "true" => true,
                    _ => return Err(issue("input", "io", "cancel expects 0 or 1")),
                };
            }
            "slot" => {
                let s = crate::value::decimal(val)
                    .filter(|&n| (n as usize) < MAX_FILES)
                    .ok_or_else(|| issue("input", "io", "slot expects 0..7"))?
                    as usize;
                active_slot = Some(s);
                fixture.slots[s].present = true;
            }
            _ => {
                let slot = active_slot.ok_or_else(|| {
                    issue(
                        "input",
                        "io",
                        format!("fixture key '{key}' requires a preceding slot=N"),
                    )
                })?;
                let target = &mut fixture.slots[slot];
                match key {
                    "bytes_hex" => {
                        target.bytes = parse_hex(val).ok_or_else(|| {
                            issue("input", "io", "bytes_hex expects even hexadecimal digits")
                        })?;
                    }
                    "open_error" => {
                        target.open_error = Some(parse_io_error_name(val).ok_or_else(|| {
                            issue("input", "io", format!("unknown io_error '{val}'"))
                        })?);
                    }
                    "read_error" => {
                        target.read_error = Some(parse_io_error_name(val).ok_or_else(|| {
                            issue("input", "io", format!("unknown io_error '{val}'"))
                        })?);
                    }
                    "read_error_after" => {
                        let n = crate::value::decimal(val).ok_or_else(|| {
                            issue("input", "io", "read_error_after expects decimal u32")
                        })? as usize;
                        target.read_error_after = Some(n);
                    }
                    "close_error" => {
                        target.close_error = Some(parse_io_error_name(val).ok_or_else(|| {
                            issue("input", "io", format!("unknown io_error '{val}'"))
                        })?);
                    }
                    "close_uncertain" => {
                        target.close_uncertain = match val {
                            "0" | "false" => false,
                            "1" | "true" => true,
                            _ => {
                                return Err(issue("input", "io", "close_uncertain expects 0 or 1"));
                            }
                        };
                    }
                    "cancel_on_read" => {
                        target.cancel_on_read = match val {
                            "0" | "false" => false,
                            "1" | "true" => true,
                            _ => {
                                return Err(issue("input", "io", "cancel_on_read expects 0 or 1"));
                            }
                        };
                    }
                    _ => {
                        return Err(issue("input", "io", format!("unknown fixture key '{key}'")));
                    }
                }
            }
        }
    }
    Ok(fixture)
}

struct BufEntry {
    id: u64,
    data: Vec<u8>,
    len: u32,
    cap: u32,
}

enum FileBackend {
    Os(Option<File>),
    Fixture {
        bytes: Vec<u8>,
        read_error: Option<usize>,
        read_error_after: usize,
        close_error: Option<usize>,
        close_uncertain: bool,
        cancel_on_read: bool,
    },
}

struct FileEntry {
    id: u64,
    backend: FileBackend,
    pos: usize,
}

pub struct ResourceRuntime {
    next_id: u64,
    max_bytes: u32,
    live_bytes: u32,
    peak_bytes: u32,
    alloc_attempts: u32,
    cancelled: bool,
    fail_alloc_at: Option<u32>,
    read_files: [Option<String>; MAX_FILES],
    fixture_slots: [SlotFixture; MAX_FILES],
    bufs: [Option<BufEntry>; MAX_BUFS],
    files: [Option<FileEntry>; MAX_FILES],
    recovery: Vec<u64>,
    trace_enabled: bool,
    pub events: Vec<String>,
}

#[derive(Clone, Debug)]
pub struct PreparedHost {
    max_bytes: u32,
    read_files: [Option<String>; MAX_FILES],
    fixture: Fixture,
    trace_enabled: bool,
}

impl PreparedHost {
    pub fn from_config(config: &HostConfig) -> Outcome<Self> {
        let fixture = match &config.io_fixture {
            Some(path) => load_fixture(path)?,
            None => Fixture::default(),
        };
        let mut read_files: [Option<String>; MAX_FILES] = std::array::from_fn(|_| None);
        for (slot, path) in &config.read_files {
            if (*slot as usize) >= MAX_FILES {
                return Err(issue("usage", "cli", "--read-file slot must be in 0..7"));
            }
            if read_files[*slot as usize].is_some() {
                return Err(issue(
                    "usage",
                    "cli",
                    format!("duplicate --read-file binding for slot {slot}"),
                ));
            }
            read_files[*slot as usize] = Some(path.clone());
        }
        Ok(Self {
            max_bytes: config.max_bytes.min(MAX_BUF_BYTES as u32),
            read_files,
            fixture,
            trace_enabled: config.resource_trace,
        })
    }
}

impl ResourceRuntime {
    pub fn from_prepared(prepared: &PreparedHost) -> Self {
        Self {
            next_id: 1,
            max_bytes: prepared.max_bytes,
            live_bytes: 0,
            peak_bytes: 0,
            alloc_attempts: 0,
            cancelled: prepared.fixture.cancelled,
            fail_alloc_at: prepared.fixture.fail_alloc_at,
            read_files: prepared.read_files.clone(),
            fixture_slots: prepared.fixture.slots.clone(),
            bufs: std::array::from_fn(|_| None),
            files: std::array::from_fn(|_| None),
            recovery: Vec::new(),
            trace_enabled: prepared.trace_enabled,
            events: Vec::new(),
        }
    }

    fn emit(&mut self, event: String) {
        if self.trace_enabled {
            self.events.push(event);
        }
    }

    pub fn is_cancelled(&self) -> bool {
        self.cancelled
    }

    pub fn buf_new(&mut self, cap: u32) -> Result<u32, usize> {
        if (cap as usize) > MAX_BUF_BYTES || self.live_bytes.saturating_add(cap) > self.max_bytes {
            self.emit(format!(
                r#"{{"event":"buf_alloc_fail","bytes":{cap},"error":{}}}"#,
                json(IO_ERRORS[ERR_QUOTA_EXCEEDED])
            ));
            return Err(ERR_QUOTA_EXCEEDED);
        }
        let Some(slot) = self.bufs.iter().position(Option::is_none) else {
            self.emit(format!(
                r#"{{"event":"buf_alloc_fail","bytes":{cap},"error":{}}}"#,
                json(IO_ERRORS[ERR_QUOTA_EXCEEDED])
            ));
            return Err(ERR_QUOTA_EXCEEDED);
        };
        self.alloc_attempts = self.alloc_attempts.saturating_add(1);
        if self.fail_alloc_at == Some(self.alloc_attempts) {
            self.emit(format!(
                r#"{{"event":"buf_alloc_fail","bytes":{cap},"error":{}}}"#,
                json(IO_ERRORS[ERR_ALLOC_FAILED])
            ));
            return Err(ERR_ALLOC_FAILED);
        }
        let id = self.next_id;
        self.next_id += 1;
        let data = vec![0u8; cap as usize];
        self.live_bytes += cap;
        self.peak_bytes = self.peak_bytes.max(self.live_bytes);
        self.bufs[slot] = Some(BufEntry {
            id,
            data,
            len: 0,
            cap,
        });
        self.emit(format!(
            r#"{{"event":"buf_alloc","id":{id},"bytes":{cap},"live_bytes":{},"peak_bytes":{}}}"#,
            self.live_bytes, self.peak_bytes
        ));
        Ok(slot as u32)
    }

    pub fn buf_len(&self, slot: u32) -> u32 {
        self.bufs[slot as usize].as_ref().expect("live buf").len
    }

    pub fn buf_cap(&self, slot: u32) -> u32 {
        self.bufs[slot as usize].as_ref().expect("live buf").cap
    }

    pub fn buf_at(&self, slot: u32, index: u32) -> Option<u8> {
        let b = self.bufs[slot as usize].as_ref().expect("live buf");
        (index < b.len).then(|| b.data[index as usize])
    }

    pub fn buf_push(&mut self, slot: u32, byte: u8) -> bool {
        let b = self.bufs[slot as usize].as_mut().expect("live buf");
        if b.len >= b.cap {
            return false;
        }
        b.data[b.len as usize] = byte;
        b.len += 1;
        true
    }

    pub fn buf_set(&mut self, slot: u32, index: u32, byte: u8) -> bool {
        let b = self.bufs[slot as usize].as_mut().expect("live buf");
        if index >= b.len {
            return false;
        }
        b.data[index as usize] = byte;
        true
    }

    pub fn buf_free(&mut self, slot: u32) {
        let entry = self.bufs[slot as usize]
            .take()
            .expect("owned buffer released exactly once");
        self.live_bytes -= entry.cap;
        self.emit(format!(
            r#"{{"event":"buf_free","id":{},"bytes":{},"live_bytes":{},"peak_bytes":{}}}"#,
            entry.id, entry.cap, self.live_bytes, self.peak_bytes
        ));
    }

    pub fn release_value(&mut self, val: &Value) {
        match val {
            Value::ByteBuf(slot) => self.buf_free(*slot as u32),
            Value::Some(v) | Value::Ok(v) | Value::Err(v) => self.release_value(v),
            Value::Group(_, items) => {
                for item in items.iter().rev() {
                    self.release_value(item);
                }
            }
            _ => (),
        }
    }

    pub fn file_open(&mut self, cap_slot: u32) -> Result<u32, usize> {
        let live_files = self.files.iter().filter(|f| f.is_some()).count();
        if live_files + self.recovery.len() >= MAX_RECOVERY {
            self.emit(format!(
                r#"{{"event":"file_open_fail","slot":{cap_slot},"error":{}}}"#,
                json(IO_ERRORS[ERR_QUOTA_EXCEEDED])
            ));
            return Err(ERR_QUOTA_EXCEEDED);
        }
        let Some(fslot) = self.files.iter().position(Option::is_none) else {
            self.emit(format!(
                r#"{{"event":"file_open_fail","slot":{cap_slot},"error":{}}}"#,
                json(IO_ERRORS[ERR_QUOTA_EXCEEDED])
            ));
            return Err(ERR_QUOTA_EXCEEDED);
        };
        if (cap_slot as usize) >= MAX_FILES {
            self.emit(format!(
                r#"{{"event":"file_open_fail","slot":{cap_slot},"error":{}}}"#,
                json(IO_ERRORS[ERR_OPEN_DENIED])
            ));
            return Err(ERR_OPEN_DENIED);
        }
        let idx = cap_slot as usize;
        let backend = if self.fixture_slots[idx].present {
            let sf = &self.fixture_slots[idx];
            if let Some(err) = sf.open_error {
                self.emit(format!(
                    r#"{{"event":"file_open_fail","slot":{cap_slot},"error":{}}}"#,
                    json(IO_ERRORS[err])
                ));
                return Err(err);
            }
            FileBackend::Fixture {
                bytes: sf.bytes.clone(),
                read_error: sf.read_error,
                read_error_after: sf.read_error_after.unwrap_or(0),
                close_error: sf.close_error,
                close_uncertain: sf.close_uncertain,
                cancel_on_read: sf.cancel_on_read,
            }
        } else if let Some(path) = &self.read_files[idx] {
            match crate::package::open_regular(Path::new(path), false) {
                Ok(file) => FileBackend::Os(Some(file)),
                Err(_) => {
                    self.emit(format!(
                        r#"{{"event":"file_open_fail","slot":{cap_slot},"error":{}}}"#,
                        json(IO_ERRORS[ERR_OPEN_FAILED])
                    ));
                    return Err(ERR_OPEN_FAILED);
                }
            }
        } else {
            self.emit(format!(
                r#"{{"event":"file_open_fail","slot":{cap_slot},"error":{}}}"#,
                json(IO_ERRORS[ERR_OPEN_DENIED])
            ));
            return Err(ERR_OPEN_DENIED);
        };
        let id = self.next_id;
        self.next_id += 1;
        self.files[fslot] = Some(FileEntry {
            id,
            backend,
            pos: 0,
        });
        self.emit(format!(
            r#"{{"event":"file_open","id":{id},"slot":{cap_slot}}}"#
        ));
        Ok(fslot as u32)
    }

    pub fn file_read(&mut self, fslot: u32, buf_slot: u32, max_bytes: u32) -> Result<u32, usize> {
        let file_id = self.files[fslot as usize].as_ref().expect("live file").id;
        let buf_id = self.bufs[buf_slot as usize].as_ref().expect("live buf").id;
        let cancelled = self.cancelled
            || matches!(
                &self.files[fslot as usize].as_ref().unwrap().backend,
                FileBackend::Fixture {
                    cancel_on_read: true,
                    ..
                }
            );
        if cancelled {
            self.emit(format!(r#"{{"event":"file_cancel","id":{file_id}}}"#));
            return Err(ERR_CANCELLED);
        }
        let b = self.bufs[buf_slot as usize].as_mut().expect("live buf");
        let avail = (b.cap - b.len) as usize;
        let mut want = (max_bytes as usize).min(avail);
        let f = self.files[fslot as usize].as_mut().expect("live file");
        let got = match &mut f.backend {
            FileBackend::Fixture {
                bytes,
                read_error,
                read_error_after,
                ..
            } => {
                if let Some(err) = *read_error {
                    if f.pos >= *read_error_after {
                        self.emit(format!(
                            r#"{{"event":"file_read_fail","id":{file_id},"error":{}}}"#,
                            json(IO_ERRORS[err])
                        ));
                        return Err(err);
                    }
                    want = want.min(*read_error_after - f.pos);
                }
                let rem = bytes.len().saturating_sub(f.pos);
                let n = want.min(rem);
                b.data[b.len as usize..b.len as usize + n]
                    .copy_from_slice(&bytes[f.pos..f.pos + n]);
                f.pos += n;
                b.len += n as u32;
                n
            }
            FileBackend::Os(handle) => {
                let file = handle.as_mut().expect("open os handle");
                let mut total = 0;
                while total < want {
                    match file.read(&mut b.data[b.len as usize + total..b.len as usize + want]) {
                        Ok(0) => break,
                        Ok(n) => total += n,
                        Err(e) if e.kind() == std::io::ErrorKind::Interrupted => continue,
                        Err(_) => {
                            b.len += total as u32;
                            f.pos += total;
                            self.emit(format!(
                                r#"{{"event":"file_read_fail","id":{file_id},"error":{}}}"#,
                                json(IO_ERRORS[ERR_READ_FAILED])
                            ));
                            return Err(ERR_READ_FAILED);
                        }
                    }
                }
                b.len += total as u32;
                f.pos += total;
                total
            }
        };
        self.emit(format!(
            r#"{{"event":"file_read","id":{file_id},"buf_id":{buf_id},"bytes":{got}}}"#
        ));
        Ok(got as u32)
    }

    pub fn file_close(&mut self, fslot: u32) -> Result<(), usize> {
        // Consume the file slot immediately so no second close can ever occur.
        let mut entry = self.files[fslot as usize]
            .take()
            .expect("scoped file closed exactly once");
        let id = entry.id;
        match &mut entry.backend {
            FileBackend::Fixture {
                close_error,
                close_uncertain,
                ..
            } => {
                if *close_uncertain {
                    self.recovery.push(id);
                    let rec = self.recovery.len();
                    self.emit(format!(r#"{{"event":"file_close_uncertain","id":{id}}}"#));
                    self.emit(format!(
                        r#"{{"event":"recovery_transfer","id":{id},"recovery_live":{rec}}}"#
                    ));
                    return Err(ERR_CLOSE_UNCERTAIN);
                }
                if let Some(err) = *close_error {
                    self.emit(format!(
                        r#"{{"event":"file_close_fail","id":{id},"error":{}}}"#,
                        json(IO_ERRORS[err])
                    ));
                    return Err(err);
                }
                self.emit(format!(r#"{{"event":"file_close","id":{id}}}"#));
                Ok(())
            }
            FileBackend::Os(handle) => {
                let file = handle.take();
                drop(file);
                self.emit(format!(r#"{{"event":"file_close","id":{id}}}"#));
                Ok(())
            }
        }
    }

    pub fn aborted_identities(&self) -> Vec<u64> {
        let mut ids = Vec::new();
        for f in self.files.iter().flatten() {
            ids.push(f.id);
        }
        for b in self.bufs.iter().flatten() {
            ids.push(b.id);
        }
        ids.sort_unstable();
        ids
    }

    pub fn supervisor_reclaim_after_abort(&mut self) {
        let ids = self.aborted_identities();
        if ids.is_empty() {
            return;
        }
        let list = ids.iter().map(u64::to_string).collect::<Vec<_>>().join(",");
        self.emit(format!(r#"{{"event":"abort_halt","identities":[{list}]}}"#));
        let mut items: Vec<(u64, bool, usize)> = Vec::new();
        for (i, f) in self.files.iter().enumerate() {
            if let Some(entry) = f {
                items.push((entry.id, true, i));
            }
        }
        for (i, b) in self.bufs.iter().enumerate() {
            if let Some(entry) = b {
                items.push((entry.id, false, i));
            }
        }
        items.sort_unstable_by_key(|&(id, _, _)| id);
        for (id, is_file, slot) in items {
            if is_file {
                let _ = self.files[slot].take();
                self.emit(format!(
                    r#"{{"event":"supervisor_reclaim","kind":"file","id":{id}}}"#
                ));
            } else if let Some(entry) = self.bufs[slot].take() {
                self.live_bytes -= entry.cap;
                self.emit(format!(
                    r#"{{"event":"supervisor_reclaim","kind":"buf","id":{id},"bytes":{}}}"#,
                    entry.cap
                ));
            }
        }
    }
}

pub fn io_error_value(idx: usize) -> Value {
    Value::Variant("io_error".into(), IO_ERRORS[idx].into(), idx)
}

pub fn io_failure_value(primary: usize, secondary: Option<usize>, omitted: u32) -> Value {
    Value::Group(
        "io_failure".into(),
        vec![
            io_error_value(primary),
            secondary.map_or(Value::None, |s| Value::Some(io_error_value(s).into())),
            Value::Word(omitted),
        ]
        .into(),
    )
}
