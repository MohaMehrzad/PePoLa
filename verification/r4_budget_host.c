/* Include B's unchanged "emit-c --entry entry_user" output so the compiler
 * and user states use exactly the same bounded native resource operations. */
#define main budget_user_driver
#include "r4_budget_user.c"
#undef main

static int read_marker(state *s, word file, word buffer, word offset, word marker) {
    word result[2];
    pp_file_read(s, file, buffer, 1, result);
    return result[0] == 1 && result[1] == 1 &&
           pp_buf_len(s, buffer) == offset + 1 &&
           s->res.bufs[buffer].ptr[offset] == marker;
}

/* Use relative ASCII fixture names. argv[1] names the compiler's slot 0.
 * The remaining arguments are a single native invocation with its own slot 0.
 * Resource IDs are scoped to the state named by the most recent delimiter. */
int main(int argc, char **argv) {
    static state compiler;
    word file, buffer, err;
    int status = 5;
    if (argc < 2) return 2;
#ifdef _WIN32
    if (_setmode(_fileno(stdout), _O_BINARY) == -1 ||
        _setmode(_fileno(stderr), _O_BINARY) == -1) return 5;
#endif
    pp_res_init(&compiler);
    compiler.res.read_paths[0] = argv[1];
    compiler.res.trace = 1;
    compiler.res.max_bytes = 4096;
    compiler.res.fail_alloc_at = 2;
    fputs("compiler-start\n", stderr);
    if (!pp_file_open(&compiler, 0, &file, &err)) goto cleanup;
    if (!pp_buf_new(&compiler, 4096, &buffer, &err)) goto close_file;
    if (!read_marker(&compiler, file, buffer, 0, 'C')) goto release;
    fputs("user-start\n", stderr);
    status = pp_cli(argc - 1, argv + 1);
    fputs("compiler-resume\n", stderr);
    if (compiler.res.live_bytes != 4096 || compiler.res.alloc_attempts != 1 ||
        compiler.res.recovery_count || compiler.res.cancelled ||
        compiler.res.bufs[buffer].ptr[0] != 'C' ||
        !read_marker(&compiler, file, buffer, 1, 'D')) status = 5;
release:
    pp_buf_free(&compiler, buffer);
close_file:
    if (!pp_file_close(&compiler, file, &err)) status = 5;
cleanup:
    pp_supervisor_teardown(&compiler);
    if (fflush(stdout) || fflush(stderr) || ferror(stdout) || ferror(stderr)) return 5;
    return status;
}
