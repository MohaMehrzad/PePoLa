/* Only for a standalone host executable. Never included in emit-c. */
#include <inttypes.h>
#include <stdio.h>
#include <string.h>

typedef struct {
    const char *s;
    uint8_t *next;
} pp_reader;

static void pp_space(pp_reader *r) {
    while (*r->s == ' ' || *r->s == '\t' || *r->s == '\r' || *r->s == '\n') ++r->s;
}

static int pp_match(pp_reader *r, const char *token) {
    size_t n = strlen(token);
    if (strncmp(r->s, token, n) != 0) return 0;
    r->s += n;
    return 1;
}

static int pp_decimal(pp_reader *r, uint32_t *out) {
    const char *s = r->s;
    uint32_t n = 0;
    if (*s < '0' || *s > '9') return 0;
    if (*s == '0' && s[1] >= '0' && s[1] <= '9') return 0;
    while (*s >= '0' && *s <= '9') {
        uint32_t digit = (uint32_t)(*s++ - '0');
        if (n > (UINT32_MAX - digit) / 10u) return 0;
        n = 10u * n + digit;
    }
    r->s = s;
    *out = n;
    return 1;
}

static int pp_read_value(pp_reader *r, uint32_t id, pp_value *out) {
    const pp_type t = pp_types[id];
    uint32_t bit;
    *out = pp_num(0);
    pp_space(r);
    switch (t.kind) {
    case PP_BYTE: {
        int wrapped = pp_match(r, "u8");
        if (wrapped) {
            pp_space(r);
            if (!pp_match(r, "(")) return 0;
        }
        pp_space(r);
        if (!pp_decimal(r, &out->n) || out->n > UINT8_MAX) return 0;
        pp_space(r);
        return !wrapped || pp_match(r, ")");
    }
    case PP_WORD:
        return pp_decimal(r, &out->n);
    case PP_BOOL:
        if (pp_match(r, "false")) return 1;
        out->n = 1;
        return pp_match(r, "true");
    case PP_UNIT:
        return pp_match(r, "unit");
    case PP_ARRAY:
        if (!pp_match(r, "[")) return 0;
        out->data = t.size ? r->next : 0;
        out->n = t.size;
        for (uint32_t j = 0; j < t.size; ++j) {
            if (j && !pp_match(r, ",")) return 0;
            pp_space(r);
            uint32_t byte;
            if (!pp_decimal(r, &byte) || byte > UINT8_MAX) return 0;
            *r->next++ = (uint8_t)byte;
            pp_space(r);
        }
        pp_space(r);
        return pp_match(r, "]");
    case PP_OPTION:
        if (pp_match(r, "none")) return 1;
        if (!pp_match(r, "some")) return 0;
        bit = 1;
        break;
    case PP_RESULT:
        if (pp_match(r, "ok")) bit = 1;
        else if (pp_match(r, "err")) bit = 0;
        else return 0;
        break;
    default:
        return 0;
    }
    pp_space(r);
    if (!pp_match(r, "(")) return 0;
    if (!pp_read_value(r, bit ? t.left : t.right, out)) return 0;
    pp_space(r);
    if (!pp_match(r, ")")) return 0;
    *out = pp_push(*out, bit);
    return 1;
}

static void pp_print_type(uint32_t id) {
    const pp_type t = pp_types[id];
    switch (t.kind) {
    case PP_BYTE: fputs("u8", stdout); break;
    case PP_WORD: fputs("u32", stdout); break;
    case PP_BOOL: fputs("bool", stdout); break;
    case PP_UNIT: fputs("unit", stdout); break;
    case PP_ARRAY: printf("array(u8,%" PRIu32 ")", t.size); break;
    case PP_OPTION: fputs("option(", stdout); pp_print_type(t.left); putchar(')'); break;
    case PP_RESULT:
        fputs("result(", stdout);
        pp_print_type(t.left);
        putchar(',');
        pp_print_type(t.right);
        putchar(')');
        break;
    }
}

static void pp_print_value(uint32_t id, pp_value v) {
    const pp_type t = pp_types[id];
    int bit = (int)(v.tags & 1u);
    switch (t.kind) {
    case PP_BYTE: printf("u8(%" PRIu32 ")", v.n); break;
    case PP_WORD: printf("%" PRIu32, v.n); break;
    case PP_BOOL: fputs(v.n ? "true" : "false", stdout); break;
    case PP_UNIT: fputs("unit", stdout); break;
    case PP_ARRAY:
        putchar('[');
        for (uint32_t j = 0; j < v.n; ++j) {
            if (j) putchar(',');
            printf("%u", (unsigned)v.data[j]);
        }
        putchar(']');
        break;
    case PP_OPTION:
        if (!bit) {
            fputs("none", stdout);
            break;
        }
        fputs("some(", stdout);
        pp_print_value(t.left, pp_pop(v));
        putchar(')');
        break;
    case PP_RESULT:
        fputs(bit ? "ok(" : "err(", stdout);
        pp_print_value(bit ? t.left : t.right, pp_pop(v));
        putchar(')');
        break;
    }
}

static int pp_error(int json, const char *code, const char *message) {
    if (json) printf("{" PP_META "\"ok\":false,\"code\":\"%s\",\"stage\":\"%s\",\"message\":\"%s\"}\n", code, !strcmp(code,"usage") ? "cli" : "arguments", message);
    else fprintf(stderr, "%s: %s\n", code, message);
    return 2;
}

static int pp_report(int json, pp_result result) {
    if (result.status == PP_OK) {
        if (json) {
            printf("{" PP_META "\"ok\":true,\"symbol\":\"%s\",\"type\":\"", pp_symbol);
            pp_print_type(PP_RETURN);
            fputs("\",\"value\":\"", stdout);
        }
        pp_print_value(PP_RETURN, result.value);
        if (json) printf("\",\"steps\":%" PRIu32 "}", result.steps);
        putchar('\n');
        return 0;
    }
    if (result.status == PP_INVALID) return pp_error(json, "input", "invalid argument encoding");
    const char *code = result.status == PP_OVERFLOW ? "trap.overflow" :
                       result.status == PP_DIVIDE_ZERO ? "trap.divide_zero" : "L001";
    for (size_t i = 0; i < sizeof pp_points / sizeof *pp_points; ++i) {
        const pp_point p = pp_points[i];
        if (p.begin != result.site) continue;
        if (json) {
            printf("{" PP_META "\"ok\":false,\"code\":\"%s\",\"stage\":\"eval\",\"symbol\":\"%s\",\"path\":%s,"
                   "\"span\":[%" PRIu32 ",%" PRIu32 "],\"source_span\":[%" PRIu32 ",%" PRIu32 "],"
                   "\"steps\":%" PRIu32 "}\n",
                   code, p.symbol, p.path, p.begin, p.end, p.raw, p.raw_end, result.steps);
        } else {
            fprintf(stderr, "%s in %s at %s after %" PRIu32 " steps\n", code, p.symbol, p.path, result.steps);
        }
        return result.status == PP_EXHAUSTED ? 4 : 3;
    }
    if (json) puts("{" PP_META "\"ok\":false,\"code\":\"H001\",\"stage\":\"source_map\"}");
    else fputs("H001: unmapped runtime failure\n", stderr);
    return 5;
}

static int pp_cli(int argc, char **argv) {
    int json = 0, positional = 0, seen_fuel = 0, bad_option = 0;
    uint32_t fuel = PP_DEFAULT_FUEL;
    const char *texts[PP_ARITY + 1];
    uint32_t count = 0;
    for (int i = 1; i < argc; ++i) {
        const char *s = argv[i];
        if (!positional && s[0] == '-' && s[1]) {
            if (!strcmp(s, "--")) positional = 1;
            else if (!strcmp(s, "--json")) {
                if (json) bad_option = 1;
                json = 1;
            } else if (!strcmp(s, "--fuel") && !seen_fuel && i + 1 < argc) {
                pp_reader r = {argv[i + 1], 0};
                if (!pp_decimal(&r, &fuel) || *r.s) bad_option = 1;
                else ++i;
                seen_fuel = 1;
            } else bad_option = 1;
        } else if (count != PP_ARITY + 1) {
            texts[count++] = s;
        }
    }
    if (bad_option) return pp_error(json, "usage", "expected [--fuel N] [--json] [arguments]");
    if (count != PP_ARITY) return pp_error(json, "input", "wrong argument count");
    pp_value args[PP_ARITY + 1];
    pp_reader r = {0, pp_storage};
    for (uint32_t i = 0; i != count; ++i) {
        r.s = texts[i];
        if (!pp_read_value(&r, pp_inputs[i], &args[i])) return pp_error(json, "input", "invalid argument");
        pp_space(&r);
        if (*r.s) return pp_error(json, "input", "trailing argument text");
    }
    pp_result result;
    pepola_run(args, count, fuel, &result);
    return pp_report(json, result);
}
