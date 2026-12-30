/* Common, freestanding part of the generated translation unit. */
typedef enum {
    PP_BYTE, PP_WORD, PP_BOOL, PP_UNIT, PP_ARRAY, PP_OPTION, PP_RESULT
} pp_kind;

typedef struct {
    pp_kind kind;
    uint32_t size, left, right;
} pp_type;

typedef struct {
    uint32_t status, steps, site;
    uint32_t fuel;
} pp_context;

static inline pp_value pp_num(uint32_t n) {
    pp_value v = {0, 0, n};
    return v;
}

#if PP_CONSTRUCT_TAGS
static inline pp_value pp_push(pp_value v, uint32_t bit) {
    v.tags = (v.tags << 1) | bit;
    return v;
}

#endif

static inline pp_value pp_pop(pp_value v) {
    v.tags >>= 1;
    return v;
}

static inline pp_value pp_fail(pp_context *ctx, uint32_t code, uint32_t site) {
    ctx->status = code;
    ctx->site = site;
    return pp_num(0);
}

/* The final paid operand can still finish its parent or cause a trap. */
static inline int pp_charge(pp_context *ctx, uint32_t site) {
    if (ctx->steps == ctx->fuel) {
        pp_fail(ctx, PP_EXHAUSTED, site);
        return 0;
    }
    ++ctx->steps;
    return 1;
}

static int pp_valid(const pp_type *types, uint32_t id, pp_value v) {
    for (;;) {
        const pp_type t = types[id];
        if (t.kind == PP_OPTION && !(v.tags & 1u)) {
            return v.tags == 0 && v.n == 0 && !v.data;
        }
        if (t.kind == PP_OPTION || t.kind == PP_RESULT) {
            id = (v.tags & 1u) ? t.left : t.right;
            v = pp_pop(v);
            continue;
        }
        if (v.tags != 0) return 0;
        if (t.kind == PP_ARRAY) return v.n == t.size && (v.n == 0 || v.data);
        if (v.data) return 0;
        if (t.kind == PP_WORD) return 1;
        if (t.kind == PP_BYTE) return v.n <= UINT8_MAX;
        if (t.kind == PP_BOOL) return v.n <= 1;
        return t.kind == PP_UNIT && v.n == 0;
    }
}
