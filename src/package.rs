//! A package is a single entry module and its declared, local dependency graph.
//! The three standard modules are embedded source files. No registry or ambient
//! search path participates in resolution.
#[path = "link.rs"]
mod link;

use crate::data::Types;
use crate::lang::{Ident, MAX_BYTES, Type, source_id};
use crate::report::{Failure, Outcome, issue, json};
use crate::syntax::{self, Parsed};
use std::collections::{HashMap, HashSet};
use std::fs;
use std::io::Read;
use std::path::Path;
use std::rc::Rc;

pub const MAX_FILES: usize = 32;
pub const MAX_PACKAGE: usize = 256 * 1024;

pub const STANDARD: &[(&str, &str)] = &[
    ("math", include_str!("../stdlib/math.pep")),
    ("geometry", include_str!("../stdlib/geometry.pep")),
    ("strings", include_str!("../stdlib/strings.pep")),
];

#[derive(Clone, Debug)]
pub struct Unit {
    pub name: String,
    pub file: String,
    pub embedded: bool,
    pub bytes: Rc<[u8]>,
    pub canonical: String,
    pub imports: Vec<usize>,
}

impl Unit {
    // The same selector must name the same module after an unrelated graph
    // edit. Reserve the standard names even before an embedded import loads.
    pub fn qualifier(&self) -> std::borrow::Cow<'_, str> {
        if !self.embedded && STANDARD.iter().any(|&(n, _)| n == self.name) {
            format!("root::{}", self.name).into()
        } else {
            self.name.as_str().into()
        }
    }
}

#[derive(Clone, Debug, Default)]
pub struct Package {
    pub units: Vec<Unit>,
    pub origins: Vec<usize>,
    pub types: Types,
    pub(crate) type_units: Vec<usize>,
    shared: HashMap<String, Vec<link::Binding>>,
    hypot3_declarations: Vec<usize>,
    streamed: bool,
}

impl Package {
    // Compare the original entry, never a proposed replacement, to the file.
    // Standard input is already a fixed buffer and cannot be read a second time.
    pub fn confirm_sources(&self, file: &str, original: &[u8]) -> Outcome<()> {
        self.confirm_imports()?;
        if file != "-" && !self.streamed {
            let path = Path::new(file);
            if !read_regular(path, true).is_ok_and(|bytes| &*bytes == original) {
                return Err(issue(
                    "V001",
                    "slot",
                    "entry changed while validating this edit",
                ));
            }
        }
        Ok(())
    }

    // Every candidate is checked against one import graph. Revalidate the
    // dependencies before reporting a preview, even after a candidate fails.
    pub fn confirm_imports(&self) -> Outcome<()> {
        for unit in self.units.iter().skip(1) {
            if unit.embedded {
                continue;
            }
            if !read_sibling(Path::new(&unit.file)).is_ok_and(|raw| raw == unit.bytes) {
                return Err(issue(
                    "V001",
                    "slot",
                    "import changed while validating this edit",
                ));
            }
        }
        Ok(())
    }

    pub fn extended(&self) -> bool {
        !self.units.is_empty()
    }

    pub fn root_count(&self) -> usize {
        self.origins.iter().take_while(|&&i| i == 0).count()
    }

    pub fn identity(&self, raw: &[u8]) -> String {
        if !self.extended() {
            return source_id(raw);
        }
        let mut bytes = Vec::new();
        for unit in &self.units {
            bytes.extend_from_slice(&(unit.bytes.len() as u32).to_le_bytes());
            bytes.extend_from_slice(&unit.bytes);
        }
        format!("m-{}", &source_id(&bytes)[2..])
    }

    fn diagnostic(&self, id: usize, e: Failure) -> Failure {
        if id == 0 {
            return e;
        }
        let unit = &self.units[id];
        e.in_file(&unit.file, unit.bytes.clone())
    }

    pub fn in_function(&self, id: usize, e: Failure) -> Failure {
        self.diagnostic(self.origins[id], e)
    }

    pub fn visible(&self, caller: usize, other: usize) -> bool {
        caller == other || self.units[caller].imports.contains(&other)
    }

    pub fn can_call(&self, caller: usize, other: usize) -> bool {
        self.visible(self.origins[caller], self.origins[other])
    }

    pub fn can_construct(&self, caller: usize, ty: usize) -> bool {
        self.visible(self.origins[caller], self.type_units[ty])
    }

    fn check_type(&self, unit: usize, ty: &Type) -> Outcome<()> {
        match ty {
            Type::Named(name) => {
                if let Some(id) = self.types.find(name)
                    && !self.visible(unit, self.type_units[id])
                {
                    return Err(issue(
                        "N001",
                        "imports",
                        format!(
                            "import '{}' to use '{name}'",
                            self.units[self.type_units[id]].name
                        ),
                    ));
                }
            }
            Type::List(t, _) | Type::Option(t) => self.check_type(unit, t)?,
            Type::Result(t, e) => {
                self.check_type(unit, t)?;
                self.check_type(unit, e)?;
            }
            _ => (),
        }
        self.types.layout(ty).map(|_| ())
    }

    pub fn inventory(&self) -> String {
        self.units
            .iter()
            .map(|u| {
                let uses = u
                    .imports
                    .iter()
                    .map(|&i| json(&self.units[i].name))
                    .collect::<Vec<_>>()
                    .join(",");
                format!(
                    r#"{{"module":{},"embedded":{},"source_id":{},"bytes":{},"imports":[{uses}]}}"#,
                    json(&u.name),
                    u.embedded,
                    json(&source_id(&u.bytes)),
                    u.bytes.len()
                )
            })
            .collect::<Vec<_>>()
            .join(",")
    }
}

fn read_sibling(path: &Path) -> std::io::Result<Rc<[u8]>> {
    read_regular(path, false)
}

// A session and an edit recheck need a repeatable input. Imported siblings
// must also be regular files at the leaf, even if a save races with open().
pub fn open_regular(path: &Path, follow: bool) -> std::io::Result<fs::File> {
    let invalid = || std::io::Error::other("expected a regular .pep file");
    let before = if follow {
        path.metadata()?
    } else {
        path.symlink_metadata()?
    };
    if !before.is_file() {
        return Err(invalid());
    }
    let mut options = fs::OpenOptions::new();
    options.read(true);
    #[cfg(any(
        target_os = "macos",
        all(
            target_os = "linux",
            any(target_arch = "aarch64", target_arch = "x86_64")
        )
    ))]
    {
        use std::os::unix::fs::OpenOptionsExt;
        #[cfg(target_os = "macos")]
        let (nonblock, nofollow) = (0x4, 0x100); // Darwin fcntl.h
        #[cfg(all(target_os = "linux", target_arch = "aarch64"))]
        let (nonblock, nofollow) = (0x800, 0x8000); // Linux arch/arm64/include/uapi/asm/fcntl.h
        #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
        let (nonblock, nofollow) = (0x800, 0x20000); // Linux include/uapi/asm-generic/fcntl.h
        options.custom_flags(nonblock | if follow { 0 } else { nofollow });
    }
    #[cfg(windows)]
    if !follow {
        use std::os::windows::fs::OpenOptionsExt;
        options.custom_flags(0x00200000); // FILE_FLAG_OPEN_REPARSE_POINT
    }
    let handle = options.open(path)?;
    let actual = handle.metadata()?;
    if !actual.is_file() {
        return Err(invalid());
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::MetadataExt;
        if (actual.dev(), actual.ino()) != (before.dev(), before.ino()) {
            return Err(std::io::Error::other("source changed while opening"));
        }
    }
    #[cfg(windows)]
    if !follow {
        use std::os::windows::fs::MetadataExt;
        if actual.file_attributes() & 0x400 != 0 {
            return Err(invalid());
        }
    }
    Ok(handle)
}

fn read_regular(path: &Path, follow: bool) -> std::io::Result<Rc<[u8]>> {
    let mut bytes = Vec::new();
    open_regular(path, follow)?
        .take((MAX_BYTES + 1) as u64)
        .read_to_end(&mut bytes)?;
    Ok(bytes.into())
}

fn dependency(
    base: Option<&Path>,
    id: &Ident,
    snapshot: Option<&Package>,
) -> Outcome<(String, Rc<[u8]>)> {
    let name = &id.text;
    if let Some(package) = snapshot {
        return package
            .units
            .iter()
            .skip(1)
            .find(|unit| &unit.name == name)
            .map(|unit| (unit.file.clone(), unit.bytes.clone()))
            .ok_or_else(|| issue("V001", "slot", "edit changed the import graph"));
    }
    if let Some((_, text)) = STANDARD.iter().find(|(n, _)| *n == name) {
        return Ok((format!("std/{name}.pep"), text.as_bytes().into()));
    }
    let error =
        |why: &str| issue("M001", "imports", format!("cannot import '{name}'. {why}")).at(id.span);
    let dir = base.ok_or_else(|| error("Local modules require a file entry"))?;
    // Names are single lowercase identifiers. Refuse links and non-regular inputs.
    let path = dir.join(format!("{name}.pep"));
    let bytes = read_sibling(&path).map_err(|e| error(&e.to_string()))?;
    Ok((path.to_string_lossy().into_owned(), bytes))
}

type CachedParse = (Rc<[u8]>, Parsed);

#[derive(Default)]
pub struct ParseCache {
    enabled: bool,
    pub streamed: bool,
    previous: HashMap<(bool, String), CachedParse>,
    pub reused: usize,
}

impl ParseCache {
    pub fn for_input(streamed: bool) -> Self {
        Self {
            streamed,
            ..Self::default()
        }
    }

    pub fn for_session() -> Self {
        Self {
            enabled: true,
            ..Self::default()
        }
    }

    pub fn retain_graph(&mut self, entry: &str, package: &Package) {
        self.previous.retain(|(embedded, path), _| {
            !embedded && path == entry
                || package
                    .units
                    .iter()
                    .any(|u| u.embedded == *embedded && u.file == *path)
        });
    }

    fn parse(&mut self, file: &str, bytes: &Rc<[u8]>, embedded: bool) -> Outcome<Parsed> {
        // A one-shot check never needs a second copy of its full parse tree.
        if !self.enabled {
            return syntax::parse(bytes);
        }
        let key = (embedded, file.to_owned());
        if let Some((old, parsed)) = self.previous.get(&key)
            && old.as_ref() == bytes.as_ref()
        {
            self.reused += 1;
            return Ok(parsed.clone());
        }
        let parsed = syntax::parse(bytes)?;
        self.previous.remove(&key);
        // Even a sequence of failed loads must stay within a single package's
        // input budget. A successful check also evicts every unreachable file.
        let held: usize = self.previous.values().map(|(raw, _)| raw.len()).sum();
        if self.previous.len() >= MAX_FILES || held + bytes.len() > MAX_PACKAGE {
            self.previous.clear();
        }
        self.previous.insert(key, (bytes.clone(), parsed.clone()));
        Ok(parsed)
    }
}

struct Loader<'a> {
    base: Option<&'a Path>,
    snapshot: Option<&'a Package>,
    package: Package,
    ids: HashMap<String, usize>,
    visiting: HashSet<usize>,
    parsed: Vec<Parsed>,
    order: Vec<usize>,
    total: usize,
    cache: &'a mut ParseCache,
}

impl Loader<'_> {
    fn add(&mut self, file: String, bytes: Rc<[u8]>, parsed: Parsed) -> Outcome<usize> {
        let id = self.parsed.len();
        self.total += bytes.len();
        if id >= MAX_FILES || self.total > MAX_PACKAGE {
            return Err(issue(
                "L001",
                "imports",
                "a package can contain up to 32 modules and 256 KiB of source",
            ));
        }
        let header = parsed.header.as_ref().expect("module already verified");
        let name = header.name.text.clone();
        let imports = header.imports.clone();
        if id != 0 || !STANDARD.iter().any(|&(n, _)| n == name) {
            self.ids.insert(name.clone(), id);
        }
        self.visiting.insert(id);
        self.package.units.push(Unit {
            embedded: id != 0 && STANDARD.iter().any(|&(n, _)| n == name),
            name,
            file,
            bytes,
            canonical: parsed.canonical.clone(),
            imports: Vec::new(),
        });
        self.parsed.push(parsed);
        let mut seen = HashSet::new();
        for import in &imports {
            let err = |msg: &str| {
                issue("M001", "imports", format!("{msg} '{}'", import.text)).at(import.span)
            };
            if !seen.insert(import.text.as_str()) {
                return Err(self.package.diagnostic(id, err("duplicate import")));
            }
            let other = if let Some(&known) = self.ids.get(&import.text) {
                if self.visiting.contains(&known) {
                    return Err(self.package.diagnostic(id, err("cyclic import of")));
                }
                known
            } else {
                let (file, bytes) = dependency(self.base, import, self.snapshot)
                    .map_err(|e| self.package.diagnostic(id, e))?;
                let parsed = self
                    .cache
                    .parse(
                        &file,
                        &bytes,
                        STANDARD.iter().any(|&(n, _)| n == import.text),
                    )
                    .map_err(|e| e.in_file(&file, bytes.clone()))?;
                if parsed
                    .header
                    .as_ref()
                    .is_none_or(|h| h.name.text != import.text)
                {
                    return Err(self
                        .package
                        .diagnostic(id, err("expected imported file to declare module")));
                }
                self.add(file, bytes, parsed)?
            };
            self.package.units[id].imports.push(other);
        }
        self.visiting.remove(&id);
        self.order.push(id);
        Ok(id)
    }
}

pub fn load(raw: &[u8], file: &str, cache: &mut ParseCache) -> Outcome<(Parsed, Package)> {
    load_against(raw, file, cache, None)
}

pub fn load_against(
    raw: &[u8],
    file: &str,
    cache: &mut ParseCache,
    snapshot: Option<&Package>,
) -> Outcome<(Parsed, Package)> {
    cache.reused = 0;
    let bytes: Rc<[u8]> = raw.into();
    let root = cache.parse(file, &bytes, false)?;
    if root.header.is_none() {
        let package = Package {
            streamed: cache.streamed,
            origins: vec![0; root.declarations.len()],
            ..Package::default()
        };
        return Ok((root, package));
    }
    let mut loader = Loader {
        snapshot,
        base: if file == "-" {
            None
        } else {
            Path::new(file).parent()
        },
        package: Package {
            streamed: cache.streamed,
            ..Package::default()
        },
        ids: HashMap::new(),
        visiting: HashSet::new(),
        parsed: Vec::new(),
        order: Vec::new(),
        total: 0,
        cache,
    };
    loader.add(file.to_owned(), bytes, root)?;
    loader.link()?;
    let mut package = loader.package;
    let mut parsed = loader.parsed.into_iter();
    let mut root = parsed.next().unwrap();
    package.origins.resize(root.declarations.len(), 0);
    for (i, module) in parsed.enumerate() {
        root.declarations.extend(module.declarations);
        package.origins.resize(root.declarations.len(), i + 1);
    }
    for (i, (sig, _)) in root.declarations.iter().enumerate() {
        let id = package.origins[i];
        for (param, t) in &sig.params {
            package
                .check_type(id, t)
                .map_err(|e| package.diagnostic(id, e.at(param.span)))?;
        }
        package
            .check_type(id, &sig.result)
            .map_err(|e| package.diagnostic(id, e.at(sig.name.span)))?;
    }
    Ok((root, package))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_cache_obeys_file_and_byte_caps_between_successful_loads() {
        let source = b"fn main()->u32!{}=42";
        let mut padded = source.to_vec();
        padded.resize(MAX_BYTES, b' ');
        let bytes: Rc<[u8]> = padded.into();
        let mut once = ParseCache::default();
        once.parse("one.pep", &bytes, false).unwrap();
        assert!(once.previous.is_empty());

        let mut cache = ParseCache::for_session();
        for size in [MAX_BYTES, source.len()] {
            let raw: Rc<[u8]> = bytes[..size].into();
            for i in 0..MAX_FILES + 2 {
                let name = format!("file{i}.pep");
                let record = cache.parse(&name, &raw, false).unwrap();
                let cached = cache.parse(&name, &raw, false).unwrap();
                assert!(Rc::ptr_eq(
                    &record.declarations[0].1,
                    &cached.declarations[0].1
                ));
                assert!(cache.previous.len() <= MAX_FILES);
                assert!(
                    cache
                        .previous
                        .values()
                        .map(|(raw, _)| raw.len())
                        .sum::<usize>()
                        <= MAX_PACKAGE
                );
            }
        }
        let last = format!("file{}.pep", MAX_FILES + 1);
        cache.retain_graph(&last, &Package::default());
        assert_eq!(cache.previous.len(), 1);
        assert!(cache.previous.contains_key(&(false, last)));
    }
}
