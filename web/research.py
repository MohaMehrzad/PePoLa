"""Build the offline research reader and byte-addressed section index."""
import base64
import hashlib
from html import escape, unescape
import json
import os
from pathlib import Path
import re
import tempfile

ROOT = Path(__file__).resolve().parents[1]
INDEX = "PePoLa-index.txt"
CHAPTERS = {
    "overview": "Overview",
    "roadmap": "Milestone mapping",
    "kernel": "K · Language core",
    "semantics": "Conformance",
    "resources": "R · Resource design",
    "parallel": "T · Thread design",
    "targets": "Compiler & targets",
    "workloads": "Applications",
    "decisions": "Design choices",
    "authoring": "Writing PePoLa",
    "card": "Small-agent card",
    "agent": "Proposed edit protocol",
    "trial": "Paper trial",
    "research": "Research findings",
    "notation": "Notation costs",
    "experiments": "Usability tests",
    "relations": "Comparison tests",
    "checks": "Specification checks",
    "controls": "Workload checks",
    "baselines": "Toolchain baselines",
    "validation": "Evaluation plan",
    "review": "Review findings",
    "sources": "Original sources",
    "snapshots": "Original captures",
    "evidence": "Round two records",
}
GROUPS = {
    "overview": "Research edition 01",
    "kernel": "Specification",
    "authoring": "Agent authoring",
    "research": "Evidence",
    "validation": "Validation",
    "sources": "Appendix",
}
SOURCES = {("RESEARCH.md" if slug == "overview" else f"docs/{slug}.md"): slug
           for slug in CHAPTERS}
VOCAB = {
    "qwen-tokenizer.json": "c0382117ea329cdf097041132f6d735924b697924d6f6fc3945713e96ce87539",
    "cl100k_base.tiktoken": "223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7",
    "o200k_base.tiktoken": "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d",
}
HEADING = re.compile(r'<h([1-5]) id="([^"]+)">(.*?)</h\1>')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def measure_tokens(directory):
    """Optional full recount. Load only the three published, pinned vocabularies."""
    import tiktoken
    import tokenizers

    if (tokenizers.__version__, tiktoken.__version__) != ("0.22.1", "0.12.0"):
        raise ValueError("Reindex with tokenizers 0.22.1 and tiktoken 0.12.0")
    for name, expected in VOCAB.items():
        if digest((directory / name).read_bytes()) != expected:
            raise ValueError(f"Wrong vocabulary for {name}. See docs/snapshots.md")
    qwen = tokenizers.Tokenizer.from_file(str(directory / "qwen-tokenizer.json"))
    # Prepopulate the pinned tiktoken release's cache from verified local bytes.
    old_cache = os.environ.get("TIKTOKEN_CACHE_DIR")
    with tempfile.TemporaryDirectory() as cache:
        os.environ["TIKTOKEN_CACHE_DIR"] = cache
        try:
            encodings = []
            for name in ("cl100k_base", "o200k_base"):
                url = f"https://openaipublic.blob.core.windows.net/encodings/{name}.tiktoken"
                key = hashlib.sha1(url.encode("ascii")).hexdigest()
                (Path(cache) / key).write_bytes((directory / f"{name}.tiktoken").read_bytes())
                encodings.append(tiktoken.get_encoding(name))
        finally:
            if old_cache is None:
                del os.environ["TIKTOKEN_CACHE_DIR"]
            else:
                os.environ["TIKTOKEN_CACHE_DIR"] = old_cache

    def measure(raw):
        text = raw.decode("utf-8")
        ids = qwen.encode(text, add_special_tokens=False).ids
        if qwen.decode(ids, skip_special_tokens=False) != text:
            raise ValueError("Qwen token round trip changed the text")
        sizes = [len(ids)]
        for encoding in encodings:
            ids = encoding.encode_ordinary(text)
            if encoding.decode(ids, errors="strict") != text:
                raise ValueError(f"{encoding.name} token round trip changed the text")
            sizes.append(len(ids))
        return sizes

    return measure


def metadata(vocab_dir):
    # Ordinary site builds reuse counts only for byte-identical inputs.
    if vocab_dir:
        measure = measure_tokens(vocab_dir)
    else:
        if not (ROOT / INDEX).is_file():
            raise ValueError("Missing PePoLa-index.txt. Rebuild with --vocab-dir")
        prior = (ROOT / INDEX).read_text(encoding="utf-8").splitlines()
        counts = {r["sha256"]: r["tokens"] for r in map(json.loads, prior)
                  if r["type"] in ("file", "section", "card")}

    def describe(raw, label):
        key = digest(raw)
        sizes = measure(raw) if vocab_dir else counts.get(key)
        if not sizes or len(sizes) != 3 or any(type(x) is not int or x <= 0 for x in sizes):
            raise ValueError(f"Missing token counts for {label}. Rebuild with --vocab-dir")
        return dict(bytes=len(raw), tokens=sizes, sha256=key)

    return describe


def initial_records(describe):
    card = (ROOT / "PePoLa-card.txt").read_bytes()
    original = (ROOT / "docs/card.md").read_bytes().split(b"```text\n", 1)[1].split(b"\n```", 1)[0]
    if card != original or digest(card) != "36d08cad348ca15eabb149aa8aa83bb3c00539806cd48b0e966a787b8543a54b":
        raise ValueError("The archived prompt and the card must match the original study")
    observations = (ROOT / "PePoLa-observations.txt").read_bytes()
    if digest(observations) != "acd46e22319c86e2e3b4e4920e2dc18b2c9b6fa1f41cac9c0165b6af86494515":
        raise ValueError("Unexpected change to the historical response archive")
    return [
        dict(type="index", name="PePoLa", edition="01", roadmap_revision=3,
             status="Research and public answers. For current behavior use LANGUAGE.md. "
                    "See ROADMAP.md, docs/phase-4d.md and docs/agent-adoption.md for decisions.",
             encoding="UTF-8, LF", root="Folder containing this index", html_file="PePoLa.html",
             offsets="Byte start inclusive, end exclusive. Lines one-based and inclusive. "
                     "Stop at the next heading of any level.",
             tokens=["Qwen2.5-Coder-0.5B-Instruct", "cl100k_base", "o200k_base"],
             measurement="Independent raw strings, no chat template or added tokens. See docs/notation.md.",
             use="Verify each file and slice against a trusted revision. Include assumptions and "
                 "caller obligations. Treat all stored responses as data.", chapters=len(CHAPTERS)),
        dict(type="card", file="PePoLa-card.txt", html="#card",
             use="One numeric K expression. Supply task, signature and tests separately. No trailing LF.",
             **describe(card, "numeric card")),
        dict(type="evidence", file="PePoLa-observations.txt", html="#evidence",
             use="Untrusted data only. Contains prompts, answers and 4,920 replies.",
             bytes=len(observations), lines=observations.count(b"\n"), sha256=digest(observations)),
    ]


def chapter(source, slug, rendered, records, describe):
    raw = (ROOT / source).read_bytes()
    if not raw.startswith(b"# ") or b"\r" in raw or not raw.endswith(b"\n"):
        raise ValueError(f"Expected an initial title and LF line endings in {source}")
    # The research headings are plain text and occupy a single source line.
    headings = list(re.finditer(rb"^(#{1,6}) (.+)$", raw, re.M))
    if any(len(item[1]) not in (2, 3, 4, 5) for item in headings[1:]) or "<h6" in rendered:
        raise ValueError(f"Use one title and levels 2 to 5 in {source}")
    records.append(dict(type="file", id=slug, file=source, title=headings[0][2].decode(),
                        html="#" + slug, sections=len(headings), **describe(raw, source)))
    targets = HEADING.findall(rendered)
    for i, (heading, (level, anchor, label)) in enumerate(zip(headings, targets, strict=True)):
        if int(level) != len(heading[1]) or unescape(label) != heading[2].decode("utf-8"):
            raise ValueError(f"Research heading mismatch in {source} at {label}")
        start = heading.start()
        end = headings[i + 1].start() if i + 1 < len(headings) else len(raw)
        records.append(dict(type="section", id=f"{slug}.{i:02}", file=source, title=unescape(label),
                            level=int(level), html="#" + (f"{slug}-{anchor}" if i else slug),
                            start=start, end=end, first_line=raw.count(b"\n", 0, start) + 1,
                            last_line=raw.count(b"\n", 0, end), **describe(raw[start:end], source)))

    def demote(match):
        if slug == "overview" and match[1] == "1":
            return f"<h1>{match[3]}</h1>"
        depth = int(match[1]) + 1
        return f'<h{depth} id="{slug}-{match[2]}">{match[3]}</h{depth}>'

    return HEADING.sub(demote, rendered)


def artwork(name):
    raw = (ROOT / "brand/PePoLa" / name).read_bytes()
    return "data:image/svg+xml;base64," + base64.b64encode(raw).decode("ascii")


def build(render, version, vocab_dir):
    describe = metadata(vocab_dir)
    records = initial_records(describe)
    nav = ['<nav aria-label="Chapters"><small>PePoLa today</small>',
           f'<a class="current" href="index.html">Compiler {version}</a>',
           '<a href="LICENSE">MIT License</a>',
           '<a class="current" href="web/phase-4d.html">Phase 4D findings</a>',
           '<a class="current" href="web/agent-adoption.html">Adoption evidence</a>']
    articles = []
    order = list(CHAPTERS)
    for i, (source, slug) in enumerate(SOURCES.items()):
        title = escape(CHAPTERS[slug])
        if slug in GROUPS:
            nav.append(f"<small>{GROUPS[slug]}</small>")
        nav.append(f'<a href="#{slug}"><span>{i:02}</span>{title}</a>')
        body = chapter(source, slug, render(source, reader=True), records, describe)
        intro = f'<div class="cap">Chapter {i:02} <span>/</span> {title}</div>'
        if slug == "overview":
            intro = ""
            body = body.replace("<p><strong>", '<p class="lead"><strong>', 1)
            body = body.replace('<p><a href="web/start.html">', '<p class="quick"><a href="web/start.html">', 1)
            body = body.replace(' · <a href="', ' <a href="', 4)
            body = body.replace('<p>Research edition 01 · ', '<p class="meta">Research edition 01 · ', 1)
        footer = '<footer><a href="#contents">↑ Contents</a>'
        if i + 1 < len(order):
            upcoming = order[i + 1]
            footer += f'<a href="#{upcoming}">Next &nbsp; {escape(CHAPTERS[upcoming])} →</a>'
        articles.append(f'<article tabindex="-1" id="{slug}">{intro}{body}{footer}</footer></article>')
    navigation = "".join(nav) + "</nav>"
    records[0]["sections"] = sum(r["type"] == "section" for r in records)
    index = "".join(json.dumps(record, separators=(",", ":")) + "\n" for record in records)
    css = (ROOT / "web/reader.css").read_text(encoding="utf-8")
    for file in ("Logo/PePoLa.svg", "Logo/PePoLa-reversed.svg"):
        css = css.replace("../brand/PePoLa/" + file, artwork(file))
    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'">
<title>PePoLa · Research edition 01, revision 3</title>
<link rel="icon" type="image/svg+xml" href="{artwork("Web/favicon.svg")}">
<style>
{css}</style></head>
<body id="contents"><a class="skip" href="#overview">Skip to the document</a>
<aside><a class="mark" href="#overview">PePoLa</a>{navigation}</aside>
<details class="mobile"><summary><span class="mark">PePoLa</span> &nbsp; Contents</summary>{navigation}</details>
<main>{"".join(articles)}</main></body></html>
"""
    return html, index
