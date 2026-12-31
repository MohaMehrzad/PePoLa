"""Stage only the reviewed website, browser compiler and their public assets."""
import argparse
from base64 import b64encode
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import posixpath
import re
import subprocess
from urllib.parse import parse_qs, unquote, urlsplit

from build import BRAND, GUIDES, REPO, ROOT, SITE, VERSION
from playground import LessonOptions

DOCUMENTS = {"index.html", "PePoLa.html", "web/play.html"}
DOCUMENTS.update(f"web/{slug}.html" for slug, _ in GUIDES.values())
EXTRA = {
    "LICENSE.txt",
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
        self.examples = []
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
                    if ref[0] == "web/play.html":
                        fields = parse_qs(urlsplit(value).query, keep_blank_values=True)
                        if "example" in fields:
                            self.examples.append(fields["example"])


def allowed(name):
    suffix = Path(name).suffix
    return (name in EXTRA or name in DOCUMENTS or
            name in {"PePoLa-card.txt", "PePoLa-index.txt", "PePoLa-observations.txt",
                     "integrations/editor/pepola-file-icons.vsix", "integrations/windows/pep.ico",
                     "web/play.js", "web/site.css", "web/reader.css", "web/play.css",
                     "verification/kit-suites.jsonl"} or
            (name.startswith(BRAND + "/") and suffix in ART) or
            (name.startswith(("examples/", "stdlib/", "verification/")) and suffix == ".pep") or
            (name.startswith("verification/results/") and suffix in (".json", ".jsonl")))


def prepare(portable=False):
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
    listings = {}
    anchors = {}
    required = set(EXTRA)
    fragments = []
    examples = []
    for page in sorted(DOCUMENTS):
        def hosted(match):
            link = match[1]
            ref = target(page, link)
            if not ref:
                return match[0]
            name, fragment = ref
            if name == "LICENSE":
                return f'href="{posixpath.relpath("LICENSE.txt", posixpath.dirname(page))}"'
            if Path(name).suffix in SOURCE_TYPES or name in {"pepola", "verification/windows-cc"}:
                source = read(name)
                if portable:
                    # Plain text preserves the reviewed bytes, even when main
                    # moves or the preview precedes publication of this version.
                    listing = f"source/{name}.txt"
                    listings[listing] = source
                    return f'href="{posixpath.relpath(listing, posixpath.dirname(page))}"'
                anchor = "#" + fragment if fragment else ""
                return f'href="{REPO}/blob/main/{name}{anchor}"'
            return match[0]

        text = re.sub(r'href="([^"]+)"', hosted, read(page).decode("utf-8"))
        if page == "web/play.html":
            text = text.replace("</main>", '<p class="play-notes"><a href="rust-library.html">Rust library notices</a> · '
                                '<a href="wasi-notices.txt">WASI notices</a></p></main>')
        parsed = Links(page, text)
        examples.extend((page, ids) for ids in parsed.examples)
        anchors[page] = parsed.ids
        for name, fragment in parsed.refs:
            if name != "web/rust-library.html":
                required.add(name)
            if fragment:
                fragments.append((page, name, fragment))
        staged[page] = text.encode()
    lessons = LessonOptions(staged["web/play.html"].decode("utf-8")).lessons
    for page, ids in examples:
        if len(ids) != 1 or ids[0] not in lessons:
            raise ValueError(f"Unknown or repeated example in {page}: {ids}")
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
        if name in listings:
            staged[name] = listings[name]
            continue
        if not allowed(name):
            raise ValueError(f"Unexpected site asset: {name}")
        # The text extension lets browsers display the repository license inline.
        staged[name] = read("LICENSE" if name == "LICENSE.txt" else name)
    if portable:
        staged["README.md"] = f"""<a href="{REPO}"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="{BRAND}/Logo/PePoLa-reversed.svg">
  <img src="{BRAND}/Logo/PePoLa.svg" width="216" alt="PePoLa">
</picture></a>

# PePoLa {VERSION} · Offline website

[Download the website and playground]({REPO}/archive/refs/heads/site-preview.zip)

1. Extract the entire ZIP and open `index.html` in a current browser.
2. Choose **Try PePoLa**. Change the input from `42` to `0` and press **Run**.
3. To see a bug that passes every existing test, open **Try the failing edit** on the homepage.

The browser runs the PePoLa compiler locally using WebAssembly. No installation or server is needed.
Keep the files together. Linked source listings in the source folder are plain text snapshots.
GitHub links and external references need a network connection.

This branch contains a generated snapshot. See [main]({REPO}/tree/main) for the source,
[build instructions]({REPO}/blob/main/web/README.md) and [contribution guide]({REPO}/blob/main/CONTRIBUTING.md).
PePoLa is available under the [MIT License](LICENSE.txt).
The browser distribution includes [Rust library notices](web/rust-library.html) and [WASI notices](web/wasi-notices.txt).
""".encode()
        return staged
    pages = [SITE + ("" if p == "index.html" else p) for p in sorted(DOCUMENTS)]
    entries = "".join(f"<url><loc>{url}</loc></url>\n" for url in pages)
    staged["sitemap.xml"] = (f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                              f'{entries}</urlset>\n').encode()
    return staged


def bundle(staged, wasm):
    # Browsers restrict fetch and module imports from file URLs. Bundle only
    # the pinned worker code. User source stays data in a worker message.
    worker = staged["web/worker.mjs"].decode()
    header = 'import {invoke, traceFiles} from "./runner.mjs"\n'
    if not worker.startswith(header):
        raise ValueError("Unexpected worker imports")
    runner = re.sub(r"^export (?=function )", "", staged["web/runner.mjs"].decode(), flags=re.M)
    script = '"use strict"\n' + runner + "\n" + worker[len(header):]
    if re.search(r"^(?:import|export)\b", script, re.M):
        raise ValueError("Portable worker must be self-contained")
    data = {"wasm": b64encode(wasm).decode("ascii"), "worker": script}
    staged["web/portable.js"] = ("globalThis.pepolaPortable = " + json.dumps(data) + "\n").encode()
    page = staged["web/play.html"]
    start = b'<script defer src="play.js"></script>'
    if page.count(start) != 1:
        raise ValueError("Playground script not found")
    staged["web/play.html"] = page.replace(start, b'<script defer src="portable.js"></script>\n' + start)


def verify_compiler(binary, staged):
    """Run the exact bytes to be distributed before creating the destination."""
    if binary[:8] != b"\0asm\1\0\0\0":
        raise ValueError("Invalid WebAssembly compiler")
    lesson = LessonOptions(staged["web/play.html"].decode("utf-8")).lessons["length"]
    probe = """
        import {readFileSync} from "node:fs"
        import {invoke} from "./web/runner.mjs"
        const wasm = new WebAssembly.Module(readFileSync(0))
        const result = invoke(wasm, "run", process.argv[1], process.argv[2])
        console.log(JSON.stringify(result.reply))
    """
    reply = json.loads(subprocess.check_output(
        ["node", "--input-type=module", "--eval", probe, lesson["source"], lesson["values"]],
        input=binary, cwd=ROOT, timeout=20,
    ))
    if (reply.get("tool_version") != VERSION or reply.get("ok") is not True
            or reply.get("value") != "2.0000006e7" or reply.get("steps") != 12):
        raise ValueError("Rebuild the WebAssembly target for the current compiler and lessons")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New directory for Pages")
    parser.add_argument("--portable", action="store_true", help="Open directly from disk without a server")
    args = parser.parse_args()
    if args.output.exists() or args.output.is_symlink():
        parser.error("Use a new output directory")
    staged = prepare(args.portable)
    wasm = ROOT / "target/wasm32-wasip1/release/pepola.wasm"
    if wasm.resolve() != wasm or not wasm.is_file():
        parser.error("Build the wasm32-wasip1 release target first")
    binary = wasm.read_bytes()
    verify_compiler(binary, staged)
    if args.portable:
        bundle(staged, binary)
    else:
        staged["web/pepola.wasm"] = binary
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
