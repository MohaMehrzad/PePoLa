"""Build the offline PePoLa site from the current guides and approved artwork."""
import argparse
from html import escape, unescape
from pathlib import Path
import posixpath
import re
import subprocess
import tomllib
from urllib.parse import urlsplit

if __package__:
    from . import playground, research
else:
    import playground
    import research

ROOT = Path(__file__).resolve().parents[1]
BRAND = "brand/PePoLa"
REPO = "https://github.com/MohaMehrzad/PePoLa"
SITE = "https://mohamehrzad.github.io/PePoLa/"
VERSION = tomllib.loads((ROOT / "Cargo.toml").read_text(encoding="utf-8"))["package"]["version"]
GUIDES = {
    "README.md": ("start", "Get started"),
    "AGENTS.md": ("agents", "Agent quick start"),
    "LANGUAGE.md": ("language", "Language manual"),
    "docs/agent-adoption.md": ("agent-adoption", "Adoption evidence"),
    "docs/phase-4d.md": ("phase-4d", "Phase 4D findings"),
    "ROADMAP.md": ("roadmap", "Roadmap"),
    "docs/0-compiler.md": ("0-compiler", "0-Compiler"),
    "docs/compiler-readiness.md": ("compiler-readiness", "0 · Preparation"),
    "docs/compiler-contract.md": ("compiler-contract", "Compiler host interface"),
    "docs/compiler-port.md": ("compiler-port", "0.5 · Implementation"),
    "docs/compiler-validation.md": ("compiler-validation", "Compiler validation"),
    "IMPLEMENTATION.md": ("implementation", "Toolchain & ABI"),
    "verification/README.md": ("verification", "Verification"),
    "HARDENING.md": ("hardening", f"{VERSION} hardening"),
    "integrations/README.md": ("icons", "File icons"),
    "integrations/editor/README.md": ("editor", "Editor integration"),
    "web/README.md": ("website", "Website build"),
    "CONTRIBUTING.md": ("contributing", "Contributing"),
}


def page(content, slug="", title="Systems programming for AI agents"):
    base = "../" if slug else ""
    art = base + BRAND
    web = base + "web/"
    canonical = SITE + (f"web/{slug}.html" if slug else "")
    extra = '<link rel="stylesheet" href="play.css">' if slug == "play" else ""
    links = (
        (web + "play.html", "Try it"),
        (web + "start.html", "Docs"),
        (web + "language.html", "Language"),
        (base + "PePoLa.html", "Research"),
        (REPO, "GitHub"),
    )
    navigation = ""
    for url, label in links:
        current = ' aria-current="page"' if url == web + slug + ".html" else ""
        navigation += f'<a{current} href="{url}">{label}</a>'
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta name="theme-color" content="#14132c">
<title>{escape(title)} · PePoLa</title>
<meta name="description" content="PePoLa is an experimental systems language for AI agents. Write, test and compile programs offline on macOS, Linux and Windows.">
<meta property="og:title" content="PePoLa · {escape(title)}">
<link rel="canonical" href="{canonical}">
<meta property="og:url" content="{canonical}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="PePoLa">
<meta name="twitter:card" content="summary_large_image">
<meta property="og:image" content="{SITE}{BRAND}/Social/PePoLa-card.png">
<meta property="og:image:alt" content="PePoLa">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<link rel="icon" type="image/x-icon" href="{art}/Web/favicon.ico">
<link rel="icon" type="image/svg+xml" sizes="any" href="{art}/Web/favicon.svg">
<link rel="apple-touch-icon" href="{art}/Web/apple-touch-icon.png">
<script>
// File URLs cannot load a web app manifest in WebKit.
if (location.protocol === "https:" || location.protocol === "http:") {{
  const manifest = document.createElement("link")
  manifest.rel = "manifest"
  manifest.href = "{art}/Web/site.webmanifest"
  document.head.append(manifest)
}}
</script>
<link rel="stylesheet" href="{web}site.css">{extra}
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header><div class="wrap bar">
<a class="logo" href="{base}index.html" aria-label="PePoLa home"><picture>
<source media="screen and (prefers-color-scheme: dark)" srcset="{art}/Logo/PePoLa-reversed.svg">
<img src="{art}/Logo/PePoLa.svg" width="165" height="30" alt="PePoLa">
</picture></a>
<nav aria-label="Main">{navigation}</nav>
<a class="version" href="{web}hardening.html">v{VERSION}</a>
</div></header>
{content}
<footer class="wrap">
<a href="{base}index.html"><img src="{art}/Web/favicon.svg" width="24" height="24" alt=""> PePoLa</a>
<a href="{web}roadmap.html">Roadmap</a><a href="{web}agent-adoption.html">Adoption evidence</a>
<a href="{web}verification.html">Verification</a>
<a href="{web}website.html">Build the site</a>
<a href="{web}contributing.html">Contributing</a>
<a href="{REPO}">GitHub</a>
<a href="{base}LICENSE">MIT License</a>
</footer>
</body></html>
"""


def homepage():
    source = (ROOT / "examples/previous.pep").read_text(encoding="utf-8").strip()
    if "=if(" not in source:
        raise ValueError("Review the homepage example and its output before building")
    signature, expression = escape(source).split("=", 1)
    blurb = {
        "language": "Compare values, check ownership and preview an edit.",
        "agents": "Give an agent a small task with a checkable result.",
        "phase-4d": "See which changes passed tests and which met the full rule.",
        "agent-adoption": "Explore what helped agents and where they went wrong.",
        "roadmap": "Trace the path from bounded programs to applications.",
        "0-compiler": "See what it will take for PePoLa to compile itself.",
        "hardening": "Check the native targets, rounding, caller review and the earlier 43 findings.",
        "start": "Run a program and try a change without saving it.",
        "implementation": "Follow a program from source to native code.",
        "verification": "Reproduce the checks on macOS, Linux and Intel Windows.",
        "icons": "Recognize .pep files in your editor and file browser.",
        "editor": "Set up the extension in Antigravity or VS Code.",
    }
    directory = "".join(
        f'<a href="web/{slug}.html"><strong>{escape(title)}<span>→</span></strong>{blurb[slug]}</a>'
        for slug, title in GUIDES.values() if slug in blurb
    )
    return page(f"""<main class="wrap" id="main">
<section class="hero">
<div class="intro">
<h1>Systems programming <br><em>for AI agents.</em></h1>
<p>PePoLa is an experimental language for native programs on Apple silicon Macs, Linux (ARM64 and x86-64) and Intel PCs running Windows. An agent can inspect one expression or write a whole module. The same compiler checks both offline.</p>
<div class="actions"><a class="button" href="web/play.html">Try PePoLa <span>→</span></a>
<a href="web/start.html">Get started</a></div>
</div>
<div class="art"><img src="{BRAND}/Mark/PePoLa.svg" width="512" height="372" alt="The PePoLa Agent, two slashes inside glass brackets"></div>
</section>
<section class="console" aria-label="Example program and result">
<div><a class="filename" href="examples/previous.pep"><img src="{BRAND}/Editor/pep-small.svg" alt="" width="23" height="23">previous.pep</a>
<pre><code><b>fn</b> {signature.removeprefix("fn ")}=
  <b>{expression[:2]}</b>{expression[2:]}</code></pre></div>
<div><span class="terminal">Terminal</span>
<pre><code><span class="prompt">$ </span>./pepola run examples/previous.pep 42
<samp>some(41)</samp></code></pre></div>
</section>
<p class="caption">The function returns the previous number. Try <code>0</code> and it returns <code>none</code>. <a href="web/start.html#working-examples">More examples →</a></p>
<section class="study" aria-labelledby="study-title">
<div><p class="label">Native edits · Phase 4D</p>
<h2 id="study-title">Can an agent tell when a fix is wrong?</h2>
<p>A <a href="web/agent-adoption.html#when-leaving-the-original-alone-is-better">proposed edit</a> passed all four buffer tests. A different input exposed the mistake.
See when four agents could fix a program and when passing tests gave them the wrong answer.</p>
<a href="web/phase-4d.html">Read the findings →</a></div>
<div class="case"><p class="label">Rechecked · v{VERSION}</p>
<a class="filename" href="examples/buffer.pep"><img src="{BRAND}/Editor/pep-small.svg" alt="" width="23" height="23">buffer.pep</a>
<dl><div><dt>Visible tests</dt><dd>4 of 4 passed</dd></div>
<div><dt>Expected for <code>main(1,7)</code></dt><dd>11</dd></div>
<div><dt>Candidate returned</dt><dd>42</dd></div></dl>
<a href="web/play.html?example=buffer-38">Try the failing edit →</a></div>
</section>
<section class="directory"><h2>Documentation</h2><div>{directory}</div></section>
</main>""")


def guide_link(source, link, reader=False):
    """Keep edition chapters together and route current guides to their own pages."""
    parts = urlsplit(link)
    if parts.scheme or parts.netloc:
        return link
    if not parts.path and not reader:
        return link
    target = (posixpath.normpath(posixpath.join(posixpath.dirname(source), parts.path))
              if parts.path else source)
    fragment = parts.fragment
    if target in GUIDES:
        target = "web/" + GUIDES[target][0] + ".html"
    elif target in research.SOURCES:
        slug = research.SOURCES[target]
        fragment = slug + ("-" + fragment if fragment else "")
        target = "PePoLa.html"
    if reader and target == "PePoLa.html":
        target = ""
        fragment = fragment or "overview"
    elif not reader:
        target = posixpath.relpath(target, "web")
    return parts._replace(path=target, fragment=fragment).geturl()


def accessible_table(match):
    """Carry header names into the narrow-screen layout without losing table semantics."""
    table = match[0]
    headings = re.findall(r"<th\b[^>]*>(.*?)</th>", table)
    labels = [escape(unescape(re.sub(r"<[^>]*>", "", title))) for title in headings]
    if not labels:
        raise ValueError("Every table needs column headings")

    def row(match):
        tags = re.findall(r"<td\b", match[1])
        if tags and len(tags) != len(labels):
            raise ValueError("Table row and header widths disagree")
        columns = iter(labels)

        def cell(tag):
            return f'<td role="cell" data-column="{next(columns)}"{tag[1]}>'
        html = re.sub(r"<td\b([^>]*)>", cell, match[1])
        return f'<tr role="row">{html}</tr>'

    table = re.sub(r"<tr\b[^>]*>(.*?)</tr>", row, table, flags=re.S)
    table = re.sub(r"<th\b", '<th role="columnheader" scope="col"', table)
    table = table.replace("<thead>", '<thead role="rowgroup">').replace(
        "<tbody>", '<tbody role="rowgroup">')
    return (f'<div class="data" role="region" aria-label="{" / ".join(labels)}" tabindex="0">'
            + table.replace("<table>", '<table role="table">') + "</div>")


def render(source, reader=False):
    markdown = (ROOT / source).read_text(encoding="utf-8")
    # The shared header replaces the Markdown masthead on browser pages.
    start = re.search(r"^# ", markdown, re.MULTILINE)
    if not start:
        raise ValueError(f"Missing title in {source}")
    rendered = subprocess.run(
        ["pandoc", "--from=gfm", "--to=html5", "--syntax-highlighting=none", "--wrap=none"],
        input=markdown[start.start():], encoding="utf-8", stdout=subprocess.PIPE, check=True,
    ).stdout
    rendered = re.sub(
        r'(href|src)="([^"]+)"',
        lambda m: f'{m[1]}="{guide_link(source, m[2], reader)}"', rendered,
    )
    # Raw files have no line anchors when opened from disk.
    rendered = re.sub(
        r'<a href="([^":#]+)#L(\d+)">([^<]+)</a>',
        r'<a href="\1">\3, line \2</a>', rendered,
    )
    tables = re.sub(r"<table>.*?</table>", accessible_table, rendered, flags=re.S)
    return tables if reader else tables.replace('class="data" role="region"', 'class="table" role="region"')


def document(source, slug, title):
    rendered = render(source)
    nav = []
    for other, name in GUIDES.values():
        current = ' aria-current="page"' if other == slug else ""
        nav.append(f'<a{current} href="{other}.html">{escape(name)}</a>')
    outline = "".join(f'<a href="#{anchor}">{label}</a>' for anchor, label in
                      re.findall(r'<h2 id="([^"]+)">(.*?)</h2>', rendered))
    sidebar = f"""<nav aria-label="Documentation"><strong>Documentation</strong>{"".join(nav)}</nav>
<nav class="outline" aria-label="On this page"><strong>On this page</strong>{outline}</nav>"""
    return page(f"""<main class="wrap docs" id="main">
<aside>{sidebar}</aside>
<details class="mobile"><summary>Guides and sections</summary>{sidebar}</details>
<article>{rendered}<p class="source"><a href="../{source}">View Markdown source</a></p></article>
</main>""", slug, title)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Compare pages without changing them")
    parser.add_argument("--vocab-dir", type=Path, help="Remeasure the research index with pinned vocabularies")
    args = parser.parse_args()
    reader, index = research.build(render, VERSION, args.vocab_dir)
    pages = {"index.html": homepage(), "PePoLa.html": reader, research.INDEX: index,
             "web/play.html": page(playground.render(ROOT, VERSION), "play", "Try PePoLa")}
    for source, (slug, title) in GUIDES.items():
        pages[f"web/{slug}.html"] = document(source, slug, title)
    changed = [name for name, data in pages.items()
               if not (ROOT / name).is_file() or (ROOT / name).read_bytes() != data.encode("utf-8")]
    if args.check and changed:
        parser.error("Stale documentation: " + ", ".join(changed))
    for name in changed:
        (ROOT / name).write_bytes(pages[name].encode("utf-8"))
    print(f"Checked {len(pages) - 1} pages and the section index, updated {len(changed)} files.")


if __name__ == "__main__":
    main()
