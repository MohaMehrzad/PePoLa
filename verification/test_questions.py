"""Check the 0.2.3 pilot design without access to a respondent or private submissions."""

from collections import Counter
import itertools
import re
import unittest

import edits
import questions as q
import witness


class QuestionTests(unittest.TestCase):
    def test_no_repeated_prompts(self):
        keys = list(q.assignments())
        self.assertEqual(len(keys), 1224)
        self.assertEqual(len({q.prompt(key) for key in keys}), 1224)
        for i in range(24):
            with self.assertRaises(ValueError):
                q.handoff(i, "unfiltered text")
            self.assertIn(q.requirement(i, "complete", "PePoLa-full"), q.handoff(i, "ASK"))

    def test_caller_requirements_match_both_orders(self):
        counts = Counter()
        for i in range(24):
            case = q.scenario(i)
            complete = q.contract(i, "complete")
            output = witness.resolve(complete)
            wanted = case["required"][case["position"]]
            counts[case["flags"], case["wrong"], wanted] += 1
            self.assertEqual(output["case"]["expect"], q.boolean(wanted))
            for row in output["root"]["cases"]:
                a, b = ((item == "true" if case["flags"] else int(item)) for item in row["args"])
                if case["swap"]:
                    a, b = b, a
                if case["flags"]:
                    klass = 0 if not b else int(a) + 1
                else:
                    klass = 0 if a < b else 1 if a == b else 2
                self.assertEqual(row["expect"], q.boolean(case["required"][klass]))
            for lang, scope in itertools.product(q.LANGUAGES, q.HELP):
                text = q.requirement(i, "complete", f"{lang}-{scope}")
                pair = ", ".join(complete["query"])
                if lang == "Python":
                    pair = pair.title()
                self.assertIn(f"Input main({pair})", text)
            original = q.program(i, "PePoLa")
            changed = q.program(i, "PePoLa", flip=True)
            self.assertEqual(original["main.pep"], changed["main.pep"])
            self.assertNotEqual(original["policy.pep"], changed["policy.pep"])
        self.assertEqual(list(counts.values()), [3] * 8)

    def test_missing_rules_really_do_admit_both_answers(self):
        for i in range(24):
            case = q.scenario(i)
            full = q.contract(i, "complete")
            missing = q.contract(i, "missing")
            other = q.contract(i, "other")
            self.assertEqual(len(missing["rules"]), len(other["rules"]))
            self.assertEqual(witness.resolve(other)["case"], witness.resolve(full)["case"])
            self.assertEqual(witness.resolve(missing)["decision"], "needs_rule")
            (rule,) = [r for r in full["rules"] if r not in missing["rules"]]
            for value in ("true", "false"):
                final = dict(missing, rules=missing["rules"] + [dict(rule, expect=value)])
                result = witness.resolve(final)
                self.assertEqual(result["case"]["expect"], value)
                sample = [str(a).lower() for a in q.mapping(case, case["sample"])]
                (given,) = [r for r in result["root"]["cases"] if r["args"] == sample]
                self.assertEqual(given["expect"], q.boolean(case["required"][case["public"]]))

    def test_name_direction_strictness_and_literal_balance(self):
        for style in q.READING:
            counts = Counter()
            for i in range(72):
                text, expected = q.comparison(i, style)
                given, expr = text.splitlines()[-2:]
                values = dict(
                    (name, int(number)) for name, number in re.findall(r"(\w+) = (\d+)", given)
                )
                (a, b), (x, y), inclusive = q.predicate(i)
                self.assertEqual(list(values), [a, b])
                self.assertEqual(
                    expected,
                    q.boolean(values[x] > values[y] or (inclusive and values[x] == values[y])),
                )
                self.assertTrue(expr.endswith(" =>"))
                counts[(a, b), (x, y), inclusive, expected] += 1
            self.assertEqual(len(counts), 48)
            for (_, _, inclusive, value), count in counts.items():
                self.assertEqual(count, 2 if (value == "true") == inclusive else 1)

    def test_answer_grammar_and_no_execution(self):
        for i, lang in itertools.product(range(24), q.LANGUAGES):
            seen = set()
            for code, (a, b), op in q.forms(i, lang):
                _, (x, y), inclusive = q.predicate(i)
                correct_order = ((x, y) == (a, b)) == (op in (">", ">="))
                correct_tie = (op in ("<=", ">=")) == inclusive
                want = {
                    (True, True): "correct",
                    (True, False): "boundary",
                    (False, True): "opposite",
                    (False, False): "both",
                }[correct_order, correct_tie]
                self.assertEqual(q.classify(i, lang, code), want)
                seen.add(want)
            self.assertEqual(len(seen), 4)
        for lang, example in (
            ("Rust", "(!(a < b))"),
            ("Python", "not\ta < b"),
            ("Python", "(a) > (b)"),
        ):
            self.assertNotEqual(q.classify(0, lang, example), "invalid")
        for lang, example in (
            ("Rust", "!(a)<b"),
            ("Rust", "a > = b"),
            ("Python", "nota < b"),
            ("Python", "a>b\nprint()"),
            ("PePoLa", "l t(b,a)"),
            ("PePoLa", "gt(a,b)"),
        ):
            self.assertEqual(q.classify(0, lang, example), "invalid")
        for stop, label in (("length", "cutoff"), ("timeout", "timeout")):
            self.assertEqual(q.parse("R01.missing.resolved", "ASK", stop), label)
        self.assertEqual(q.parse("R02.other.resolved", "true\nfalse", "eos"), "invalid")
        self.assertEqual(q.parse("R02.other.resolved", "True", "eos"), "invalid")
        self.assertEqual(q.parse("C00.basic-call-bare", "ASK", "eos"), "invalid")
        with self.assertRaises(edits.Invalid):
            witness.resolve(dict(q.contract(1, "complete"), reply="true"))


if __name__ == "__main__":
    unittest.main()
