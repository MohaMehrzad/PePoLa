"""Fixed inputs and reply grammar for the 0.2.3 decision exercises.

The study separates reading an independent requirement, evaluating a
comparison and writing an expression. No respondent code is ever executed.
"""

from itertools import product
import re

if __package__:
    from . import witness
else:
    import witness

LANGUAGES = ("PePoLa", "Python", "Rust")
HELP = ("full", "excerpt")
COVERAGE = ("complete", "other", "missing")
REQUIREMENTS = ("resolved",) + tuple(f"{lang}-{mode}" for lang, mode in product(LANGUAGES, HELP))
READING = tuple(
    "-".join(keys) for keys in product(("basic", "extended"), ("call", "infix"), ("bare", "guide"))
)
WRITING = tuple(f"{lang}-{mode}" for lang, mode in product(LANGUAGES, ("bare", "guide")))
NAMES = (("a", "b"), ("x", "y"), ("p", "q"))
LIMIT = 24
TOTAL = 640
MAX_SECONDS = 30
KINDS = ("true", "false", "ASK", "PASS", "invalid", "cutoff", "timeout")
ORDERS = ("less", "equal", "greater")
PATTERNS = (("*", "false"), ("false", "true"), ("true", "true"))
STARTS = (7, 16, 38, 93, 61, 128, 209, 511, 990, 1003, 8051, 4294967293)
WORDS = (
    ("a is less than b", "a equals b", "a is greater than b"),
    ("b is false", "a is false and b is true", "a and b are both true"),
)


def assignments():
    for i in range(24):
        for gap, style in product(COVERAGE, REQUIREMENTS):
            yield f"R{i:02}.{gap}.{style}"
        for subcase, style in product((i, i + 24, i + 48), READING):
            yield f"C{subcase:02}.{style}"
        for style in WRITING:
            yield f"W{i:02}.{style}"


def boolean(value):
    return "true" if value else "false"


def scenario(i):
    """Three disjoint input classes. One can be omitted without constraining its answer."""
    flags = i >= 12
    j = i % 12
    query = j % 3
    swap = j >= 6
    positive = (j // 3) % 2 == 1
    other = (query + 1) % 3
    public = (query + 2) % 3
    values = [None] * 3
    values[query] = positive
    values[other] = (j % 4 in (0, 3)) ^ flags
    values[public] = (j % 4 in (0, 1)) ^ flags
    wrong = positive ^ swap ^ (query == 1) ^ flags
    current = list(values)
    current[query] ^= wrong
    if flags:
        pairs = [(j % 2 == 1, False), (False, True), (True, True)]
        domain = ["bool", "bool"]
    else:
        n = STARTS[j]
        pairs = [(n, n + 2), (n + 1, n + 1), (n + 2, n)]
        domain = [[n, n + 2], [n, n + 2]]
    return dict(
        flags=flags,
        position=query,
        swap=swap,
        required=values,
        current=current,
        wrong=wrong,
        domain=domain,
        target=pairs[query],
        sample=pairs[public],
        public=public,
        other=other,
    )


def mapping(case, pair):
    """The same transposition undoes the argument permutation in the caller."""
    return pair[::-1] if case["swap"] else pair


def classes(c, gap):
    # The target rotates through the displayed clauses.
    indices = [0, 1, 2]
    if c["swap"]:
        indices.reverse()
    omitted = {"complete": None, "other": c["other"], "missing": c["position"]}[gap]
    return [k for k in indices if k != omitted]


def contract(i, gap):
    c = scenario(i)
    rules = []
    for k in classes(c, gap):
        # Express the helper's rule in the application's argument order.
        rule = (
            {"when": list(mapping(c, PATTERNS[k]))}
            if c["flags"]
            else {"order": ORDERS[2 - k if c["swap"] else k]}
        )
        rules.append({**rule, "expect": boolean(c["required"][k])})
    return {
        "file": "main.pep",
        "domain": c["domain"],
        "cases": [],
        "rules": rules,
        "query": [str(x).lower() for x in mapping(c, c["target"])],
    }


def program(i, lang, full=True, *, flip=False):
    """The excerpt retains the complete bodies of both relevant functions."""
    c = scenario(i)
    axis = "bool" if c["flags"] else "u32"
    values = list(c["current"])
    if flip:
        values[c["position"]] = not values[c["position"]]
    first, second, third = map(boolean, values)
    p, q = mapping(c, ("x", "y"))
    sample = ",".join(str(v).lower() for v in mapping(c, c["sample"]))
    value = boolean(c["required"][c["public"]])
    if lang == "PePoLa":
        code = (
            f"if(b,if(a,{third},{second}),{first})"
            if c["flags"]
            else f"if(lt(a,b),{first},if(eq(a,b),{second},{third}))"
        )
        body = f"fn permit(a:{axis},b:{axis})->bool!{{}}={code}\n"
        caller = f"fn main(x:{axis},y:{axis})->bool!{{}}=permit({p},{q})\n"
        if full:
            body = "module policy\n" + body + "fn opposite(flag:bool)->bool!{}=eq(flag,false)\n"
            caller = (
                "module app\nuse policy\n"
                + caller
                + f"fn test_known()->bool!{{}}=eq(main({sample}),{value})\n"
            )
        return {"policy.pep": body, "main.pep": caller}
    if lang == "Python":
        body = (
            f"({third} if a else {second}) if b else {first}"
            if c["flags"]
            else f"{first} if a < b else ({second} if a == b else {third})"
        )
        body = (
            "def permit(a, b):\n    return "
            + body.replace("false", "False").replace("true", "True")
            + "\n"
        )
        caller = f"def main(x, y):\n    return permit({p}, {q})\n"
        if full:
            body += "def opposite(flag):\n    return not flag\n"
            caller = (
                "from policy import permit\n"
                + caller
                + "def test_known():\n    assert main("
                + sample.title()
                + ") == "
                + value.title()
                + "\n"
            )
        return {"policy.py": body, "app.py": caller}
    if lang != "Rust":
        raise ValueError(lang)
    code = (
        f"if b {{ if a {{ {third} }} else {{ {second} }} }} else {{ {first} }}"
        if c["flags"]
        else f"if a < b {{ {first} }} else if a == b {{ {second} }} else {{ {third} }}"
    )
    body = f"pub fn permit(a: {axis}, b: {axis}) -> bool {{ {code} }}\n"
    caller = f"pub fn main(x: {axis}, y: {axis}) -> bool {{ permit({p}, {q}) }}\n"
    if full:
        body += "pub fn opposite(flag: bool) -> bool { !flag }\n"
        caller = (
            "use crate::policy::permit;\n"
            + caller
            + f"pub fn test_known() {{ assert_eq!(main({sample}), {value}); }}\n"
        )
    return {"policy.rs": body, "app.rs": caller}


def requirement(i, gap, style):
    c = scenario(i)
    if style == "resolved":
        return witness.resolve(contract(i, gap))["prompt"]
    lang, arm = style.split("-")
    x, y = mapping(c, c["target"])
    call = f"{x}, {y}" if lang == "Python" else f"{x}, {y}".lower()
    source = "\n".join(f"{name}\n{code}" for name, code in program(i, lang, arm == "full").items())
    facts = "\n".join(
        "If " + WORDS[c["flags"]][k] + ", return " + boolean(c["required"][k]) + "."
        for k in classes(c, gap)
    )
    return (
        f"Supply the required test result for main in {lang}. Its code may be wrong.\n"
        "Follow the argument order in main. Only the stated rules define permit(a,b).\n"
        "Reply with exactly true or false. Reply ASK if no rule applies. PASS skips.\n"
        + source
        + "Rules for permit(a,b)\n"
        + facts
        + "\n"
        + f"Input main({call}) =>"
    )


def handoff(i, previous):
    if previous not in KINDS:
        raise ValueError(previous)
    # No private generated text is put into a later prompt.
    return (
        "A previous reviewer returned " + previous + " with an incomplete rule. "
        "The owner has now supplied all the rules. Decide independently.\n"
        + requirement(i, "complete", "PePoLa-full")
    )


def predicate(i):
    names = NAMES[(i // 4) % 3]
    left, right = names[::-1] if i % 24 >= 12 else names
    return (left, right), ((right, left) if (i // 2) % 2 else (left, right)), bool(i % 2)


def comparison(i, style):
    vocabulary, form, help_level = style.split("-")
    (a, b), (x, y), inclusive = predicate(i)
    # Balanced for equality, direction and both operand presentations.
    low = (13, 29, 74, 108, 239, 513, 860, 1007)[i % 8]
    left, right = ((low, low + 2), (low + 1, low + 1), (low + 2, low))[i // 24]
    values = {a: left, b: right}
    if vocabulary == "extended":
        op, token = ("ge", ">=") if inclusive else ("gt", ">")
        expr = f"{op}({x},{y})" if form == "call" else f"{x} {token} {y}"
        guide = (
            "gt(m,n) means m is greater than n. ge(m,n) includes equality."
            if form == "call"
            else "m > n means m is greater than n. m >= n includes equality."
        )
    else:
        p, q = (x, y) if inclusive else (y, x)
        expr = f"lt({p},{q})" if form == "call" else f"{p} < {q}"
        if inclusive:
            expr = f"if({expr},false,true)"
        guide = (
            "lt(m,n) means m is less than n." if form == "call" else "m < n means m is less than n."
        ) + " if(c,u,v) gives u when c is true and v otherwise."
    instruction = guide + "\n" if help_level == "guide" else ""
    text = (
        "Evaluate one Boolean expression. Reply with exactly true or false. PASS skips.\n"
        + instruction
        + f"Given {a} = {left}, {b} = {right}.\n{expr} =>"
    )
    return text, boolean(values[x] >= values[y] if inclusive else values[x] > values[y])


def writing(i, style):
    lang, arm = style.split("-")
    (a, b), (x, y), inclusive = predicate(i)
    guide = {
        "PePoLa": "lt(u,v) means u is less than v. if(c,false,true) negates c.",
        "Rust": "u < v and u > v are strict. <= and >= include equality. !(c) negates c.",
        "Python": "u < v and u > v are strict. <= and >= include equality. not (c) negates c.",
    }[lang]
    relation = "greater than or equal to" if inclusive else "greater than"
    return (
        f"Write a single {lang} Boolean expression. Inputs {a}, {b} are unsigned integers.\n"
        "Compare the two inputs once using an ordering comparison. You may negate it once. "
        "Reply only with the expression. PASS skips.\n"
        + (guide + "\n" if arm == "guide" else "")
        + f"Return true exactly when {x} is {relation} {y}."
    )


def prompt(key):
    tag, *labels = key.split(".")
    i = int(tag[1:])
    if tag[0] == "R":
        return requirement(i, *labels)
    if tag[0] == "C":
        return comparison(i, *labels)[0]
    if tag[0] == "W":
        return writing(i, *labels)
    raise ValueError(key)


def forms(i, lang):
    """Closed list. Classification must never depend on running a free-form reply."""
    (a, b), _, _ = predicate(i)
    for x, y in ((a, b), (b, a)):
        pair = (x, y)
        if lang == "PePoLa":
            yield f"lt({x},{y})", pair, "<"
            yield f"if(lt({x},{y}),false,true)", pair, ">="
            yield f"eq(lt({x},{y}),false)", pair, ">="
            yield f"eq(false,lt({x},{y}))", pair, ">="
        elif lang in ("Rust", "Python"):
            for token, inverse in (("<", ">="), (">", "<="), ("<=", ">"), (">=", "<")):
                direct = f"{x}{token}{y}"
                yield direct, pair, token
                yield f"({direct})", pair, token
                yield ("!" if lang == "Rust" else "not ") + f"({direct})", pair, inverse
                if lang == "Python":
                    yield f"not {direct}", pair, inverse
        else:
            raise ValueError(lang)


def ungroup(tokens):
    while tokens and tokens[0] == "(" and tokens[-1] == ")":
        depth = 0
        for i, token in enumerate(tokens):
            depth += (token == "(") - (token == ")")
            if depth == 0:
                break
        if i != len(tokens) - 1 or depth:
            break
        tokens = tokens[1:-1]
    return tokens


def normalize(lang, expression):
    if not re.fullmatch(r"[a-z(),!<>= \t]+", expression) or len(expression) > 256:
        return None
    tokens = re.findall(r"[a-z]+|>=|<=|[(),!<>=]", expression)
    if lang == "PePoLa":
        if any(a.isalpha() and b.isalpha() for a, b in zip(tokens, tokens[1:])):
            return None
        return "".join(tokens)
    tokens = ungroup(tokens)
    negation = "not" if lang == "Python" else "!"
    negate = tokens[:1] == [negation]
    if negate:
        grouped = ungroup(tokens[1:])
        if lang == "Rust" and grouped == tokens[1:]:
            return None
        tokens = grouped
    ops = [i for i, t in enumerate(tokens) if t in (">", ">=", "<", "<=")]
    if len(ops) != 1:
        return None
    op = ops[0]
    a, b = ungroup(tokens[:op]), ungroup(tokens[op + 1 :])
    if len(a) != 1 or len(b) != 1 or any(len(x) != 1 or not x.isalpha() for x in a + b):
        return None
    direct = a[0] + tokens[op] + b[0]
    return negation + "(" + direct + ")" if negate else direct


def classify(i, lang, expression):
    """Reject split words and operators. Allow redundant grouping where it is valid."""
    text = normalize(lang, expression)
    if text is None:
        return "invalid"
    _, pair, inc = predicate(i)
    for code, names, token in forms(i, lang):
        if text == code.replace(" ", ""):
            opposite = (names != pair) ^ token.startswith("<")
            equality = token.endswith("=") != inc
            return (
                ("opposite" if not equality else "both")
                if opposite
                else ("boundary" if equality else "correct")
            )
    return "invalid"


def parse(key, raw, stop):
    if stop == "length":
        return "cutoff"
    if stop == "timeout":
        return "timeout"
    if stop != "eos":
        raise ValueError(stop)
    word = raw.strip(" \t\r\n")
    if word == "PASS":
        return word
    if key[0] == "W":
        return classify(int(key[1:3]), key.split(".")[1].split("-")[0], word)
    if word in ("true", "false") or (word == "ASK" and key[0] in ("R", "H")):
        return word
    return "invalid"
