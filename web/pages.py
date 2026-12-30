"""Stage only the reviewed website, browser compiler and their public assets."""
import argparse
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import posixpath
import re
import subprocess
from urllib.parse import unquote, urlsplit

from build import BRAND, GUIDES, REPO, ROOT, SITE

DOCUMENTS = {"index.html", "PePoLa.html", "web/play.html"}
DOCUMENTS.update(f"web/{slug}.html" for slug, _ in GUIDES.values())
EXTRA = {
    f"{BRAND}/Web/site.webmanifest", f"{BRAND}/Social/PePoLa-card.png",
    "web/runner.mjs", "web/worker.mjs", "web/wasi-notices.txt",
}
SOURCE_TYPES = {".rs", ".c", ".h", ".md", ".py", ".swift", ".ps1", ".sh", ".sha256", ".mjs", ".yml"}
ART = {".png", ".svg", ".ico", ".icns", ".webmanifest"}
MANIFEST = "verification/results/inputs.sha256"


def target(page, link):
    parts = urlsplit(link)
    if parts.scheme in ("https", "http", "mailto", "data"):
        return None
    path = unquote(parts.path)
    if parts.scheme or parts.netloc or path.startswith("/") or "\\" in path:
        raise ValueError(f"Unsupported link in {page}: {link}")
    name = posixpath.normpath(posixpath.join(posixpath.dirname(page), path)) if path else page
    if name == ".." or name.startswith("../"):
        raise ValueError(f"Link outside the site in {page}: {link}")
    return name, unquote(parts.fragment)


class Links(HTMLParser):
    def __init__(self, name, text):
        super().__init__()
        self.ids = set()
        self.refs = []
        self.name = name
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key == "id":
                if value in self.ids:
                    raise ValueError(f"Duplicate anchor in {self.name}: {value}")
                self.ids.add(value)
            if key in ("href", "src", "srcset"):
                ref = target(self.name, value)
                if ref:
                    self.refs.append(ref)


def allowed(name):
    suffix = Path(name).suffix
    return (name in EXTRA or name in DOCUMENTS or
            name in {"PePoLa-card.txt", "PePoLa-index.txt", "PePoLa-observations.txt",
                     "integrations/editor/pepola-file-icons.vsix", "integrations/windows/pep.ico",
                     "web/play.js", "web/site.css", "web/reader.css", "web/play.css"} or
            (name.startswith(BRAND + "/") and suffix in ART) or
            (name.startswith(("examples/", "stdlib/", "verification/")) and suffix == ".pep") or
            (name.startswith("verification/results/") and suffix in (".json", ".jsonl")))


def prepare():
    catalog = {}
    for line in (ROOT / MANIFEST).read_text("ascii").splitlines():
        digest, name = line.split("  ", 1)
        catalog[name] = digest
    catalog[MANIFEST] = sha256((ROOT / MANIFEST).read_bytes()).hexdigest()

    def read(name):
        path = ROOT / name
        if name not in catalog or path.resolve() != path or not path.is_file():
            raise ValueError(f"Unreviewed or missing site input: {name}")
        data = path.read_bytes()
        if sha256(data).hexdigest() != catalog[name]:
            raise ValueError(f"Stale source manifest for {name}")
        return data

    staged = {}
    anchors = {}
    required = set(EXTRA)
    fragments = []
    for page in sorted(DOCUMENTS):
        def hosted(match):
            link = match[1]
            ref = target(page, link)
            if not ref:
                return match[0]
            name, fragment = ref
            if Path(name).suffix in SOURCE_TYPES or name in {"pepola", "verification/windows-cc", "LICENSE"}:
                read(name)
                anchor = "#" + fragment if fragment else ""
                return f'href="{REPO}/blob/main/{name}{anchor}"'
            return match[0]

        text = re.sub(r'href="([^"]+)"', hosted, read(page).decode("utf-8"))
        if page == "web/play.html":
            text = text.replace("</main>", '<p class="play-notes"><a href="rust-library.html">Rust library notices</a> · '
                                '<a href="wasi-notices.txt">WASI notices</a></p></main>')
        parsed = Links(page, text)
        anchors[page] = parsed.ids
        for name, fragment in parsed.refs:
            if name != "web/rust-library.html":
                required.add(name)
            if fragment:
                fragments.append((page, name, fragment))
        staged[page] = text.encode()
    for page, name, fragment in fragments:
        if name in anchors and fragment not in anchors[name]:
            raise ValueError(f"Missing anchor from {page}: {name}#{fragment}")
    for name in sorted(required):
        if name.endswith(".webmanifest"):
            for icon in json.loads(read(name))["icons"]:
                required.add(target(name, icon["src"])[0])
        if name.endswith(".css"):
            for url in re.findall(r'url\(["\']?([^)"\']+)', read(name).decode()):
                ref = target(name, url)
                if ref:
                    required.add(ref[0])
    for name in sorted(required - DOCUMENTS):
        if not allowed(name):
            raise ValueError(f"Unexpected site asset: {name}")
        staged[name] = read(name)
    pages = [SITE + ("" if p == "index.html" else p) for p in sorted(DOCUMENTS)]
    entries = "".join(f"<url><loc>{url}</loc></url>\n" for url in pages)
    staged["sitemap.xml"] = (f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                              f'{entries}</urlset>\n').encode()
    return staged


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New directory for Pages")
    args = parser.parse_args()
    if args.output.exists() or args.output.is_symlink():
        parser.error("Use a new output directory")
    staged = prepare()
    wasm = ROOT / "target/wasm32-wasip1/release/pepola.wasm"
    if wasm.resolve() != wasm or not wasm.is_file() or wasm.read_bytes()[:8] != b"\0asm\1\0\0\0":
        parser.error("Build the wasm32-wasip1 release target first")
    staged["web/pepola.wasm"] = wasm.read_bytes()
    toolchain = subprocess.check_output(["rustc", "--print", "sysroot"], text=True).strip()
    notices = Path(toolchain) / "share/doc/rust"
    staged["web/rust-library.html"] = (notices / "COPYRIGHT-library.html").read_bytes()
    for name in ("MIT", "Apache-2.0"):
        path = f"licenses/{name}.txt"
        staged[f"web/{path}"] = (notices / path).read_bytes()
    args.output.mkdir(parents=True)
    for name, data in staged.items():
        destination = args.output / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as file:
            file.write(data)
    print(f"Staged {len(DOCUMENTS)} pages and {len(staged) - len(DOCUMENTS)} assets in {args.output}")


if __name__ == "__main__":
    main()
