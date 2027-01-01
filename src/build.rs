//! Compile only a generated translation unit and publish without replacing an
//! existing path. The C toolchain and output directory are host trust boundaries.
use crate::report::{Failure, Outcome, issue};
use std::fs::{self, DirBuilder, File};
use std::io::{self, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{self, Command};

#[path = "images.rs"]
mod images;

fn io_error(e: io::Error) -> Failure {
    issue("H001", "build", e.to_string())
}

struct Stage(PathBuf);

impl Stage {
    fn create(parent: &Path, dest: &Path) -> Outcome<Self> {
        #[cfg(unix)]
        let builder = {
            use std::os::unix::fs::DirBuilderExt;
            let mut builder = DirBuilder::new();
            builder.mode(0o700);
            builder
        };
        #[cfg(not(unix))]
        let builder = DirBuilder::new();
        for attempt in 0..128 {
            let dir = parent.join(format!(".pepola-{}-{attempt}", process::id()));
            if dir == dest {
                continue;
            }
            match builder.create(&dir) {
                Ok(()) => return Ok(Self(dir)),
                Err(e) if e.kind() == io::ErrorKind::AlreadyExists => continue,
                Err(e) => return Err(io_error(e)),
            }
        }
        Err(issue(
            "H001",
            "build",
            "could not reserve a private staging directory",
        ))
    }
}

impl Drop for Stage {
    fn drop(&mut self) {
        for file in ["module.c", "program", "program.exe", "program.pdb"] {
            let _ = fs::remove_file(self.0.join(file));
        }
        let _ = fs::remove_dir(&self.0);
    }
}

#[derive(Clone, Copy, Default, PartialEq, Eq)]
pub enum Target {
    #[default]
    Host,
    MacArm64,
    LinuxArm64,
    LinuxX64,
    WindowsX64,
    CortexM4,
    Rv32imac,
}

impl Target {
    pub fn name(self) -> &'static str {
        match self {
            Self::Host => "host",
            Self::MacArm64 => "mac-arm64",
            Self::LinuxArm64 => "linux-arm64",
            Self::LinuxX64 => "linux-x86_64",
            Self::WindowsX64 => "windows-x86_64",
            Self::CortexM4 => "cortex-m4",
            Self::Rv32imac => "rv32imac",
        }
    }

    pub fn hosted(self) -> bool {
        matches!(
            self,
            Self::Host | Self::MacArm64 | Self::LinuxArm64 | Self::LinuxX64 | Self::WindowsX64
        )
    }

    fn compiler(self) -> Outcome<Command> {
        match self {
            Self::Host => Ok(Command::new("cc")),
            Self::MacArm64 => {
                if !cfg!(target_os = "macos") {
                    return Err(issue(
                        "H001",
                        "build",
                        "target mac-arm64 requires Apple Clang on macOS",
                    ));
                }
                let mut cc = Command::new("clang");
                cc.args(["-arch", "arm64"]);
                Ok(cc)
            }
            Self::LinuxArm64 => {
                if !cfg!(all(target_os = "linux", target_arch = "aarch64")) {
                    return Err(issue(
                        "H001",
                        "build",
                        "target linux-arm64 requires a matching Linux arm64 C toolchain",
                    ));
                }
                Ok(Command::new("cc"))
            }
            Self::LinuxX64 => {
                if !cfg!(all(target_os = "linux", target_arch = "x86_64")) {
                    return Err(issue(
                        "H001",
                        "build",
                        "target linux-x86_64 requires a matching Linux x86_64 C toolchain",
                    ));
                }
                Ok(Command::new("cc"))
            }
            Self::WindowsX64 => {
                let mut cc = Command::new(
                    std::env::var_os("ZIG")
                        .filter(|s| !s.is_empty())
                        .unwrap_or_else(|| "zig".into()),
                );
                // Zig enables checks in debug builds. Keep file names without
                // embedding private build or toolchain directories in the PE.
                cc.args([
                    "cc",
                    "-target",
                    "x86_64-windows-gnu",
                    "-g0",
                    "-s",
                    "-fsanitize-undefined-strip-path-components=-1",
                ]);
                Ok(cc)
            }
            Self::CortexM4 => {
                let mut cc = Command::new("clang");
                cc.args([
                    "-target",
                    "thumbv7em-none-eabi",
                    "-mcpu=cortex-m4",
                    "-mthumb",
                    "-mfloat-abi=soft",
                ]);
                Ok(cc)
            }
            Self::Rv32imac => {
                let mut cc = Command::new(
                    std::env::var_os("ZIG")
                        .filter(|s| !s.is_empty())
                        .unwrap_or_else(|| "zig".into()),
                );
                cc.args([
                    "cc",
                    "-target",
                    "riscv32-freestanding-none",
                    "-mcpu=generic_rv32+m+a+c",
                    "-fno-sanitize=all",
                ]);
                Ok(cc)
            }
        }
    }

    // Only publish nonempty host executables or relocatable objects for the
    // requested architecture. A complete image still needs a target link.
    fn validate(self, binary: &Path) -> Outcome<()> {
        let meta = binary.symlink_metadata().map_err(io_error)?;
        if !meta.is_file() || meta.len() == 0 {
            return Err(issue(
                "H001",
                "build",
                "compiler produced no regular output",
            ));
        }
        if matches!(
            self,
            Self::Host | Self::MacArm64 | Self::LinuxArm64 | Self::LinuxX64
        ) {
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                if meta.permissions().mode() & 0o111 == 0 {
                    return Err(issue("H001", "build", "compiler output is not executable"));
                }
            }
        }
        if self.hosted() {
            let format = match self {
                Self::Host if cfg!(all(target_os = "macos", target_arch = "aarch64")) => {
                    Self::MacArm64
                }
                Self::Host if cfg!(all(target_os = "linux", target_arch = "aarch64")) => {
                    Self::LinuxArm64
                }
                Self::Host if cfg!(all(target_os = "linux", target_arch = "x86_64")) => {
                    Self::LinuxX64
                }
                Self::Host if cfg!(all(windows, target_arch = "x86_64")) => Self::WindowsX64,
                Self::Host => return Ok(()),
                target => target,
            };
            let mut image = File::open(binary).map_err(io_error)?;
            if !images::matches(&mut image, format).map_err(io_error)? {
                return Err(issue(
                    "H001",
                    "build",
                    format!("expected a complete {} executable", format.name()),
                ));
            }
            return Ok(());
        }
        let mut header = [0u8; 52];
        if meta.len() >= header.len() as u64 {
            File::open(binary)
                .and_then(|mut f| f.read_exact(&mut header))
                .map_err(io_error)?;
        }
        let arch = if self == Self::CortexM4 { 40 } else { 243 };
        if !header.starts_with(b"\x7fELF\x01\x01\x01") || header[16..20] != [1, 0, arch, 0] {
            return Err(issue(
                "H001",
                "build",
                format!("expected a {} ELF32 object", self.name()),
            ));
        }
        Ok(())
    }
}

pub fn native(source: &str, output: &str, target: Target, optimized: Option<bool>) -> Outcome<()> {
    publish(source, output, target, optimized, None).map(|_| ())
}

// Session-local artifacts never come from a previously published path. The
// compiler configuration and complete generated translation unit must match.
#[derive(Default)]
pub struct Artifact {
    target: Target,
    optimized: Option<bool>,
    source: String,
    bytes: Vec<u8>,
    #[cfg(unix)]
    mode: u32,
}

pub fn publish(
    source: &str,
    output: &str,
    target: Target,
    optimized: Option<bool>,
    cache: Option<&mut Artifact>,
) -> Outcome<bool> {
    let target = if target == Target::Host {
        if cfg!(all(windows, target_arch = "x86_64")) {
            Target::WindowsX64
        } else if cfg!(all(target_os = "linux", target_arch = "aarch64")) {
            Target::LinuxArm64
        } else if cfg!(all(target_os = "linux", target_arch = "x86_64")) {
            Target::LinuxX64
        } else {
            target
        }
    } else {
        target
    };
    let path = Path::new(output);
    let name = path
        .file_name()
        .filter(|_| {
            !output.ends_with(['/', '\\']) && !output.ends_with("/.") && !output.ends_with("\\.")
        })
        .ok_or_else(|| issue("usage", "build", "expected a file path after -o"))?;
    let parent = path
        .parent()
        .filter(|p| !p.as_os_str().is_empty())
        .unwrap_or(Path::new("."))
        .canonicalize()
        .map_err(io_error)?;
    let dest = parent.join(name);
    let exists = || {
        issue(
            "H001",
            "build",
            format!("refusing to overwrite {output:?}. Select a new -o path"),
        )
    };
    match dest.symlink_metadata() {
        Ok(_) => return Err(exists()),
        Err(e) if e.kind() == io::ErrorKind::NotFound => (),
        Err(e) => return Err(io_error(e)),
    }
    let stage = Stage::create(&parent, &dest)?;
    let input = stage.0.join("module.c");
    let binary = stage.0.join(if target == Target::WindowsX64 {
        "program.exe"
    } else {
        "program"
    });
    let hit = cache.as_deref().filter(|c| {
        c.target == target && c.optimized == optimized && c.source == source && !c.bytes.is_empty()
    });
    let reused = hit.is_some();
    if let Some(c) = hit {
        let mut output = File::create_new(&binary).map_err(io_error)?;
        output.write_all(&c.bytes).map_err(io_error)?;
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            output
                .set_permissions(fs::Permissions::from_mode(c.mode))
                .map_err(io_error)?;
        }
        drop(output);
        target.validate(&binary)?;
    } else {
        compile(source, &input, &binary, target, optimized)?;
        if let Some(cache) = cache
            && binary.metadata().map_err(io_error)?.len() <= 8 * 1024 * 1024
        {
            *cache = Artifact {
                target,
                optimized,
                source: source.to_owned(),
                bytes: fs::read(&binary).map_err(io_error)?,
                #[cfg(unix)]
                mode: {
                    use std::os::unix::fs::PermissionsExt;
                    binary.metadata().map_err(io_error)?.permissions().mode() & 0o777
                },
            };
        }
    }
    // The second existence check is atomic with publication, even with two builders.
    fs::hard_link(binary, dest).map_err(|e| {
        if e.kind() == io::ErrorKind::AlreadyExists {
            exists()
        } else {
            io_error(e)
        }
    })?;
    Ok(reused)
}

fn compile(
    source: &str,
    input: &Path,
    binary: &Path,
    target: Target,
    optimized: Option<bool>,
) -> Outcome<()> {
    File::create_new(input)
        .and_then(|mut f| f.write_all(source.as_bytes()))
        .map_err(io_error)?;
    let mut cc = target.compiler()?;
    if !target.hosted() {
        cc.args([
            "-c",
            "-ffreestanding",
            "-fno-builtin",
            "-fno-stack-protector",
            "-fno-unwind-tables",
            "-fno-asynchronous-unwind-tables",
        ]);
    }
    let opt = match (optimized, target) {
        (Some(false), _) => "-O0",
        (Some(true), _) => "-O2",
        (None, t) if t.hosted() => "-O2",
        _ => "-Oz",
    };
    let compiler = cc.get_program().to_string_lossy().into_owned();
    let args: &[&str] = match target {
        Target::WindowsX64 => &["-lshell32"],
        Target::LinuxArm64 | Target::LinuxX64 => &["-lm"],
        Target::Host if cfg!(windows) => &["-lshell32"],
        Target::Host if cfg!(all(unix, not(target_vendor = "apple"))) => &["-lm"],
        _ => &[],
    };
    let result = cc
        .arg("-std=c11")
        .arg("-ffp-contract=off")
        .arg(opt)
        .arg(input)
        .args(args)
        .arg("-o")
        .arg(binary)
        .output()
        .map_err(|e| {
            issue(
                "H001",
                "build",
                format!("cannot invoke {compiler} for {}: {e}", target.name()),
            )
        })?;
    if !result.status.success() {
        let detail = String::from_utf8_lossy(&result.stderr[..result.stderr.len().min(2048)]);
        return Err(issue(
            "H001",
            "build",
            format!("{compiler} failed ({}): {}", result.status, detail.trim()),
        ));
    }
    target.validate(binary)?;
    Ok(())
}
