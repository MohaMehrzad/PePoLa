/* Called against the generated function in native.rs, with its own translation unit. */
#include "pepola.h"
/* Zig cc defines NDEBUG at -O2. These calls must run in both test modes. */
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <assert.h>
#include <stddef.h>

static void invalid(pp_value input) {
    pp_result out;
    assert(pepola_run(&input, 1, UINT32_MAX, &out) == PP_INVALID);
    assert(out.status == PP_INVALID && out.steps == 0 && out.site == UINT32_MAX);
    assert(out.value.n == 0 && out.value.data == NULL && out.value.tags == 0);
}

int main(void) {
    /* result(option(array(u8,3)),result(u8,bool)), least significant tag first */
    const uint8_t data[3] = {19, 0, 255};
    pp_result out;
    pp_value in = {3, data, 3};
    assert(pepola_run(&in, 1, 1, &out) == PP_OK);
    assert(out.value.data == data && out.value.tags == 3 && out.value.n == 3);
    assert(out.site == UINT32_MAX && out.status == PP_OK && out.steps == 1);
    assert(pepola_run(&out.value, 1, 1, &out) == PP_OK);
    assert(out.value.data == data && out.value.tags == 3 && out.value.n == 3);
    out.value = (pp_value){2, NULL, 77};
    assert(pepola_run(&out.value, 1, UINT32_MAX, &out) == PP_OK);
    assert(out.value.tags == 2 && out.value.n == 77);
    assert(pepola_run(&in, 1, 0, &out) == PP_EXHAUSTED);
    assert(out.site != UINT32_MAX && out.steps == 0 && out.value.data == NULL);
    assert(pepola_run(NULL, 1, 1, &out) == PP_INVALID);
    assert(pepola_run(&in, 0, 1, &out) == PP_INVALID);
    assert(pepola_run(&in, 2, 1, &out) == PP_INVALID);
    assert(pepola_run(&in, 1, 1, NULL) == PP_INVALID);
    invalid((pp_value){0, NULL, 2});
    invalid((pp_value){1, NULL, 1});
    invalid((pp_value){1, data, 0});
    invalid((pp_value){2, NULL, 256});
    invalid((pp_value){2, data, 0});
    invalid((pp_value){3, NULL, 3});
    invalid((pp_value){3, data, 2});
    invalid((pp_value){4, NULL, 0});
    invalid((pp_value){5, NULL, 0});
    invalid((pp_value){7, data, 3});
    invalid((pp_value){UINT64_MAX, data, 3});
    return 0;
}
