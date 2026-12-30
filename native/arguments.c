/* Hosted binaries and the reference CLI reject malformed argument encoding
 * before interpreting flags or typed values. Standard input is a separate channel. */
#ifdef _WIN32
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#include <shellapi.h>
#include <fcntl.h>
#include <io.h>
#else
#include <signal.h>
#endif
#if !defined(_WIN32) || defined(PP_VALUE_MAX)
static int pp_valid_argument(const unsigned char *p) {
    while (*p) {
        unsigned first = *p++;
        if (first < 0x80) continue;
        if (first < 0xc2 || first > 0xf4) return 0;
        if ((first == 0xe0 && *p < 0xa0) || (first == 0xed && *p >= 0xa0) ||
            (first == 0xf0 && *p < 0x90) || (first == 0xf4 && *p >= 0x90)) return 0;
        int tail = first < 0xe0 ? 1 : first < 0xf0 ? 2 : 3;
        while (tail--) {
            if ((*p & 0xc0) != 0x80) return 0;
            ++p;
        }
    }
    return 1;
}
#endif

static int pp_bad_encoding(int json) {
    if (json)
        puts("{" PP_META "\"ok\":false,\"code\":\"usage\",\"stage\":\"cli\","
             "\"message\":\"expected UTF-8 arguments\"}");
    else
        fputs("usage: expected UTF-8 arguments\n",stderr);
    return 2;
}

int main(int argc, char **argv) {
    int bad = 0, json = 0, flags = 1;
#ifdef _WIN32
    /* Keep redirected output byte-identical to the interpreter. */
    if (_setmode(_fileno(stdout), _O_BINARY) == -1 ||
        _setmode(_fileno(stderr), _O_BINARY) == -1) return 5;
    /* Windows bounds the entire command line to 32767 UTF-16 units. Avoid
     * lossy conversion through the active ANSI code page. */
    LPWSTR *wide = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (!wide) return 5;
    static char buffer[4*32768];
    static char *utf8[32768];
    int used = 0;
    if (argc < 1 || argc > 32768) { LocalFree(wide); return 5; }
    for (int i=1; i<argc; ++i) {
        if (flags && !wcscmp(wide[i],L"--")) flags = 0;
        if (flags && !wcscmp(wide[i],L"--json")) json = 1;
        int left = (int)sizeof buffer - used;
        if (left <= 0) { LocalFree(wide); return 5; }
        utf8[i] = buffer + used;
        int size = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, wide[i], -1,
                                      utf8[i], left, NULL, NULL);
        if (!size) {
            if (GetLastError() != ERROR_NO_UNICODE_TRANSLATION) { LocalFree(wide); return 5; }
            bad = 1;
        }
        used += size;
    }
    if (LocalFree(wide)) return 5;
    argv = utf8;
#else
#ifdef SIGPIPE
    /* Match the reference tool's exit code when a consumer closes early. */
    if (signal(SIGPIPE, SIG_IGN) == SIG_ERR) return 5;
#endif
    for (int i=1; i<argc; ++i) {
        if (flags && !strcmp(argv[i],"--")) flags = 0;
        if (flags && !strcmp(argv[i],"--json")) json = 1;
        if (!pp_valid_argument((const unsigned char *)argv[i])) bad = 1;
    }
#endif
    int status = bad ? pp_bad_encoding(json) : pp_cli(argc,argv);
    int out = fflush(stdout), err = fflush(stderr);
    if (out || err || ferror(stdout) || ferror(stderr)) return 5;
    return status;
}
