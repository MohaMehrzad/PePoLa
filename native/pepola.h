/* PePoLa K experimental C ABI. Use the target's default C layout and alignment.
 * See IMPLEMENTATION.md for the immutable input lifetime and tag encoding. */
#ifndef PEPOLA_K_H
#define PEPOLA_K_H
#include <stdint.h>

typedef struct {
    uint64_t tags;
    const uint8_t *data;
    uint32_t n;
} pp_value;

typedef enum {
    PP_OK = 0,
    PP_INVALID = 1,
    PP_OVERFLOW = 2,
    PP_DIVIDE_ZERO = 3,
    PP_EXHAUSTED = 4
} pp_status;

typedef struct {
    pp_value value;
    uint32_t status;
    uint32_t steps;
    uint32_t site;
} pp_result;

/* Return the same status written to out. A null out returns PP_INVALID.
 * Complete all reads before storing the result. Reusing out->value as one
 * argument is supported. Immutable array buffers must not overlap out and
 * must stay readable while the caller uses any returned array view. */
uint32_t pepola_run(const pp_value *args, uint32_t argc, uint32_t fuel, pp_result *out);
#endif
