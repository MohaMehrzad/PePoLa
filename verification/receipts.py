"""Cross-check saved observations. Checking a file never counts as new hardware execution."""

from collections import Counter
import re

from chips import ARM, INTEL, require, sha
from evidence import VERSION, read_regular, same, strict_json
import iteration
from kit_checks import build_results
from pc_suite import compare

REQUIRED = frozenset(
    """
    agents allocations chips compiler corrective hardening host incremental iteration kits launcher
    norms paired-022 powershell-transport storage stress values windows-control windows-kit
    windows-tests windows-values windows-norms windows-repeat
""".split()
)


def digest(value):
    return type(value) is str and re.fullmatch("[0-9a-f]{64}", value) is not None


def checked_receipts(directory):
    paths = {f.stem: f for f in directory.glob("*.json")}
    require(paths.keys() == REQUIRED, "missing or unexpected verification receipts")
    raw = {key: read_regular(path, 4 * 1024 * 1024) for key, path in paths.items()}
    records = {key: strict_json(content) for key, content in raw.items()}
    chips = records["chips"]
    for key, record in records.items():
        require(record["tool_version"] == VERSION, f"receipt version: {key}")
        target = (
            INTEL
            if key in ("windows-kit", "windows-control", "windows-tests", "windows-norms", "windows-repeat")
            else ARM
        )
        value = record["compiler_sha256"]
        if key == "hardening":
            value = value[VERSION]
        require(
            digest(value) and value == chips[target]["compiler_sha256"], f"compiler digest: {key}"
        )
    require(compare(chips, chips[INTEL])["matched"] == 102, "archived PC results")
    check_repeat(chips, records["windows-repeat"])
    check_harnesses(records)
    check_kits(records, sha(raw["windows-kit"]))
    check_values(records)
    check_regressions(records)
    check_timings(records)
    return len(records)


OBSERVATION_FIELDS = ("index", "binary", "exit", "result")


def observations(runs):
    require(
        isinstance(runs, list)
        and all(
            isinstance(row, dict) and set(OBSERVATION_FIELDS) <= row.keys() for row in runs
        ),
        "invalid observation rows",
    )
    return [{field: row[field] for field in OBSERVATION_FIELDS} for row in runs]


def check_repeat(chips, report):
    first = chips[INTEL]
    require(compare(chips, first)["matched"] == 102, "archived PC results")
    require(compare(chips, report)["matched"] == 102, "repeated PC results")
    require(
        all(first[field] == report[field] for field in ("processor", "os", "powershell"))
        and not same(observations(first["runs"]), observations(report["runs"])),
        "expected a separate observation from the same PC",
    )


def check_harnesses(records):
    compiler = records["compiler"]
    compiled = compiler["release"]
    windows = records["windows-tests"]
    chip = records["chips"][INTEL]
    require(
        compiler["version"] == VERSION
        and same(compiler["debug"], compiled)
        and compiled["passed"] == 72
        and windows["passed"] == 68
        and windows["processor"] == chip["processor"]
        and windows["os"] == chip["os"]
        and windows["powershell"] == chip["powershell"]
        and windows["zig"] == records["chips"]["zig"],
        "compiler test runs",
    )
    suites = windows["harnesses"]
    groups = compiled["harnesses"]
    require(groups.keys() == suites.keys() == {"main", "commands", "native"}, "harnesses")
    unix = {
        "descriptor_edits_use_stream_bytes_and_keep_checked_identities",
        "malformed_command_line_encoding_precedes_typed_input_validation",
        "broken_stdout_is_a_host_error_in_both_execution_paths",
        "closed_diagnostic_pipes_return_host_errors",
    }
    observed = set()
    for key, mac, pc in (("main", 37, 37), ("commands", 23, 22), ("native", 12, 9)):
        row = suites[key]
        require(
            digest(row["sha256"])
            and same(row["passed"], pc)
            and len(row["tests"]) == pc
            and len(groups[key]) == mac
            and groups[key] == sorted(set(groups[key]))
            and set(row["tests"]) == set(groups[key]) - unix,
            f"test names differ for {key}",
        )
        observed.update(groups[key])
    require(len(observed) == 72 and unix <= observed, "omitted or duplicated tests")


def check_kits(records, windows_sha):
    kits, win, chips = records["kits"], records["windows-kit"], records["chips"]
    for target in (ARM, INTEL):
        chip = chips[target]
        require(
            chip["executed"] is True
            and same(chip["lf_records"], 102)
            and digest(kits[target]["zip_sha256"]),
            target,
        )
    require(
        kits["windows_receipt_sha256"] == windows_sha
        and kits["windows_compiler_sha256"] == win["compiler_sha256"]
        and same(kits[INTEL], {k: win[k] for k in ("zip_sha256", "checked_files")})
        and win["windows_kit_executed"] is True
        and kits["windows_kit_executed_here"] is False
        and same(kits["matched_local_builds"], 16)
        and build_results(kits["mac_native_build"], ARM, chips)
        == build_results(win["verified"], INTEL, chips),
        "local compilation comparison",
    )
    rejected = {
        "missing_file_and_line",
        "repeated_member",
        "reordered_members",
        "damaged_file",
        "missing_art_and_line",
        "damaged_art",
        "wrong_test_same_total",
    }
    expected = {
        case: {shell: int(case in rejected) for shell in ("shell", "powershell")}
        for case in rejected | {"intact", "restored"}
    }
    require(same(kits["mac_verifiers"], expected), "kit negative controls")
    control = records["windows-control"]
    require(
        control["processor"] == chips[INTEL]["processor"]
        and control["driver"] == chips["zig"]
        and control["powershell"] == chips[INTEL]["powershell"]
        and control["versions"].keys() == {"0.2.2", VERSION},
        "Windows control identity",
    )
    for version in ("0.2.2", VERSION):
        row = control["versions"][version]
        new = version == VERSION
        require(
            row["compiler_sha256"]
            == (
                win["compiler_sha256"]
                if new
                else "bd4bbdacd419be4fee0c0e54eb11ccbdbbd520162b0b5f52e0870393f806c5b5"
            )
            and row["zip_sha256"]
            == (
                win["zip_sha256"]
                if new
                else "90b2f68d27464c3b1508d2133b3e952d1508830feaff6ab01ec6fdcb8c9b6b34"
            )
            and row["builtInDirectoryWithSpaces"] is row["byteMatch"] is True
            and row["unintendedFileCreated"] is False
            and same(row["trailingBackslashDotExit"], 2)
            and row["scene"]["tool_version"] == version
            and row["scene"]["ok"] is True
            and row["scene"]["value"] == "vec3(5.0,2.0,1.0)"
            and same(row["scene"]["steps"], 245)
            and (not new or same(row["scene"], win["verified"]["scene"])),
            "Windows scene control",
        )
        vectors = ["vec3(2.72225918e38,2.04169367e38,0.0)", "vec3(3.4028235e38,1.0e35,0.0)"]
        expected = []
        for i, vector in enumerate(vectors):
            overflow = (i == 1) == new
            expected.append(
                {
                    "vector": vector,
                    "steps": 7 if new else 79,
                    "exit": 3 if overflow else 0,
                    "outcome": "trap.nonfinite" if overflow else "3.40282347e38",
                }
            )
        require(same(row["length"], expected), "wrong rounding regression control")


def check_values(records):
    chips = records["chips"]
    chip = chips[INTEL]
    values, storage = records["values"], records["storage"]
    expected = [
        {"program": name, "expected_program_exit": status, "observed_leaks": 0, "restricted": True}
        for name, status in (("utf8", 0), ("utf8", 2), ("utf8", 3), ("huge", 0))
    ]
    require(
        same(values["leak_checks"], expected)
        and storage["windows_executed"] is False
        and same(storage["extra_word_rejected"], {ARM: "L001", INTEL: "L001"})
        and same(storage["exact"]["words"], 1048576),
        "leak observations or storage bounds",
    )
    extended = records["windows-values"]
    cases = values["reference_cases"]
    require(
        same(extended["value_cases"], cases)
        and len(cases) == 17
        and all(type(n) is int and n > 0 for n in cases.values())
        and sum(cases.values()) == 1586
        and same(
            [
                extended["storage_cases"],
                extended["programs_per_mode"],
                extended["large_argv_sent_via_stdin"],
            ],
            [183, 19, 12],
        )
        and extended["zig"] == chips["zig"]
        and same(values["executables"], 51),
        "value case inventory",
    )
    outcomes = Counter()
    for data, key, total in (
        (values, "native_comparisons", 1586),
        (storage, "mac_comparisons", 183),
    ):
        tally = data["reference_verdicts"]
        require(
            same(data[key], {mode: total for mode in ("O0", "O2", "asan_ubsan")})
            and all(type(n) is int and n > 0 for n in tally.values())
            and sum(tally.values()) == total,
            f"{key} inventory",
        )
        outcomes.update(tally)
    exits = {"0": outcomes.pop("success"), "2": outcomes.pop("input"), "4": outcomes.pop("L001")}
    exits["3"] = sum(outcomes.values())
    require(
        all(k.startswith("trap.") for k in outcomes)
        and exits == {"0": 1071, "2": 27, "3": 181, "4": 490},
        "outcome counts",
    )
    programs = {f"{k}.exe" for k in cases.keys() | {"boundary", "arms"}}
    modes = extended["O0"], extended["O2"]
    for observation in modes:
        files = observation["files"]
        inputs = {k for k in files if k.startswith("input-")}
        require(
            files.keys() == inputs | programs
            and len(inputs) == 6
            and all(f"input-{files[k]}.bin" == k for k in inputs)
            and all(digest(value) for value in files.values())
            and len(set(files.values())) == len(files)
            and digest(observation["report_sha256"])
            and digest(observation["archive"])
            and same([observation["matched"], observation["lf_records"]], [1769, 1769])
            and observation["cleaned"] is True
            and all(observation[k] == chip[k] for k in ("processor", "os", "powershell"))
            and same(observation["exits"], exits),
            "Intel comparison evidence",
        )
    first, second = modes
    require(
        first["archive"] != second["archive"]
        and first["report_sha256"] != second["report_sha256"]
        and first["files"].keys() == second["files"].keys()
        and all((v != second["files"][k]) == (k in programs) for k, v in first["files"].items()),
        "missing distinct modes or different input data",
    )
    norms = records["norms"]
    require(
        same([norms["cases"], norms["steps"]], [32768, 9])
        and norms["input_sha256"]
        == "55ea261f1e1dd2a321f01e22d3cab2cf249743a1934dd52378a44db1e409285d"
        and norms["results_sha256"]
        == "453cc953ae5a91e04cceafbae634bcf7f12acb5c71025ae556dbb01daf854da2"
        and norms["source_id"] == "m-971-d7c5476ae1968b90"
        and same(norms["counts"], {"finite": 28707, "overflow": 4061})
        and same(norms["native"], {k: 32768 for k in ("O0", "O2", "asan_ubsan")}),
        "rational length matrix",
    )
    intel = records["windows-norms"]
    require(
        intel["cleaned"] is True
        and intel["processor"] == chip["processor"]
        and intel["compiler_sha256"] == chip["compiler_sha256"]
        and intel["driver"] == chips["zig"]
        and digest(intel["archive_sha256"])
        and digest(intel["response_sha256"])
        and same(intel["modes_checked"], 2)
        and same(intel["native"], {"O0": 32768, "O2": 32768})
        and all(
            same(intel[k], norms[k])
            for k in ("steps", "cases", "input_sha256", "results_sha256", "counts", "source_id")
        ),
        "different Intel length matrix",
    )


def check_regressions(records):
    allocations = records["allocations"]
    rows = allocations["programs"]
    expected = [
        ("argv owner", 0, "42"),
        ("stdin owner", 0, "42"),
        ("bad value", 2, "input"),
        ("missing value", 2, "input"),
        ("extra value", 2, "input"),
        ("trap", 3, "trap.divide_zero"),
        ("exhaustion", 4, "L001"),
        ("maximum legal line", 0, "42"),
        ("oversize", 2, "input"),
    ] + [("allocation failure", 5, "H001")] * 16
    require(
        same(allocations["growth_points"], 16)
        and same([(r["case"], r["exit"], r["outcome"]) for r in rows], expected)
        and same([r["fail_at"] for r in rows], [0] * 9 + list(range(1, 17)))
        and all(
            same(r["live"], 0) and (r["fail_at"] == 0 or same(r["attempts"], r["fail_at"]))
            for r in rows
        ),
        "allocation failure coverage",
    )
    host = records["host"]
    require(
        same(host["0"], host["2"])
        and same(
            [host["0"][k] for k in ("byte_cases", "word_cases", "hosted_comparisons")],
            [524288, 17952, 47],
        ),
        "C host parity",
    )
    hard = records["hardening"]
    states = (
        ("missing", "H001"),
        ("directory created", "42"),
        ("entry removed", "H001"),
        ("file created", "43"),
        ("directory restored", "44"),
        ("inspect restored", "ok"),
    )
    require(
        len(hard["publication"]) == 9
        and all(
            same(v[VERSION], {"published": False, "exit": 5}) for v in hard["publication"].values()
        )
        and same(
            hard["session"][VERSION],
            [{"case": case, "equal": True, "live": value, "cold": value} for case, value in states],
        ),
        "hardening controls",
    )
    launch = records["launcher"]
    require(
        launch["recovered"] is launch["broken_source_rejected"] is launch["digest_retry"] is True
        and same([launch["bad_stamps_rejected"], launch["interrupted_publication_exit"]], [4, 5]),
        "launcher controls",
    )
    transport = records["powershell-transport"]
    require(
        same([transport["cases"], transport["file_cases"]], [102, 102])
        and all(
            transport[k] is True
            for k in (
                "transport_only",
                "cleaned",
                "corrupt_rejected",
                "same_payload",
                "existing_preserved",
                "invalid_records_rejected",
                "replayed_block_rejected",
            )
        ),
        "transport rehearsal",
    )
    old = records["agents"]
    require(
        old["new_inference"] is False
        and len(old["test_guided_order_checks"]) == 48
        and same(old["inference_errors"], 0),
        "agent replay differs",
    )
    corrective = records["corrective"]
    require(
        corrective["versions"][VERSION]["compiler_sha256"] == corrective["compiler_sha256"]
        and same(corrective["missing_cross_compiler_exit"], 2)
        and corrective["archives"]["exact_boundary"] is True,
        "corrective controls",
    )
    reused = lambda p, c, t, b=False: {"parsed": p, "checked": c, "tests": t, "binary": b}
    expected_session = [
        ("cold", 0, None, reused(0, 0, 0)),
        ("warm", 0, None, reused(3, 5, 2)),
        ("one short", 4, "L001", reused(3, 5, 1)),
        ("exact fuel", 0, None, reused(3, 5, 2)),
        ("inspect", 0, None, reused(3, 5, 0)),
        ("same size and mtime", 0, None, reused(2, 4, 0)),
        ("fresh result", 0, None, reused(3, 5, 0)),
        ("check then test", 1, None, reused(3, 5, 1)),
        ("failed tests rerun", 1, None, reused(3, 5, 1)),
        ("leaf type error", 1, "T001", reused(2, 0, 0)),
        ("parse error", 1, "P001", reused(2, 0, 0)),
        ("restored after errors", 0, None, reused(2, 4, 1)),
        ("no transitive visibility", 1, "N001", reused(2, 0, 0)),
        ("cycle", 1, "M001", reused(1, 0, 0)),
        ("module name", 1, "M001", reused(2, 0, 0)),
        ("missing leaf", 1, "M001", reused(2, 0, 0)),
        ("symlink", 1, "M001", reused(2, 0, 0)),
        ("valid dependency again", 0, None, reused(2, 5, 2)),
        ("signature change", 0, None, reused(1, 0, 0)),
        ("graph change", 0, None, reused(0, 0, 0)),
        ("original graph", 0, None, reused(2, 0, 0)),
        ("dependency trap", 3, "trap.divide_zero", reused(2, 4, 0)),
        ("trap in suite", 1, None, reused(3, 5, 1)),
        ("restore after trap", 0, None, reused(2, 4, 1)),
        ("recovery after protocol errors", 0, None, reused(3, 5, 2)),
        ("build", 0, ..., reused(3, 5, 0, False)),
        ("rebuild after tampering", 0, ..., reused(3, 5, 0, True)),
        ("different optimization", 0, ..., reused(3, 5, 0, False)),
        ("changed dependency", 0, ..., reused(2, 4, 0, False)),
        ("same dependency", 0, ..., reused(3, 5, 0, True)),
        ("restored dependency", 0, ..., reused(2, 4, 0, False)),
    ]
    session_rows = records["incremental"].get("session")
    require(
        isinstance(session_rows, list) and len(session_rows) == len(expected_session),
        "incremental session inventory",
    )
    for row, (case, exit_code, code, hits) in zip(session_rows, expected_session, strict=True):
        require(isinstance(row, dict), f"incremental session row: {case}")
        expected_row = {"case": case, "exit": exit_code, "reused": hits}
        if code is not ...:
            expected_row["code"] = code
        if case == "rebuild after tampering":
            mode = row.get("fresh_and_cached_mode")
            require(
                isinstance(mode, str)
                and re.fullmatch(r"0o[0-7]{3}", mode) is not None
                and (int(mode, 8) & 0o111) != 0,
                "rebuild permission mode",
            )
            expected_row["fresh_and_cached_mode"] = mode
        require(same(row, expected_row), f"incremental session row: {case}")
    fallback = records["incremental"].get("fallback")
    expected_fallback = [
        {"value": "5.0", "calls": [], "reused": reused(0, 0, 0), "exit": 0},
        {"value": "5.0", "calls": [], "reused": reused(3, 4, 1), "exit": 0},
        {"value": "99.0", "calls": [3], "reused": reused(2, 0, 0), "exit": 1},
        {"value": "5.0", "calls": [3], "reused": reused(2, 3, 0), "exit": 0},
        {"value": "5.0", "calls": [3], "reused": reused(3, 4, 1), "exit": 0},
        {"value": "98.0", "calls": [3], "reused": reused(2, 3, 0), "exit": 1},
        {"value": "5.0", "calls": [], "reused": reused(2, 0, 0), "exit": 0},
        {"value": "5.0", "calls": [], "reused": reused(1, 4, 1), "exit": 0},
    ]
    require(same(fallback, expected_fallback), "fallback invalidation")
    require(same(records["stress"]["numbers"]["optimized_matches"], 4096), "stress observations")


def check_timings(records):
    paired = records["paired-022"]
    solo = records["iteration"]
    modes = set(iteration.CONDITIONS)
    require(
        paired["graph_sha256"] == solo["baseline_sha256"] == iteration.BASELINE
        and paired["sha256"][VERSION]["direct_check"] == paired["compiler_sha256"]
        and paired["baseline_source_sha256"]
        == "475b9ad46d4dc79ef93798bb597022ff1b011ffaa9dfdda045c4877923d145d9"
        and paired["conditions"].keys() == modes | {"session"}
        and solo["conditions"].keys() == modes,
        "timing plan",
    )
    timings = [records["incremental"]["alternating_leaf_checks"], *solo["conditions"].values()]
    for pair in paired["conditions"].values():
        require(pair.keys() == {"0.2.2", VERSION}, "version pair")
        timings.extend(pair.values())
    for timing in timings:
        samples = timing["samples_ns"]
        require(
            len(samples) == 20
            and all(len(group) == 50 for group in samples)
            and all(type(n) is int and n > 0 for group in samples for n in group)
            and same(timing, iteration.summary(samples)),
            "incomplete or inconsistent timing runs",
        )
