/* PePoLa's bounded module value operations. All layout offsets and widths are
 * constants emitted by the checker. Text stores a length and one UTF-8 byte
 * per cell. Inactive payloads and unused text cells are always zero. */
#if !defined(_WIN32)
#ifdef __APPLE__
#ifndef _DARWIN_C_SOURCE
#define _DARWIN_C_SOURCE
#endif
#elif !defined(_POSIX_C_SOURCE)
#define _POSIX_C_SOURCE 200809L
#endif
#endif
#include <float.h>
#include <inttypes.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#ifdef PP_HAS_RESOURCES
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#endif
#elif defined(PP_HAS_RESOURCES)
#include <errno.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#endif
_Static_assert(sizeof(float) == 4 && FLT_RADIX == 2 && FLT_MANT_DIG == 24 &&
               FLT_MAX_EXP == 128, "PePoLa requires binary32 float");
_Static_assert(DBL_MANT_DIG == 53 && DBL_MAX_EXP == 1024,
               "PePoLa requires binary64 double");
typedef uint32_t word;
typedef enum { PPM_U8, PPM_U32, PPM_I32, PPM_F32, PPM_BOOL_VALUE, PPM_UNIT, PPM_TEXT, PPM_BYTES, PPM_LIST, PPM_RECORD,
               PPM_VARIANT, PPM_OPTION, PPM_RESULT, PPM_BUF } kind;
typedef struct { kind tag; word width, count, base; const char *name; } descriptor;
typedef struct { const char *symbol, *path; word start, end, raw_start, raw_end; } point;
#ifdef PP_HAS_RESOURCES
enum { PP_MAX_BUFS = 64, PP_MAX_FILES = 8, PP_MAX_RECOVERY = 8 };
typedef struct { uint64_t id; uint8_t *ptr; word len, cap; int live; } pp_buf_entry;
typedef struct {
    int present, has_open_error, has_read_error, has_close_error, close_uncertain, cancel_on_read;
    word open_error, read_error, close_error;
    size_t read_error_after, bytes_len;
    uint8_t *bytes;
} pp_slot_fixture;
typedef struct {
    uint64_t id;
    int live, is_fixture;
    word fixture_slot;
    size_t pos;
#ifdef _WIN32
    HANDLE handle;
#else
    int fd;
#endif
} pp_file_entry;
typedef struct {
    uint64_t next_id;
    word max_bytes, live_bytes, peak_bytes, alloc_attempts, fail_alloc_at, recovery_count;
    int cancelled, trace;
    const char *read_paths[PP_MAX_FILES];
    pp_slot_fixture fixture_slots[PP_MAX_FILES];
    pp_buf_entry bufs[PP_MAX_BUFS];
    pp_file_entry files[PP_MAX_FILES];
    uint64_t recovery_ids[PP_MAX_RECOVERY];
} pp_resources;
#endif
typedef struct {
    word fuel, steps, error, site;
#ifdef PP_HAS_RESOURCES
    pp_resources res;
#endif
    word m[PP_CELLS];
} state;
enum { PPM_SUCCESS, PPM_OVERFLOW, PPM_DIVISION, PPM_DOMAIN_ERROR, PPM_NONFINITE, PPM_CAPACITY, PPM_EXHAUSTED };

#define PPM_CHARGE(id) do { if (s->steps == s->fuel) { s->error=PPM_EXHAUSTED; s->site=(id); return; } ++s->steps; } while (0)
#define PPM_TRY(id,operation) do { s->error=(operation); if (s->error) { s->site=(id); return; } } while (0)

static int64_t signed_value(word n) {
    return n <= INT32_MAX ? (int64_t)n : (int64_t)n - INT64_C(4294967296);
}

static float real(word n) {
    float f;
    memcpy(&f, &n, sizeof f);
    return f;
}

static word store_real(word *p, float x) {
    if (!isfinite(x)) return PPM_NONFINITE;
    if (x == 0.0f) *p = 0;
    else memcpy(p, &x, sizeof x);
    return PPM_SUCCESS;
}

enum { PPM_PLUS, PPM_MINUS, PPM_TIMES, PPM_QUOTIENT, PPM_REMAINDER, PPM_WRAPPING, PPM_LESS };
static word arithmetic(word *p, kind k, int op, word x, word y) {
    if (k == PPM_F32) {
        float a = real(x), b = real(y);
        switch (op) {
        case PPM_PLUS: return store_real(p, a+b);
        case PPM_MINUS: return store_real(p, a-b);
        case PPM_TIMES: return store_real(p, a*b);
        case PPM_QUOTIENT: return b == 0.0f ? PPM_DIVISION : store_real(p, a/b);
        default: *p = a < b; return PPM_SUCCESS;
        }
    }
    if (k == PPM_I32) {
        int64_t a = signed_value(x), b = signed_value(y), v;
        switch (op) {
        case PPM_PLUS: v = a+b; break;
        case PPM_MINUS: v = a-b; break;
        case PPM_TIMES: v = a*b; break;
        case PPM_LESS: *p = a < b; return PPM_SUCCESS;
        default:
            if (!b) return PPM_DIVISION;
            if (a == INT32_MIN && b == -1) return PPM_OVERFLOW;
            v = op == PPM_QUOTIENT ? a/b : a%b;
        }
        if (v < INT32_MIN || v > INT32_MAX) return PPM_OVERFLOW;
        *p = (word)v;
    } else {
        uint64_t a = x, b = y, v;
        word mask = k == PPM_U8 ? UINT8_MAX : UINT32_MAX;
        switch (op) {
        case PPM_PLUS: v = a+b; break;
        case PPM_MINUS: if (a < b) return PPM_OVERFLOW; v = a-b; break;
        case PPM_TIMES: v = a*b; break;
        case PPM_LESS: *p = a < b; return PPM_SUCCESS;
        case PPM_WRAPPING: v = (a+b)&mask; break;
        default:
            if (!b) return PPM_DIVISION;
            v = op == PPM_QUOTIENT ? a/b : a%b;
        }
        if (v > mask) return PPM_OVERFLOW;
        *p = (word)v;
    }
    return PPM_SUCCESS;
}

static word root_real(word *dst, word a) {
    float x = real(a);
    return x < 0.0f ? PPM_DOMAIN_ERROR : store_real(dst, sqrtf(x));
}

/* a >= b >= c are exact squares. A midpoint has at most 25 significant
 * bits. The range checks keep both subtractions exact (see eval_data.rs). */
static int compare_norm(double a, double b, double c, double midpoint) {
    double t = midpoint * midpoint;
    if (a > t) return 1;
    if (3.0 * a < t) return -1;
    double d = t - a;
    if (b > d) return 1;
    if (2.0 * b < d) return -1;
    return (c > d - b) - (c < d - b);
}

static word hypot3_real(word *dst, word x, word y, word z) {
    double a = real(x), b = real(y), c = real(z);
    a *= a;
    b *= b;
    c *= c;
    if (a < b) { double tmp = a; a = b; b = tmp; }
    if (b < c) { double tmp = b; b = c; c = tmp; }
    if (a < b) { double tmp = a; a = b; b = tmp; }
    if (a == 0.0) { *dst = 0; return PPM_SUCCESS; }
    double estimate = sqrt(a + b + c);
    float candidate = estimate >= FLT_MAX ? FLT_MAX : (float)estimate;
    word bits;
    memcpy(&bits, &candidate, sizeof bits);
    double next = candidate == FLT_MAX ? 0x1p128 : (double)real(bits + 1);
    int upper = compare_norm(a, b, c, (candidate + next) * 0.5);
    if (upper > 0 || (upper == 0 && (bits & 1))) {
        if (candidate == FLT_MAX) return PPM_NONFINITE;
        *dst = bits + 1;
        return PPM_SUCCESS;
    }
    double prev = real(bits - 1);
    int lower = compare_norm(a, b, c, (prev + candidate) * 0.5);
    *dst = bits - (lower < 0 || (lower == 0 && (bits & 1)));
    return PPM_SUCCESS;
}

static void copy_words(word *dst, const word *src, word n) {
    memmove(dst,src,n*sizeof(word));
}

static void clear_words(word *dst, word n) {
    memset(dst,0,n*sizeof(word));
}

static word join_text(word *dst, const word *a, const word *b) {
    if (*a + *b > PP_TEXT_MAX) return PPM_CAPACITY;
    clear_words(dst, PP_TEXT_MAX+1);
    *dst = *a + *b;
    copy_words(dst+1, a+1, *a);
    if (*b) copy_words(dst+1+*a, b+1, *b);
    return PPM_SUCCESS;
}

/* Decode one Unicode scalar. The decoder also checks CLI arguments before use. */
static int next_scalar(const word *s, word *pos, word *result) {
    if (*pos >= s[0]) return 0;
    word first = s[++*pos], value, min, count;
    if (first < 128) { *result=first; return 1; }
    if (first < 194 || first > 244) return -1;
    if (first < 224) { value=first&31; min=128; count=1; }
    else if (first < 240) { value=first&15; min=2048; count=2; }
    else { value=first&7; min=65536; count=3; }
    while (count--) {
        if (*pos >= s[0]) return -1;
        word c = s[++*pos];
        if ((c&192) != 128) return -1;
        value = (value<<6) | (c&63);
    }
    if (value < min || (value >= 0xd800 && value <= 0xdfff) || value > 0x10ffff) return -1;
    *result=value;
    return 1;
}

static word count_scalars(const word *s) {
    word pos=0, x, count=0;
    while (next_scalar(s,&pos,&x) == 1) ++count;
    return count;
}

static void text_at(word *dst, const word *s, word index) {
    word pos=0, x, current=0;
    clear_words(dst,2);
    while (next_scalar(s,&pos,&x) == 1) {
        if (current++ == index) { dst[0]=1; dst[1]=x; return; }
    }
}

static void select_item(word *dst, const word *list, word count, word size, word i) {
    clear_words(dst,size+1);
    if (i < count) { dst[0]=1; copy_words(dst+1,list+i*size,size); }
}

static word put_item(word *list, word count, word size, word i, const word *item) {
    if (i >= count) return 0;
    copy_words(list+i*size,item,size);
    return 1;
}
