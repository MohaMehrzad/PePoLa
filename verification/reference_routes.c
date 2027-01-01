/* Start our own short-lived test binary paused so the parent can check its
 * Darwin executable path before the first instruction. Preserve PID and pipes. */
#include <spawn.h>
#include <stdio.h>
#include <string.h>

extern char **environ;

int main(int argc, char **argv) {
    if (argc < 2 || argv[1][0] != '/') return 2;
    posix_spawnattr_t attr;
    int error = posix_spawnattr_init(&attr);
    if (!error) {
        error = posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETEXEC | POSIX_SPAWN_START_SUSPENDED);
        if (!error)
            error = posix_spawn(NULL, argv[1], NULL, &attr, argv + 1, environ);
        posix_spawnattr_destroy(&attr);
    }
    fprintf(stderr, "could not start test binary: %s\n", strerror(error));
    return 5;
}
