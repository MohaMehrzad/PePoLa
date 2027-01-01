/* Link this file separately from the emitted PePoLa translation unit.
 * All cases, budgets and expected results come from the independent Python oracle. */
#if defined(__linux__) && !defined(_POSIX_C_SOURCE)
#define _POSIX_C_SOURCE 200809L
#endif
#include "pepola.h"
#include <stdio.h>
#include <string.h>
#include <inttypes.h>

#if defined(_WIN64) && defined(__x86_64__)
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <psapi.h>
#include <cpuid.h>
#include <fcntl.h>
#include <io.h>
static const char *machine(void) {
    unsigned a, b, c, d;
    __cpuid(0, a, b, c, d);
    char vendor[13];
    memcpy(vendor, &b, 4);
    memcpy(vendor + 4, &d, 4);
    memcpy(vendor + 8, &c, 4);
    vendor[12] = 0;
#ifdef PP_HOSTED_WINDOWS
    if (!a) return NULL;
    for (int i = 0; i < 12; ++i) {
        unsigned char ch = (unsigned char)vendor[i];
        if (!((ch >= 'A' && ch <= 'Z') || (ch >= 'a' && ch <= 'z') ||
              (ch >= '0' && ch <= '9') || ch == '_')) return NULL;
    }
    static char hosted_label[32];
    snprintf(hosted_label, sizeof hosted_label, "Windows-x86_64-%s", vendor);
    return hosted_label;
#else
    return a && !memcmp(vendor, "GenuineIntel", 12) ? "GenuineIntel-x86_64" : NULL;
#endif
}
static uint64_t peak(void) {
    PROCESS_MEMORY_COUNTERS p;
    return GetProcessMemoryInfo(GetCurrentProcess(), &p, sizeof p) ? p.PeakWorkingSetSize : 0;
}
static double now(void) {
    LARGE_INTEGER t, freq;
    if (!QueryPerformanceFrequency(&freq) || !QueryPerformanceCounter(&t)) return -1;
    return (double)t.QuadPart / (double)freq.QuadPart;
}
#elif defined(__APPLE__) && defined(__aarch64__)
#include <sys/resource.h>
#include <sys/sysctl.h>
#include <time.h>
static const char *machine(void) {
    int translated = -1;
    size_t size = sizeof translated;
    if (sysctlbyname("sysctl.proc_translated", &translated, &size, NULL, 0) || translated) return NULL;
    return "Apple-arm64";
}
static uint64_t peak(void) {
    struct rusage p;
    return getrusage(RUSAGE_SELF, &p) == 0 ? (uint64_t)p.ru_maxrss : 0;
}
static double now(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC_RAW, &t)) return -1;
    return t.tv_sec + t.tv_nsec * 1e-9;
}
#elif defined(__linux__) && (defined(__aarch64__) || defined(__x86_64__))
#include <sys/resource.h>
#include <time.h>
static const char *machine(void) {
#if defined(__aarch64__)
    return "Linux-arm64";
#else
    return "Linux-x86_64";
#endif
}
static uint64_t peak(void) {
    struct rusage p;
    /* Linux getrusage reports ru_maxrss in KiB. Normalize to bytes. */
    return getrusage(RUSAGE_SELF, &p) == 0 ? (uint64_t)p.ru_maxrss * 1024u : 0;
}
static double now(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) return -1;
    return t.tv_sec + t.tv_nsec * 1e-9;
}
#else
#error This test requires Apple silicon macOS, Linux (arm64/x86_64), or Intel x64 Windows.
#endif

/* little-endian u32 length, u32 budget, byte result, 34 initialized bytes */
typedef struct { uint8_t bytes[43]; } frame;

static uint32_t unpack(const uint8_t *p) {
    uint32_t n;
    memcpy(&n, p, sizeof n);
    return n;
}

static int check(const frame *f, int short_budget) {
    const uint8_t *p = f->bytes;
    uint32_t fuel = unpack(p + 4) - (uint32_t)short_budget;
    pp_value args[2] = {{0, p + 9, 34}, {0, NULL, unpack(p)}};
    pp_result result;
    uint32_t status = pepola_run(args, 2, fuel, &result);
    if (status != result.status || result.steps != fuel || result.value.data || result.value.tags) return 0;
    if (short_budget) {
        /* Canonical byte offsets of the five terminal results in frame.pep. */
        uint32_t n = unpack(p);
        uint32_t site = n < 2 ? 53 : n > 34 ? 67 : p[8] == 2 ? 248 : p[8] == 1 ? 243 : 241;
        return status == PP_EXHAUSTED && !result.value.n && result.site == site;
    }
    return status == PP_OK && result.site == UINT32_MAX && result.value.n == p[8] && p[8] <= 2;
}

int main(void) {
#ifdef _WIN32
    if (_setmode(_fileno(stdout), _O_BINARY) == -1 ||
        _setmode(_fileno(stderr), _O_BINARY) == -1) return 8;
#endif
    const char *cpu = machine();
    if (!cpu || sizeof(void *) != 8) return 2;
    FILE *in = fopen("frames.bin", "rb");
    if (!in) return 3;
    frame sample[6];
    for (size_t i = 0; i < 11276; ++i) {
        frame f;
        if (fread(&f, 1, sizeof f, in) != sizeof f || !check(&f, 0) || !check(&f, 1)) {
            fprintf(stderr, "frame %zu mismatch\n", i);
            fclose(in);
            return 4;
        }
        if (i < 6) sample[i] = f;
    }
    int valid = fgetc(in) == EOF && !ferror(in);
    if (fclose(in) || !valid) return 5;
    uint32_t counts[3] = {0};
    uint64_t before = peak();
    double start = now();
    for (int pass = 0; pass < 10000; ++pass) {
        for (int i = 0; i < 6; ++i) {
            if (!check(&sample[i], 0)) return 6;
            ++counts[sample[i].bytes[8]];
        }
    }
    double stop = now();
    uint64_t after = peak();
    if (!before || !after || start < 0 || stop <= start) return 7;
    printf("{\"cpu\":\"%s\",\"rows\":11276,\"one_short\":11276,\"repeat\":[%u,%u,%u],"
           "\"peak_before_bytes\":%" PRIu64 ",\"peak_after_bytes\":%" PRIu64 ",\"elapsed_ms\":%.6f}\n",
           cpu, (unsigned)counts[0], (unsigned)counts[1], (unsigned)counts[2],
           before, after, (stop - start) * 1000);
    return fflush(stdout) || ferror(stdout) ? 8 : 0;
}
