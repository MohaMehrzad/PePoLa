"""Generate the single-file playground from checked-in PePoLa programs."""
from html import escape

EXAMPLES = (
    ("previous", "42", "Try 0 to see what happens when the input has no predecessor."),
    ("ticks", "5 2 8 100", "Change the last input to 40. Trace the steps to see where motion stops."),
    ("transfer", "100 20 35", "Increase the amount to 101 to try a transfer that exceeds the balance."),
    ("message", '"世界"', "Try a quoted name or emoji. Compare the byte and character counts."),
    ("buffer", "1 7", "Replace the second element, then sum the list. Try 3 as the first input."),
    ("counter", "-2 4", "Add the signed change, then increment the counter once more."),
    ("core", "", "No arguments needed. Run the tests to exercise the zero divisor case."),
)


def render(root, version):
    examples = []
    for name, values, hint in EXAMPLES:
        source = (root / f"examples/{name}.pep").read_text(encoding="utf-8")
        examples.append((name, escape(values), escape(hint), escape(source)))
        if name == "buffer":
            if source.count("write(v,i,n)") != 1:
                raise ValueError("Review the buffer counterexample")
            candidate = source.replace("write(v,i,n)", "write(v,i,38)")
            examples.append(("buffer-38", escape(values),
                             "The starting edit writes 38 at any valid index. Run with 1 7 and compare "
                             "the result to 11. Add the missing test, then replace 38 with n in write(v,i,38).", escape(candidate)))
    choices = "".join(
        f'<option value="{name}" data-values="{values}" data-hint="{hint}" '
        f'data-source="{source}">{name}.pep</option>'
        for name, values, hint, source in examples
    )
    _, values, hint, source = examples[0]
    return f"""<main class="wrap play" id="main" data-version="{version}">
<div class="play-intro">
<div><h1>Try PePoLa</h1>
<p>Edit a program, run its tests or step through an expression. Your code stays in this tab.</p></div>
<a href="language.html">Language manual →</a>
</div>
<div class="workbench">
<section class="editor" aria-label="Program">
<div class="tools"><label for="example"><img src="../brand/PePoLa/Editor/pep-small.svg" alt="" width="22" height="22">Example</label>
<select id="example" disabled>{choices}</select>
<button id="reset" disabled>Reset</button></div>
<label for="source" class="visually-hidden">PePoLa source</label>
<textarea id="source" rows="9" spellcheck="false" autocomplete="off" autocapitalize="off" autocorrect="off">{source}</textarea>
<div class="inputs"><label for="values">Inputs</label>
<input id="values" value="{values}" type="text" aria-describedby="hint" autocomplete="off" spellcheck="false" autocapitalize="off" autocorrect="off">
</div>
<p id="hint">{hint}</p>
<div class="commands">
<button data-action="run" aria-keyshortcuts="Control+Enter Meta+Enter" disabled><svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path fill="currentColor" d="M3 1l11 7-11 7z"/></svg>Run</button>
<button data-action="check" disabled>Check</button>
<button data-action="test" disabled>Test</button>
<button data-action="trace" disabled>Trace</button>
</div>
</section>
<section class="result" aria-label="Compiler output">
<div class="tools"><h2>Output</h2><span id="state">v{version}</span></div>
<div class="response">
<div role="status" aria-atomic="true">
<samp id="value"></samp><p id="detail">The interactive editor requires JavaScript and the WebAssembly build. You can also use the desktop CLI.</p>
</div>
<ul id="tests" hidden></ul>
<button id="witness" hidden>Add test for main(1,7) = 11</button>
<button id="repair" hidden>Use n instead of 38 and retest</button>
<button id="error-location" hidden>Show error in source</button>
<div id="trace" hidden>
<div class="stepper"><button id="back" aria-label="Previous event">←</button>
<label for="position" id="count"></label>
<button id="next" aria-label="Next event">→</button></div>
<input type="range" id="position" min="1" value="1">
<p id="event" aria-live="polite"></p><pre id="expression"></pre>
<button id="locate" hidden>Show event in source</button>
</div>
<details id="record" hidden><summary>Compiler JSON</summary>
<pre id="json" tabindex="0"></pre></details>
</div></section></div>
<div class="play-notes">
<p>Use <kbd>Ctrl</kbd> or <kbd>⌘</kbd> + <kbd>Enter</kbd> to run. Separate inputs with spaces. Keep double quotes around text. Switching examples keeps edits until you leave the page.</p>
<p>Works with one file and built-in modules. Run and Test allow 100,000 expression entries. Trace allows 512. For local dependencies and native builds, <a href="start.html">use the CLI</a>.</p>
<p><a href="website.html#run-the-playground-locally">How the browser build works</a></p>
</div>
<script defer src="play.js"></script>
</main>"""
