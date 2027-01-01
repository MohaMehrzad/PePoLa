/* Compile in a scratch directory with the generated "program.c" next to this
 * file. Interpose only the generated source's explicit allocation calls. */
#if !defined(_WIN32) && !defined(__APPLE__) && !defined(_POSIX_C_SOURCE)
#define _POSIX_C_SOURCE 200809L
#endif
#include <stdio.h>
#include <stdlib.h>

static size_t calls, failure, peak_bytes, frees;
static void *live;

static void *take_buffer(size_t size) {
    if (live) abort();
    if (++calls == failure) return NULL;
    live = malloc(size);
    if (!live) abort();
    if (size > peak_bytes) peak_bytes = size;
    return live;
}

static void *resize_buffer(void *old, size_t size) {
    if (!live || old != live) abort();
    if (++calls == failure) return NULL;
    void *next = realloc(old, size);
    if (!next) abort();
    live = next;
    if (size > peak_bytes) peak_bytes = size;
    return next;
}

static void release_buffer(void *old) {
    if (!live || old != live) abort();
    free(old);
    ++frees;
    live = NULL;
}

#define malloc take_buffer
#define realloc resize_buffer
#define free release_buffer
#define main tested_main
#include "program.c"
#undef main
#undef free
#undef realloc
#undef malloc

int main(int argc, char **argv) {
    const char *point = getenv("PEPOLA_FAIL_ALLOCATION");
    failure = point ? strtoul(point, NULL, 10) : 0;
    int result = tested_main(argc, argv);
    fprintf(stderr, "{\"attempts\":%zu,\"releases\":%zu,\"peak_requested\":%zu,\"live\":%u}\n",
            calls, frees, peak_bytes, live != NULL ? 1u : 0u);
    return live ? 99 : result;
}
