"""Build and independently check the Stage 0 rehearsal, outside the installed kit.

The frozen compiler emits a named translation unit. r6_bridge.c calls its
r6_entry with three words and drains the live packet before teardown. Only
the compiled rehearsal and the wire formatter travel into the host. This
file and its expected bytes must stay in the independent test runner.

The 140-byte directory is read first. The worker requests at most 64 KiB
per read and stops after the first byte of module 8 before reading the rest.
IDs 8 and 9 exercise the same six-byte symbol at [14, 20) in two modules.
Rows 0 to 31 use R3's 20-byte name layout. Row 32 is staged for two words,
cleared, reinserted at generation 2 and checked against the old generation.
The source stays live while each LF commits an R3 28-byte literal node. Its
unused first-child offset holds the literal value. A second traversal checks
the total and last position before any C is sent. The diagnostic probe is a
small checksum of source bytes only. It never authorizes cache reuse.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

HERE = Path(__file__).resolve().parent
INPUTS = ("r6_program.pep", "r3_tables.pep", "r6_bridge.c")
ENTRY = "r6_entry"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build(
    compiler: Path,
    cc: Path,
    output: Path,
    *,
    run=subprocess.run,
    cflags=(),
) -> dict:
    """Build in a private directory, publishing only after all checks pass."""
    output = Path(output).absolute()
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    compiler, cc = Path(compiler).absolute(), Path(cc).absolute()
    tools = {str(path): _sha(path.read_bytes()) for path in (compiler, cc)}
    inputs = {name: (HERE / name).read_bytes() for name in INPUTS}
    records = []

    def invoke(tool, *args):
        cmd = [str(tool), *map(str, args)]
        if _sha(tool.read_bytes()) != tools[str(tool)]:
            raise RuntimeError(f"changed build tool {tool}")
        proc = run(cmd, capture_output=True, timeout=180)
        records.append({
            "cmd": cmd, "sha256": tools[str(tool)], "cwd": os.getcwd(),
            "exit": proc.returncode, "stdout_sha256": _sha(proc.stdout),
            "stderr_sha256": _sha(proc.stderr),
        })
        if proc.returncode:
            raise subprocess.CalledProcessError(
                proc.returncode, cmd, output=proc.stdout, stderr=proc.stderr
            )
        if _sha(tool.read_bytes()) != tools[str(tool)]:
            raise RuntimeError(f"changed build tool {tool}")
        return proc.stdout

    with tempfile.TemporaryDirectory(prefix="r6-build-", dir=output.parent) as tmp:
        root = Path(tmp)
        for name, data in inputs.items():
            (root / name).write_bytes(data)
        pep = root / "r6_program.pep"
        entry = [pep, "--entry", ENTRY]
        checked = json.loads(invoke(compiler, "check", *entry, "--native", "--json"))
        raw = invoke(compiler, "emit-c", *entry)
        wrapped = json.loads(invoke(compiler, "emit-c", *entry, "--json"))
        if not (
            checked.get("ok") is True and wrapped.get("ok") is True
            and checked["source_id"] == wrapped["source_id"]
            and checked["native"]["symbol"] == ENTRY
            and checked["native"]["c_bytes"] == len(raw)
            and wrapped["source"].encode("utf-8") == raw
        ):
            raise RuntimeError("R6 native preflight and C emission disagree")
        (root / "r6_generated.c").write_bytes(raw)
        stage = root / ("worker.exe" if os.name == "nt" else "worker")
        libs = ["-lshell32"] if os.name == "nt" else ["-lm"] if sys.platform == "linux" else []
        invoke(cc, *cflags, "-std=c11", "-ffp-contract=off", "-O2",
               root / "r6_bridge.c", "-o", stage, *libs)
        if not stage.is_file() or not 0 < stage.stat().st_size <= 8388608:
            raise RuntimeError("R6 rehearsal image missing or larger than 8 MiB")
        for name, data in inputs.items():
            if (root / name).read_bytes() != data or (HERE / name).read_bytes() != data:
                raise RuntimeError(f"changed R6 build input {name}")
        if (root / "r6_generated.c").read_bytes() != raw:
            raise RuntimeError("changed R6 translation unit")
        digest = _sha(stage.read_bytes())
        os.link(stage, output)
    return {
        "entry": ENTRY, "source_id": checked["source_id"],
        "inputs": {name: _sha(data) for name, data in inputs.items()},
        "compiler_sha256": tools[str(compiler)], "cc_sha256": tools[str(cc)],
        "c_bytes": len(raw), "c_sha256": _sha(raw),
        "image_bytes": output.stat().st_size, "sha256": digest, "commands": records,
    }


def source_probe(data: bytes) -> int:
    """Independent R3 hash_step fold, used to check all body bytes."""
    value = 0
    for byte in data:
        value = (value % 65521) * 257 + byte + 1
    return value


_K = b"""#include "pepola.h"
uint32_t pepola_run(const pp_value *args,uint32_t argc,uint32_t fuel,pp_result *out){
(void)args;
if(!out)return PP_INVALID;
*out=(pp_result){0};
if(argc)return out->status=PP_INVALID;
if(fuel<COUNT){out->steps=fuel;return out->status=PP_EXHAUSTED;}
out->steps=COUNT;
out->value.n=SUM;
return PP_OK;
}
"""

_NAMED = b"""#define PP_HAS_RESOURCES 1
#define PP_CELLS 1
#define PP_TEXT_MAX 255
#define PP_META ""
#include "module.c"
static const descriptor types[]={{PPM_BUF,1,0,0,"buf"}};
static const word refs[]={0};
#include "resources.c"
int main(void){
#ifdef _WIN32
if(_setmode(_fileno(stdout),_O_BINARY)==-1)return 5;
#endif
static state s;
word b,err;
pp_res_init(&s);
if(!pp_buf_new(&s,COUNT,&b,&err))return 5;
word n=SUM;
if(!pp_buf_push(&s,b,n%256))return 5;
word v[2];pp_buf_at(&s,b,0,v);
pp_release_value(&s,0,&b);
pp_supervisor_teardown(&s);
if(s.res.live_bytes||!v[0])return 5;
return (printf("%" PRIu32 "\\n",n-n%256+v[1])<0||fflush(stdout))?5:0;
}
"""


def expected_c(
    sources: Sequence[bytes],
    values: Sequence[int],
    mode: int,
    pad: int,
    offset: int = 0,
) -> bytes:
    """A byte oracle for valid snapshots. The host never supplies this to the worker."""
    if mode not in (1, 2) or not 0 <= pad <= 8388608:
        raise ValueError("invalid R6 output request")
    if (not 1 <= len(values) <= 64
            or any(type(v) is not int or not 0 <= v <= 0xFFFFFFFF for v in values)
            or sum(values) > 0xFFFFFFFF):
        raise ValueError("invalid R6 operands")
    last = offset + sum(len(str(n)) + 1 for n in values[:-1])
    width = len(str(values[-1]))
    if offset < 0 or last + width + 1 > 0xFFFFFFFF:
        raise ValueError("invalid R6 position")
    header = (
        f"#define COUNT {len(values)}u\n"
        f"#define LAST_OFFSET {last}u\n"
        f"#define LAST_WIDTH {width}u\n"
        f"#define SOURCE_PROBE {source_probe(b''.join(sources))}u\n"
        f"#define SUM {sum(values)}u\n"
    ).encode("ascii")
    result = header + (_K if mode == 1 else _NAMED)
    if len(result) + pad > 8388608:
        raise ValueError("generated C exceeds the 8 MiB limit")
    return result + b" " * pad
