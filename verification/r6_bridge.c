/* R6 v1. Build this translation unit beside B's verbatim named emit-c output.
 * A process owns one request. Only the generated entry has the snapshot slot.
 * Payload bytes are drained before pp_release_value invalidates their owner.
 */
#define main pp_unused_cli_main
#include "r6_generated.c"
#undef main

enum { CHUNK = 65536u, META_WORDS = 11u };
_Static_assert(PP_ARITY == 3, "R6 takes mode, padding and reuse evidence");

static int deliver(const pp_buf_entry *buf, word *bytes, word *chunks) {
    word pos = 0;
    while (pos < buf->len) {
        word n = buf->len - pos;
        if (n > CHUNK) n = CHUNK;
        size_t wrote = fwrite(buf->ptr + pos, 1, n, stdout);
        if (!wrote || ferror(stdout)) return 0;
        pos += (word)wrote;
        *bytes += (word)wrote;
        ++*chunks;
    }
    return 1;
}

/* The sole extension over the standard CLI is extracting packet.payload.
 * An unexpected layout must not turn an arbitrary cell into a buffer index. */
static int layout_ok(void) {
    descriptor result = types[PP_RETURN];
    if (result.tag != PPM_RESULT || result.width != META_WORDS + 2) return 0;
    descriptor packet = types[refs[result.base]];
    descriptor failure = types[refs[result.base + 1]];
    if (packet.tag != PPM_RECORD || packet.count != 2 ||
        failure.tag != PPM_RECORD || failure.width != 4) return 0;
    descriptor meta = types[refs[packet.base]];
    if (meta.tag != PPM_RECORD || meta.count != META_WORDS ||
        types[refs[packet.base + 1]].tag != PPM_BUF) return 0;
    for (word i = 0; i < META_WORDS; ++i)
        if (types[refs[meta.base + i]].tag != PPM_U32) return 0;
    return 1;
}

static int request(int argc, char **argv) {
    static state s;
    word mode = 0, pad = 0, reuse = 0, limit = 0;
    word bytes = 0, chunks = 0, meta[META_WORDS] = {0};
    const char *code = "ok", *secondary = "";
    int status = 0;
    pp_res_init(&s);
    if ((argc != 7 && argc != 8) ||
        !pp_parse_u32_strict(argv[2], &mode) || mode > 2 ||
        !pp_parse_u32_strict(argv[3], &pad) || (mode == 0 && pad) ||
        !pp_parse_u32_strict(argv[4], &reuse) ||
        !pp_parse_u32_strict(argv[5], &s.fuel) ||
        !pp_parse_u32_strict(argv[6], &limit)) {
        code = "usage";
        status = 2;
    } else if (!layout_ok()) {
        code = "layout";
        status = 5;
    } else if (argc == 8 && pp_load_fixture(&s, argv[7]) != 1) {
        code = "fixture";
        status = 5;
    }
    s.res.read_paths[0] = argc > 1 ? argv[1] : NULL;
    if (limit < s.res.max_bytes) s.res.max_bytes = limit;
    while (!status) {
        s.m[locations[0]] = mode;
        s.m[locations[1]] = pad;
        s.m[locations[2]] = reuse;
        PP_ENTRY(&s);
        if (s.error) {
            code = s.error == PPM_EXHAUSTED ? "L001" : "trap";
            status = s.error == PPM_EXHAUSTED ? 4 : 3;
            break;
        }
        word *v = s.m + PP_RESULT_CELL;
        if (!v[0]) {
            code = pp_io_errors[v[1]];
            if (v[2]) secondary = pp_io_errors[v[3]];
            status = 5;
        } else if (v[1]) {
            switch (v[1]) {
                case 1: code = "bad_snapshot"; status = 1; break;
                case 2: code = "bad_record"; status = 1; break;
                case 3: code = "table"; status = 1; break;
                case 4: code = "L001"; status = 4; break;
                default: code = "protocol"; status = 5; break;
            }
        } else {
            if (mode != 3) memcpy(meta, v + 1, sizeof meta);
            word slot = v[META_WORDS + 1];
            if (slot >= PP_MAX_BUFS || !s.res.bufs[slot].live ||
                (mode == 3 && s.res.bufs[slot].len != (pad < CHUNK ? pad : CHUNK))) {
                code = "protocol";
                status = 5;
                break;
            }
            const pp_buf_entry *buf = &s.res.bufs[slot];
            if (!deliver(buf, &bytes, &chunks)) {
                code = "write_failed";
                status = 5;
            }
            if (mode == 3) pad -= buf->len;
        }
        pp_release_value(&s, PP_RETURN, v);
        if (!pad || status) break;
        /* Keep cumulative fuel within this request. Each continuation has
         * fresh value storage and asks PePoLa for another bounded chunk. */
        memset(s.m, 0, sizeof s.m);
        mode = 3;
    }
    pp_supervisor_teardown(&s);
    if ((fflush(stdout) || ferror(stdout)) && !status) {
        code = "write_failed";
        status = 5;
    }
    uint64_t ids[PP_MAX_FILES + PP_MAX_BUFS];
    size_t live = pp_collect_live_ids(&s, ids);
    if ((live || s.res.live_bytes) && !status) {
        code = "leak";
        status = 5;
    }
    int n = fprintf(stderr,
        "{\"ok\":%s,\"code\":\"%s\",\"secondary\":\"%s\","
        "\"steps\":%u,\"peak\":%u,\"live\":%u,\"handles\":%zu,\"recoveries\":%u,"
        "\"files\":%u,\"count\":%u,\"sum\":%u,\"offset\":%u,\"width\":%u,"
        "\"digest\":%u,\"ninth\":%u,\"shared\":%u,\"rollbacks\":%u,\"table\":%u,"
        "\"reuse\":%u,\"bytes\":%u,\"chunks\":%u}\n",
        status ? "false" : "true", code, secondary, s.steps, s.res.peak_bytes,
        s.res.live_bytes, live, s.res.recovery_count, meta[1], meta[2], meta[3],
        meta[4], meta[5], meta[6], meta[7], meta[8], meta[9], meta[9], meta[10],
        bytes, chunks);
    return n < 0 || fflush(stderr) ? 5 : status;
}

int main(int argc, char **argv) {
#ifdef _WIN32
    if (_setmode(_fileno(stdout), _O_BINARY) == -1 ||
        _setmode(_fileno(stderr), _O_BINARY) == -1) return 5;
    LPWSTR *wide = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (!wide) return 5;
    static char buffer[4 * 32768];
    char *utf8[9] = {NULL};
    int used = 0;
    if (argc <= 8) {
        for (int i = 1; i < argc; ++i) {
            int n = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, wide[i], -1,
                                        buffer + used, (int)sizeof buffer - used, NULL, NULL);
            if (n <= 0) { LocalFree(wide); return 2; }
            utf8[i] = buffer + used;
            used += n;
        }
        argv = utf8;
    }
    LocalFree(wide);
#else
    if (signal(SIGPIPE, SIG_IGN) == SIG_ERR) return 5;
    for (int i = 1; i < argc; ++i)
        if (!pp_valid_argument((const unsigned char *)argv[i])) return 2;
#endif
    return request(argc, argv);
}
