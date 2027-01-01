"""Phase 5 agent-tooling, ownership-selection, and resource conservation tests."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import diagnose
import edits
import fill


def verify_ledger(lines, *, expect_reclaimed=True, expect_recovery=0, expect_abort=False):
    live = {}
    seen = set()
    released = {}
    recovery = []
    aborted = False
    for raw in lines:
        if not raw.strip():
            continue
        ev = json.loads(raw)
        kind = ev["event"]
        if kind == "buf_alloc":
            ident = ev["id"]
            assert ident not in seen
            seen.add(ident)
            live[ident] = "buf"
        elif kind == "buf_free":
            ident = ev["id"]
            assert live.pop(ident) == "buf"
            released[ident] = released.get(ident, 0) + 1
            assert released[ident] == 1
        elif kind == "file_open":
            ident = ev["id"]
            assert ident not in seen
            seen.add(ident)
            live[ident] = "file"
        elif kind in ("file_close", "file_close_fail"):
            assert not aborted, "managed close must never occur after abort"
            ident = ev["id"]
            assert live.pop(ident) == "file"
            released[ident] = released.get(ident, 0) + 1
            assert released[ident] == 1
        elif kind == "file_close_uncertain":
            ident = ev["id"]
            assert live.pop(ident) == "file"
        elif kind == "recovery_transfer":
            recovery.append(ev["id"])
        elif kind == "abort_halt":
            aborted = True
        elif kind == "supervisor_reclaim":
            assert aborted
            ident = ev["id"]
            assert live.pop(ident) == ev["kind"]
            released[ident] = released.get(ident, 0) + 1
            assert released[ident] == 1
    assert aborted is expect_abort
    assert len(recovery) == expect_recovery
    assert not live, f"leaked identities: {live}"
    if expect_reclaimed:
        assert not recovery and not aborted
    for ident in seen:
        assert released.get(ident, 0) + int(ident in recovery) == 1


class ResourcePhase5Tests(unittest.TestCase):
    def setUp(self):
        self.tool = Path(os.environ.get("PEPOLA_TEST_TOOL", edits.TOOL))
        self.tmp = tempfile.TemporaryDirectory(prefix="pepola-p5-py-")
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, content):
        path = self.root / name
        path.write_text(content, encoding="utf-8")
        return path

    def test_caller_review_distinguishes_invalid_reuse_from_valid_move_transfer(self):
        self.write(
            "bufs.pep",
            "module bufs\n"
            "fn count_after_push(n:u32)->u32!{alloc}="
            "res(buf_new(4),b,let(ok1,edit(b,v,buf_push(v,u8(7))),move(b,b2,borrow(b2,r,add(buf_len(r),0)))),e,0)\n"
            "fn test_zero()->bool!{alloc}=eq(count_after_push(0),1)\n",
        )
        self.write(
            "app.pep",
            "module app\n"
            "use bufs\n"
            "fn main(n:u32)->u32!{alloc}=count_after_push(n)\n"
            "fn test_app()->bool!{alloc}=eq(main(0),1)\n",
        )
        request = {
            "file": "bufs.pep",
            "entry": "count_after_push",
            "path": [2, 2, 2],
            "scope": "all",
            "roots": [
                {
                    "file": "app.pep",
                    "cases": [
                        {"args": ["0"], "expect": "1"},
                        {"args": ["3"], "expect": "4"},
                    ],
                }
            ],
        }
        inspected = edits.review(self.root, request, self.tool, native=True)
        self.assertIn("base", inspected)
        self.assertEqual(inspected["slot"]["effects"], ["alloc"])
        self.assertEqual(inspected["slot"]["bindings"]["b"]["access"], "moved")
        self.assertEqual(inspected["slot"]["bindings"]["b2"]["access"], "owner")
        prompt = fill.prompt_for(inspected["slot"], "Return length plus n.")
        self.assertIn("b:byte_buf access moved.", prompt)
        self.assertIn("b2:byte_buf access owner.", prompt)

        compare = edits.review(
            self.root,
            {
                **request,
                "base": inspected["base"],
                "before": inspected["slot"]["before"],
                "candidates": [
                    "borrow(b,r,add(buf_len(r),n))",
                    "borrow(b2,r,add(buf_len(r),n))",
                    "if(cancelled(),0,1)",
                ],
            },
            self.tool,
            full=True,
            native=True,
        )
        self.assertEqual(compare["decision"], "propose")
        self.assertEqual(compare["choice"], 1)
        self.assertEqual(compare["reports"]["0"]["status"], "invalid")
        self.assertEqual(compare["reports"]["0"]["error"]["code"], "R001")
        self.assertEqual(compare["reports"]["1"]["status"], "samples_passed")
        self.assertEqual(compare["reports"]["2"]["status"], "invalid")
        self.assertEqual(compare["reports"]["2"]["error"]["code"], "E001")

    def test_sum4_real_file_double_failure_and_abort_conservation(self):
        src = self.write(
            "sum4.pep",
            "module sum4\n"
            "fn main(slot:u32)->result(u32,io_failure)!{alloc,io}="
            "using_file(slot,f,res(buf_new(4),b,res(edit(b,v,file_read(f,v,4)),n,"
            "ok(borrow(b,r,add(add(opt(buf_at(r,0),0,x0,widen(x0)),opt(buf_at(r,1),0,x1,widen(x1))),"
            "add(opt(buf_at(r,2),0,x2,widen(x2)),opt(buf_at(r,3),0,x3,widen(x3)))))),e2,err(e2)),e1,err(e1)))\n",
        )
        data = self.root / "five.bin"
        data.write_bytes(bytes([1, 2, 3, 4, 5]))
        empty = self.root / "empty.bin"
        empty.write_bytes(b"")
        dbl = self.write(
            "double.fix",
            "slot=0\nbytes_hex=01020304\nread_error=read_failed\nclose_error=close_failed\n",
        )
        ok_fix = self.write("ok.fix", "slot=0\nbytes_hex=0102030405\n")

        exe = self.root / ("sum4" + (".exe" if os.name == "nt" else ""))
        built = subprocess.run(
            [str(self.tool), "build", str(src), "-o", str(exe), "--json"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertTrue(json.loads(built.stdout)["ok"])

        cases = [
            (["--read-file", f"0={data}", "0"], 0, "ok(10)", True, 0, False),
            (["--read-file", f"0={empty}", "0"], 0, "ok(0)", True, 0, False),
            (
                ["--io-fixture", str(dbl), "0"],
                0,
                "err(io_failure(io_error(read_failed),some(io_error(close_failed)),0))",
                True,
                0,
                False,
            ),
            (["--fuel", "10", "--io-fixture", str(ok_fix), "0"], 4, "L001", False, 0, True),
        ]
        for extra, code, expected, reclaimed, rec, aborted in cases:
            interp = subprocess.run(
                [str(self.tool), "run", str(src), "--json", "--resource-trace", *extra],
                capture_output=True,
                text=True,
            )
            native = subprocess.run(
                [str(exe), "--json", "--resource-trace", *extra],
                capture_output=True,
                text=True,
            )
            self.assertEqual(interp.returncode, code, interp.stdout + interp.stderr)
            self.assertEqual(native.returncode, code, native.stdout + native.stderr)
            i_json = json.loads(interp.stdout)
            n_json = json.loads(native.stdout)
            key = "value" if code == 0 else "code"
            self.assertEqual(i_json[key], expected)
            self.assertEqual(n_json[key], expected)
            self.assertEqual(i_json["steps"], n_json["steps"])
            if aborted:
                self.assertTrue(i_json["aborted"] and n_json["aborted"])
                self.assertEqual(i_json["aborted_identities"], [1, 2])
                self.assertEqual(n_json["aborted_identities"], [1, 2])
            i_lines = [ln for ln in interp.stderr.splitlines() if ln.strip()]
            n_lines = [ln for ln in native.stderr.splitlines() if ln.strip()]
            self.assertEqual(i_lines, n_lines)
            verify_ledger(
                i_lines,
                expect_reclaimed=reclaimed,
                expect_recovery=rec,
                expect_abort=aborted,
            )

    def test_diagnose_and_caller_review_on_using_file_and_owned_parameters(self):
        # QA-1: using_file --trace satisfies protocol.py entered==steps in diagnose & edits.review
        self.write(
            "io_help.pep",
            "module io_help\n"
            "fn open_zero(n:u32)->result(u32,io_failure)!{io}=using_file(n,f,ok(1))\n"
            "fn test_denied()->bool!{io}=eq(open_zero(0),err(io_failure(io_error(open_denied),none,0)))\n",
        )
        self.write(
            "io_app.pep",
            "module io_app\n"
            "use io_help\n"
            "fn main(n:u32)->result(u32,io_failure)!{io}=open_zero(n)\n"
            "fn test_app()->bool!{io}=eq(main(0),err(io_failure(io_error(open_denied),none,0)))\n",
        )
        diag = diagnose.diagnose(
            self.root,
            {
                "file": "io_app.pep",
                "cases": [
                    {
                        "args": ["0"],
                        "expect": "err(io_failure(io_error(open_denied),none,0))",
                    }
                ],
            },
            self.tool,
        )
        self.assertEqual(diag["status"], "samples_passed")
        req = {
            "file": "io_help.pep",
            "entry": "open_zero",
            "path": [0],
            "roots": [
                {
                    "file": "io_app.pep",
                    "cases": [
                        {
                            "args": ["0"],
                            "expect": "err(io_failure(io_error(open_denied),none,0))",
                        }
                    ],
                }
            ],
        }
        slot = edits.review(self.root, req, self.tool, native=True)
        self.assertEqual(slot["slot"]["effects"], ["io"])
        keep = edits.review(
            self.root,
            {**req, "base": slot["base"], "before": slot["slot"]["before"], "candidates": ["n"]},
            self.tool,
            native=True,
        )
        self.assertEqual(keep["decision"], "keep")

        # QA-7: caller with owned parameter keeps exact parameter list in inspect & edits.review
        self.write(
            "own_app.pep",
            "module own_app\n"
            "fn main(b:option(byte_buf),n:u32)->u32!{}=opt(move_out(b),add(n,1),x,n)\n"
            "fn test_none()->bool!{}=eq(main(none,4),5)\n",
        )
        own_req = {
            "file": "own_app.pep",
            "entry": "main",
            "path": [1],
            "roots": [{"file": "own_app.pep", "cases": [{"args": ["none", "4"], "expect": "5"}]}],
        }
        own_slot = edits.review(self.root, own_req, self.tool, native=True)
        self.assertEqual(own_slot["slot"]["input_order"], ["b", "n"])
        self.assertEqual(own_slot["slot"]["bindings"]["b"]["access"], "moved")
        own_keep = edits.review(
            self.root,
            {
                **own_req,
                "base": own_slot["base"],
                "before": own_slot["slot"]["before"],
                "candidates": ["add(n,1)"],
            },
            self.tool,
            native=True,
        )
        self.assertEqual(own_keep["decision"], "keep")


if __name__ == "__main__":
    unittest.main()
