/* Independent host for the callable K profile in the Stage 0 rehearsal. */
#include "pepola.h"
#include <inttypes.h>
#include <stdio.h>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

int main(void) {
#ifdef _WIN32
    if (_setmode(_fileno(stdout), _O_BINARY) == -1) return 5;
#endif
    pp_result result;
    if (pepola_run(NULL, 0, 1000000, &result) != PP_OK || result.status != PP_OK)
        return 3;
    return (printf("%" PRIu32 "\n", result.value.n) < 0 || fflush(stdout)) ? 5 : 0;
}
