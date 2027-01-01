/* PePoLa Phase 5 C11 runtime for bounded byte buffers, scoped OS/fixture file
 * handles, per-identity conservation events, and supervisor abort teardown. */

static const char *const pp_io_errors[] = {
    "open_denied", "open_failed", "read_failed", "close_failed",
    "close_uncertain", "cancelled", "alloc_failed", "quota_exceeded"
};

enum {
    PP_ERR_OPEN_DENIED = 0,
    PP_ERR_OPEN_FAILED = 1,
    PP_ERR_READ_FAILED = 2,
    PP_ERR_CLOSE_FAILED = 3,
    PP_ERR_CLOSE_UNCERTAIN = 4,
    PP_ERR_CANCELLED = 5,
    PP_ERR_ALLOC_FAILED = 6,
    PP_ERR_QUOTA_EXCEEDED = 7
};

static int pp_find_io_error(const char *name, word *out) {
    for (word i = 0; i < 8; ++i) {
        if (!strcmp(name, pp_io_errors[i])) {
            *out = i;
            return 1;
        }
    }
    return 0;
}

static void pp_res_init(state *s) {
    s->res.next_id = 1;
    s->res.max_bytes = 1048576u;
}

static void pp_res_emit_raw(const state *s, const char *body) {
    if (s->res.trace) {
        fprintf(stderr, "{" PP_META "%s}\n", body);
    }
}

static int pp_buf_new(state *s, word cap, word *out_slot, word *out_err) {
    if (cap > 1048576u || cap > s->res.max_bytes - s->res.live_bytes) {
        char msg[160];
        snprintf(msg, sizeof msg,
                 "\"event\":\"buf_alloc_fail\",\"bytes\":%" PRIu32 ",\"error\":\"%s\"",
                 cap, pp_io_errors[PP_ERR_QUOTA_EXCEEDED]);
        pp_res_emit_raw(s, msg);
        *out_err = PP_ERR_QUOTA_EXCEEDED;
        return 0;
    }
    int slot = -1;
    for (int i = 0; i < PP_MAX_BUFS; ++i) {
        if (!s->res.bufs[i].live) { slot = i; break; }
    }
    if (slot < 0) {
        char msg[160];
        snprintf(msg, sizeof msg,
                 "\"event\":\"buf_alloc_fail\",\"bytes\":%" PRIu32 ",\"error\":\"%s\"",
                 cap, pp_io_errors[PP_ERR_QUOTA_EXCEEDED]);
        pp_res_emit_raw(s, msg);
        *out_err = PP_ERR_QUOTA_EXCEEDED;
        return 0;
    }
    ++s->res.alloc_attempts;
    if (s->res.fail_alloc_at && s->res.alloc_attempts == s->res.fail_alloc_at) {
        char msg[160];
        snprintf(msg, sizeof msg,
                 "\"event\":\"buf_alloc_fail\",\"bytes\":%" PRIu32 ",\"error\":\"%s\"",
                 cap, pp_io_errors[PP_ERR_ALLOC_FAILED]);
        pp_res_emit_raw(s, msg);
        *out_err = PP_ERR_ALLOC_FAILED;
        return 0;
    }
    size_t nbytes = cap ? (size_t)cap : 1u;
    uint8_t *ptr = (uint8_t *)malloc(nbytes);
    if (!ptr) {
        char msg[160];
        snprintf(msg, sizeof msg,
                 "\"event\":\"buf_alloc_fail\",\"bytes\":%" PRIu32 ",\"error\":\"%s\"",
                 cap, pp_io_errors[PP_ERR_ALLOC_FAILED]);
        pp_res_emit_raw(s, msg);
        *out_err = PP_ERR_ALLOC_FAILED;
        return 0;
    }
    memset(ptr, 0, nbytes);
    uint64_t id = s->res.next_id++;
    s->res.live_bytes += cap;
    if (s->res.live_bytes > s->res.peak_bytes) s->res.peak_bytes = s->res.live_bytes;
    s->res.bufs[slot].id = id;
    s->res.bufs[slot].ptr = ptr;
    s->res.bufs[slot].len = 0;
    s->res.bufs[slot].cap = cap;
    s->res.bufs[slot].live = 1;
    char msg[200];
    snprintf(msg, sizeof msg,
             "\"event\":\"buf_alloc\",\"id\":%" PRIu64 ",\"bytes\":%" PRIu32
             ",\"live_bytes\":%" PRIu32 ",\"peak_bytes\":%" PRIu32,
             id, cap, s->res.live_bytes, s->res.peak_bytes);
    pp_res_emit_raw(s, msg);
    *out_slot = (word)slot;
    return 1;
}

static word pp_buf_len(const state *s, word slot) {
    return s->res.bufs[slot].len;
}

static word pp_buf_cap(const state *s, word slot) {
    return s->res.bufs[slot].cap;
}

static void pp_buf_at(const state *s, word slot, word index, word *dst) {
    const pp_buf_entry *b = &s->res.bufs[slot];
    if (index < b->len) {
        dst[0] = 1;
        dst[1] = b->ptr[index];
    } else {
        dst[0] = 0;
        dst[1] = 0;
    }
}

static word pp_buf_push(state *s, word slot, word byte) {
    pp_buf_entry *b = &s->res.bufs[slot];
    if (b->len >= b->cap) return 0;
    b->ptr[b->len++] = (uint8_t)byte;
    return 1;
}

static word pp_buf_set(state *s, word slot, word index, word byte) {
    pp_buf_entry *b = &s->res.bufs[slot];
    if (index >= b->len) return 0;
    b->ptr[index] = (uint8_t)byte;
    return 1;
}

static void pp_buf_free(state *s, word slot) {
    pp_buf_entry *b = &s->res.bufs[slot];
    if (!b->live) return;
    uint64_t id = b->id;
    word cap = b->cap;
    free(b->ptr);
    b->ptr = NULL;
    b->live = 0;
    b->len = 0;
    b->cap = 0;
    s->res.live_bytes -= cap;
    char msg[200];
    snprintf(msg, sizeof msg,
             "\"event\":\"buf_free\",\"id\":%" PRIu64 ",\"bytes\":%" PRIu32
             ",\"live_bytes\":%" PRIu32 ",\"peak_bytes\":%" PRIu32,
             id, cap, s->res.live_bytes, s->res.peak_bytes);
    pp_res_emit_raw(s, msg);
}

static void pp_release_value(state *s, word type_id, const word *v) {
    descriptor t = types[type_id];
    switch (t.tag) {
    case PPM_BUF:
        pp_buf_free(s, *v);
        break;
    case PPM_OPTION:
        if (*v) pp_release_value(s, refs[t.base], v + 1);
        break;
    case PPM_RESULT:
        pp_release_value(s, refs[t.base + !*v], v + 1);
        break;
    case PPM_RECORD: {
        word offsets[64];
        word off = 0;
        for (word i = 0; i < t.count; ++i) {
            offsets[i] = off;
            off += types[refs[t.base + i]].width;
        }
        for (word i = t.count; i > 0; --i) {
            pp_release_value(s, refs[t.base + i - 1], v + offsets[i - 1]);
        }
        break;
    }
    default:
        break;
    }
}

#ifdef _WIN32
static int pp_open_os_regular(const char *path, int follow_links, HANDLE *out_handle) {
    int wlen = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, path, -1, NULL, 0);
    if (wlen <= 0 || wlen > 32768) return 0;
    wchar_t *wpath = (wchar_t *)malloc((size_t)wlen * sizeof(wchar_t));
    if (!wpath) return 0;
    if (!MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, path, -1, wpath, wlen)) {
        free(wpath);
        return 0;
    }
    DWORD flags = follow_links ? FILE_ATTRIBUTE_NORMAL : FILE_FLAG_OPEN_REPARSE_POINT;
    HANDLE h = CreateFileW(
        wpath, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
        NULL, OPEN_EXISTING, flags, NULL);
    free(wpath);
    if (h == INVALID_HANDLE_VALUE) return 0;
    BY_HANDLE_FILE_INFORMATION info;
    DWORD reject_mask = follow_links
        ? FILE_ATTRIBUTE_DIRECTORY
        : (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT);
    if (!GetFileInformationByHandle(h, &info) ||
        (info.dwFileAttributes & reject_mask) ||
        GetFileType(h) != FILE_TYPE_DISK) {
        CloseHandle(h);
        return 0;
    }
    *out_handle = h;
    return 1;
}
#else
static int pp_open_os_regular(const char *path, int follow_links, int *out_fd) {
    struct stat before;
    if ((follow_links ? stat(path, &before) : lstat(path, &before)) != 0 ||
        !S_ISREG(before.st_mode)) {
        return 0;
    }
    int flags = O_RDONLY | O_CLOEXEC | O_NONBLOCK | (follow_links ? 0 : O_NOFOLLOW);
    int fd = open(path, flags);
    if (fd < 0) return 0;
    struct stat after;
    if (fstat(fd, &after) != 0 || !S_ISREG(after.st_mode) ||
        before.st_dev != after.st_dev || before.st_ino != after.st_ino) {
        close(fd);
        return 0;
    }
    *out_fd = fd;
    return 1;
}
#endif

static int pp_file_open(state *s, word cap_slot, word *out_slot, word *out_err) {
    word live_files = 0;
    int fslot = -1;
    for (int i = 0; i < PP_MAX_FILES; ++i) {
        if (s->res.files[i].live) ++live_files;
        else if (fslot < 0) fslot = i;
    }
    if (live_files + s->res.recovery_count >= PP_MAX_RECOVERY || fslot < 0) {
        char msg[160];
        snprintf(msg, sizeof msg,
                 "\"event\":\"file_open_fail\",\"slot\":%" PRIu32 ",\"error\":\"%s\"",
                 cap_slot, pp_io_errors[PP_ERR_QUOTA_EXCEEDED]);
        pp_res_emit_raw(s, msg);
        *out_err = PP_ERR_QUOTA_EXCEEDED;
        return 0;
    }
    if (cap_slot >= PP_MAX_FILES) {
        char msg[160];
        snprintf(msg, sizeof msg,
                 "\"event\":\"file_open_fail\",\"slot\":%" PRIu32 ",\"error\":\"%s\"",
                 cap_slot, pp_io_errors[PP_ERR_OPEN_DENIED]);
        pp_res_emit_raw(s, msg);
        *out_err = PP_ERR_OPEN_DENIED;
        return 0;
    }
    pp_file_entry *fe = &s->res.files[fslot];
    memset(fe, 0, sizeof *fe);
    const pp_slot_fixture *sf = &s->res.fixture_slots[cap_slot];
    if (sf->present) {
        if (sf->has_open_error) {
            char msg[160];
            snprintf(msg, sizeof msg,
                     "\"event\":\"file_open_fail\",\"slot\":%" PRIu32 ",\"error\":\"%s\"",
                     cap_slot, pp_io_errors[sf->open_error]);
            pp_res_emit_raw(s, msg);
            *out_err = sf->open_error;
            return 0;
        }
        fe->is_fixture = 1;
        fe->fixture_slot = cap_slot;
    } else if (s->res.read_paths[cap_slot]) {
#ifdef _WIN32
        if (!pp_open_os_regular(s->res.read_paths[cap_slot], 0, &fe->handle)) {
#else
        if (!pp_open_os_regular(s->res.read_paths[cap_slot], 0, &fe->fd)) {
#endif
            char msg[160];
            snprintf(msg, sizeof msg,
                     "\"event\":\"file_open_fail\",\"slot\":%" PRIu32 ",\"error\":\"%s\"",
                     cap_slot, pp_io_errors[PP_ERR_OPEN_FAILED]);
            pp_res_emit_raw(s, msg);
            *out_err = PP_ERR_OPEN_FAILED;
            return 0;
        }
    } else {
        char msg[160];
        snprintf(msg, sizeof msg,
                 "\"event\":\"file_open_fail\",\"slot\":%" PRIu32 ",\"error\":\"%s\"",
                 cap_slot, pp_io_errors[PP_ERR_OPEN_DENIED]);
        pp_res_emit_raw(s, msg);
        *out_err = PP_ERR_OPEN_DENIED;
        return 0;
    }
    uint64_t id = s->res.next_id++;
    fe->id = id;
    fe->live = 1;
    fe->pos = 0;
    char msg[160];
    snprintf(msg, sizeof msg,
             "\"event\":\"file_open\",\"id\":%" PRIu64 ",\"slot\":%" PRIu32,
             id, cap_slot);
    pp_res_emit_raw(s, msg);
    *out_slot = (word)fslot;
    return 1;
}

static void pp_file_read(state *s, word fslot, word bslot, word max_bytes, word *dst) {
    pp_file_entry *fe = &s->res.files[fslot];
    pp_buf_entry *b = &s->res.bufs[bslot];
    int cancelled = s->res.cancelled;
    if (fe->is_fixture && s->res.fixture_slots[fe->fixture_slot].cancel_on_read) cancelled = 1;
    if (cancelled) {
        char msg[128];
        snprintf(msg, sizeof msg, "\"event\":\"file_cancel\",\"id\":%" PRIu64, fe->id);
        pp_res_emit_raw(s, msg);
        dst[0] = 0;
        dst[1] = PP_ERR_CANCELLED;
        return;
    }
    word avail = b->cap - b->len;
    size_t want = max_bytes < avail ? (size_t)max_bytes : (size_t)avail;
    size_t got = 0;
    if (fe->is_fixture) {
        const pp_slot_fixture *sf = &s->res.fixture_slots[fe->fixture_slot];
        if (sf->has_read_error) {
            if (fe->pos >= sf->read_error_after) {
                char msg[160];
                snprintf(msg, sizeof msg,
                         "\"event\":\"file_read_fail\",\"id\":%" PRIu64 ",\"error\":\"%s\"",
                         fe->id, pp_io_errors[sf->read_error]);
                pp_res_emit_raw(s, msg);
                dst[0] = 0;
                dst[1] = sf->read_error;
                return;
            }
            size_t until_err = sf->read_error_after - fe->pos;
            if (want > until_err) want = until_err;
        }
        size_t rem = fe->pos < sf->bytes_len ? sf->bytes_len - fe->pos : 0;
        got = want < rem ? want : rem;
        if (got) {
            memcpy(b->ptr + b->len, sf->bytes + fe->pos, got);
            fe->pos += got;
            b->len += (word)got;
        }
    } else {
        while (got < want) {
#ifdef _WIN32
            DWORD chunk = 0;
            DWORD ask = (DWORD)(want - got);
            if (!ReadFile(fe->handle, b->ptr + b->len + got, ask, &chunk, NULL)) {
                b->len += (word)got;
                fe->pos += got;
                char msg[160];
                snprintf(msg, sizeof msg,
                         "\"event\":\"file_read_fail\",\"id\":%" PRIu64 ",\"error\":\"%s\"",
                         fe->id, pp_io_errors[PP_ERR_READ_FAILED]);
                pp_res_emit_raw(s, msg);
                dst[0] = 0;
                dst[1] = PP_ERR_READ_FAILED;
                return;
            }
            if (chunk == 0) break;
            got += (size_t)chunk;
#else
            ssize_t n = read(fe->fd, b->ptr + b->len + got, want - got);
            if (n < 0) {
                if (errno == EINTR) continue;
                b->len += (word)got;
                fe->pos += got;
                char msg[160];
                snprintf(msg, sizeof msg,
                         "\"event\":\"file_read_fail\",\"id\":%" PRIu64 ",\"error\":\"%s\"",
                         fe->id, pp_io_errors[PP_ERR_READ_FAILED]);
                pp_res_emit_raw(s, msg);
                dst[0] = 0;
                dst[1] = PP_ERR_READ_FAILED;
                return;
            }
            if (n == 0) break;
            got += (size_t)n;
#endif
        }
        b->len += (word)got;
        fe->pos += got;
    }
    char msg[160];
    snprintf(msg, sizeof msg,
             "\"event\":\"file_read\",\"id\":%" PRIu64 ",\"buf_id\":%" PRIu64 ",\"bytes\":%zu",
             fe->id, b->id, got);
    pp_res_emit_raw(s, msg);
    dst[0] = 1;
    dst[1] = (word)got;
}

static int pp_file_close(state *s, word fslot, word *out_err) {
    pp_file_entry *fe = &s->res.files[fslot];
    uint64_t id = fe->id;
    int is_fixture = fe->is_fixture;
    word fix_slot = fe->fixture_slot;
#ifdef _WIN32
    HANDLE handle = fe->handle;
#else
    int fd = fe->fd;
#endif
    /* Mark consumed before inspecting close status so no retry can ever happen. */
    fe->live = 0;
    if (is_fixture) {
        const pp_slot_fixture *sf = &s->res.fixture_slots[fix_slot];
        if (sf->close_uncertain) {
            if (s->res.recovery_count < PP_MAX_RECOVERY) {
                s->res.recovery_ids[s->res.recovery_count++] = id;
            }
            char msg[160];
            snprintf(msg, sizeof msg, "\"event\":\"file_close_uncertain\",\"id\":%" PRIu64, id);
            pp_res_emit_raw(s, msg);
            snprintf(msg, sizeof msg,
                     "\"event\":\"recovery_transfer\",\"id\":%" PRIu64 ",\"recovery_live\":%" PRIu32,
                     id, s->res.recovery_count);
            pp_res_emit_raw(s, msg);
            *out_err = PP_ERR_CLOSE_UNCERTAIN;
            return 0;
        }
        if (sf->has_close_error) {
            char msg[160];
            snprintf(msg, sizeof msg,
                     "\"event\":\"file_close_fail\",\"id\":%" PRIu64 ",\"error\":\"%s\"",
                     id, pp_io_errors[sf->close_error]);
            pp_res_emit_raw(s, msg);
            *out_err = sf->close_error;
            return 0;
        }
    } else {
#ifdef _WIN32
        if (!CloseHandle(handle)) {
            char msg[160];
            snprintf(msg, sizeof msg,
                     "\"event\":\"file_close_fail\",\"id\":%" PRIu64 ",\"error\":\"%s\"",
                     id, pp_io_errors[PP_ERR_CLOSE_FAILED]);
            pp_res_emit_raw(s, msg);
            *out_err = PP_ERR_CLOSE_FAILED;
            return 0;
        }
#else
        if (close(fd) != 0) {
            char msg[160];
            snprintf(msg, sizeof msg,
                     "\"event\":\"file_close_fail\",\"id\":%" PRIu64 ",\"error\":\"%s\"",
                     id, pp_io_errors[PP_ERR_CLOSE_FAILED]);
            pp_res_emit_raw(s, msg);
            *out_err = PP_ERR_CLOSE_FAILED;
            return 0;
        }
#endif
    }
    char msg[128];
    snprintf(msg, sizeof msg, "\"event\":\"file_close\",\"id\":%" PRIu64, id);
    pp_res_emit_raw(s, msg);
    return 1;
}

static void pp_finish_using_file(
    state *s, word fslot, int body_is_failure, word ok_type_id,
    const word *body_val, word *dst, word dst_width
) {
    word c_err = 0;
    int closed_ok = pp_file_close(s, fslot, &c_err);
    clear_words(dst, dst_width);
    if (body_val[0]) {
        if (closed_ok) {
            dst[0] = 1;
            copy_words(dst + 1, body_val + 1, types[ok_type_id].width);
        } else {
            pp_release_value(s, ok_type_id, body_val + 1);
            dst[0] = 0;
            dst[1] = c_err;
            dst[2] = 0;
            dst[3] = 0;
            dst[4] = 0;
        }
    } else {
        dst[0] = 0;
        if (!body_is_failure) {
            dst[1] = body_val[1];
            if (closed_ok) {
                dst[2] = 0;
                dst[3] = 0;
            } else {
                dst[2] = 1;
                dst[3] = c_err;
            }
            dst[4] = 0;
        } else {
            dst[1] = body_val[1];
            if (closed_ok) {
                dst[2] = body_val[2];
                dst[3] = body_val[3];
                dst[4] = body_val[4];
            } else if (!body_val[2]) {
                dst[2] = 1;
                dst[3] = c_err;
                dst[4] = body_val[4];
            } else {
                dst[2] = 1;
                dst[3] = body_val[3];
                dst[4] = body_val[4] == UINT32_MAX ? UINT32_MAX : body_val[4] + 1;
            }
        }
    }
}

static size_t pp_collect_live_ids(const state *s, uint64_t *ids) {
    size_t n = 0;
    for (int i = 0; i < PP_MAX_FILES; ++i) {
        if (s->res.files[i].live) ids[n++] = s->res.files[i].id;
    }
    for (int i = 0; i < PP_MAX_BUFS; ++i) {
        if (s->res.bufs[i].live) ids[n++] = s->res.bufs[i].id;
    }
    for (size_t i = 0; i < n; ++i) {
        for (size_t j = i + 1; j < n; ++j) {
            if (ids[j] < ids[i]) {
                uint64_t t = ids[i]; ids[i] = ids[j]; ids[j] = t;
            }
        }
    }
    return n;
}

static void pp_supervisor_teardown(state *s) {
    uint64_t ids[PP_MAX_FILES + PP_MAX_BUFS];
    size_t n = pp_collect_live_ids(s, ids);
    if (n && s->res.trace) {
        fprintf(stderr, "{" PP_META "\"event\":\"abort_halt\",\"identities\":[");
        for (size_t i = 0; i < n; ++i) {
            if (i) fputc(',', stderr);
            fprintf(stderr, "%" PRIu64, ids[i]);
        }
        fputs("]}\n", stderr);
    }
    for (size_t k = 0; k < n; ++k) {
        uint64_t target = ids[k];
        int done = 0;
        for (int i = 0; i < PP_MAX_FILES && !done; ++i) {
            if (s->res.files[i].live && s->res.files[i].id == target) {
                if (!s->res.files[i].is_fixture) {
#ifdef _WIN32
                    CloseHandle(s->res.files[i].handle);
#else
                    close(s->res.files[i].fd);
#endif
                }
                s->res.files[i].live = 0;
                char msg[128];
                snprintf(msg, sizeof msg,
                         "\"event\":\"supervisor_reclaim\",\"kind\":\"file\",\"id\":%" PRIu64,
                         target);
                pp_res_emit_raw(s, msg);
                done = 1;
            }
        }
        for (int i = 0; i < PP_MAX_BUFS && !done; ++i) {
            if (s->res.bufs[i].live && s->res.bufs[i].id == target) {
                word cap = s->res.bufs[i].cap;
                free(s->res.bufs[i].ptr);
                s->res.bufs[i].ptr = NULL;
                s->res.bufs[i].live = 0;
                s->res.live_bytes -= cap;
                char msg[160];
                snprintf(msg, sizeof msg,
                         "\"event\":\"supervisor_reclaim\",\"kind\":\"buf\",\"id\":%" PRIu64
                         ",\"bytes\":%" PRIu32,
                         target, cap);
                pp_res_emit_raw(s, msg);
                done = 1;
            }
        }
    }
    for (int i = 0; i < PP_MAX_FILES; ++i) {
        free(s->res.fixture_slots[i].bytes);
        s->res.fixture_slots[i].bytes = NULL;
    }
}

static int pp_hex_digit(char c, uint8_t *out) {
    if (c >= '0' && c <= '9') { *out = (uint8_t)(c - '0'); return 1; }
    if (c >= 'a' && c <= 'f') { *out = (uint8_t)(c - 'a' + 10); return 1; }
    if (c >= 'A' && c <= 'F') { *out = (uint8_t)(c - 'A' + 10); return 1; }
    return 0;
}

static char *pp_trim(char *s) {
    while (*s == ' ' || *s == '\t' || *s == '\r' || *s == '\n') ++s;
    size_t n = strlen(s);
    while (n && (s[n - 1] == ' ' || s[n - 1] == '\t' || s[n - 1] == '\r' || s[n - 1] == '\n')) {
        s[--n] = 0;
    }
    return s;
}

static int pp_parse_u32_strict(const char *s, word *out) {
    if (!*s || (*s == '0' && s[1])) return 0;
    word v = 0;
    for (; *s; ++s) {
        if (*s < '0' || *s > '9') return 0;
        word d = (word)(*s - '0');
        if (v > (UINT32_MAX - d) / 10) return 0;
        v = v * 10 + d;
    }
    *out = v;
    return 1;
}

static int pp_valid_utf8(const uint8_t *s, size_t n) {
    size_t i = 0;
    while (i < n) {
        uint8_t b0 = s[i];
        if (b0 == 0) return 0;
        if (b0 < 0x80u) {
            ++i;
        } else if (b0 >= 0xC2u && b0 <= 0xDFu) {
            if (i + 1 >= n || (s[i + 1] & 0xC0u) != 0x80u) return 0;
            i += 2;
        } else if (b0 >= 0xE0u && b0 <= 0xEFu) {
            if (i + 2 >= n) return 0;
            uint8_t b1 = s[i + 1], b2 = s[i + 2];
            if ((b1 & 0xC0u) != 0x80u || (b2 & 0xC0u) != 0x80u) return 0;
            if (b0 == 0xE0u && b1 < 0xA0u) return 0;
            if (b0 == 0xEDu && b1 >= 0xA0u) return 0;
            i += 3;
        } else if (b0 >= 0xF0u && b0 <= 0xF4u) {
            if (i + 3 >= n) return 0;
            uint8_t b1 = s[i + 1], b2 = s[i + 2], b3 = s[i + 3];
            if ((b1 & 0xC0u) != 0x80u || (b2 & 0xC0u) != 0x80u || (b3 & 0xC0u) != 0x80u) return 0;
            if (b0 == 0xF0u && b1 < 0x90u) return 0;
            if (b0 == 0xF4u && b1 >= 0x90u) return 0;
            i += 4;
        } else {
            return 0;
        }
    }
    return 1;
}

static int pp_load_fixture(state *s, const char *path) {
    char *raw = (char *)malloc(65537u);
    if (!raw) return -1;
    size_t n = 0;
    int read_ok = 1;
#ifdef _WIN32
    HANDLE h = INVALID_HANDLE_VALUE;
    if (!pp_open_os_regular(path, 1, &h)) { free(raw); return -1; }
    while (n < 65536u) {
        DWORD chunk = 0;
        if (!ReadFile(h, raw + n, (DWORD)(65536u - n), &chunk, NULL)) { read_ok = 0; break; }
        if (chunk == 0) break;
        n += (size_t)chunk;
    }
    CloseHandle(h);
#else
    int fd = -1;
    if (!pp_open_os_regular(path, 1, &fd)) { free(raw); return -1; }
    while (n < 65536u) {
        ssize_t r = read(fd, raw + n, 65536u - n);
        if (r < 0) {
            if (errno == EINTR) continue;
            read_ok = 0;
            break;
        }
        if (r == 0) break;
        n += (size_t)r;
    }
    close(fd);
#endif
    if (!read_ok) { free(raw); return -1; }
    if (n > 65535u) { free(raw); return -2; }
    if (!pp_valid_utf8((const uint8_t *)raw, n)) { free(raw); return 0; }
    raw[n] = 0;
    int active = -1;
    int ok = 1;
    char *p = raw;
    while (*p && ok) {
        char *nl = strchr(p, '\n');
        if (nl) *nl = 0;
        char *line = pp_trim(p);
        if (*line && *line != '#') {
            char *eq = strchr(line, '=');
            if (!eq) { ok = 0; break; }
            *eq = 0;
            char *key = pp_trim(line);
            char *val = pp_trim(eq + 1);
            if (!strcmp(key, "fail_alloc_at")) {
                word v = 0;
                if (!pp_parse_u32_strict(val, &v) || v == 0) { ok = 0; break; }
                s->res.fail_alloc_at = v;
            } else if (!strcmp(key, "cancel")) {
                if (!strcmp(val, "1") || !strcmp(val, "true")) s->res.cancelled = 1;
                else if (!strcmp(val, "0") || !strcmp(val, "false")) s->res.cancelled = 0;
                else { ok = 0; break; }
            } else if (!strcmp(key, "slot")) {
                word v = 0;
                if (!pp_parse_u32_strict(val, &v) || v >= PP_MAX_FILES) { ok = 0; break; }
                active = (int)v;
                s->res.fixture_slots[active].present = 1;
            } else {
                if (active < 0) { ok = 0; break; }
                pp_slot_fixture *sf = &s->res.fixture_slots[active];
                if (!strcmp(key, "bytes_hex")) {
                    size_t len = strlen(val);
                    if (len % 2 != 0) { ok = 0; break; }
                    free(sf->bytes);
                    sf->bytes_len = len / 2;
                    sf->bytes = sf->bytes_len ? (uint8_t *)malloc(sf->bytes_len) : NULL;
                    if (sf->bytes_len && !sf->bytes) { ok = -1; break; }
                    for (size_t i = 0; i < sf->bytes_len; ++i) {
                        uint8_t hi = 0, lo = 0;
                        if (!pp_hex_digit(val[2 * i], &hi) || !pp_hex_digit(val[2 * i + 1], &lo)) {
                            ok = 0; break;
                        }
                        sf->bytes[i] = (uint8_t)((hi << 4) | lo);
                    }
                } else if (!strcmp(key, "open_error")) {
                    if (!pp_find_io_error(val, &sf->open_error)) { ok = 0; break; }
                    sf->has_open_error = 1;
                } else if (!strcmp(key, "read_error")) {
                    if (!pp_find_io_error(val, &sf->read_error)) { ok = 0; break; }
                    sf->has_read_error = 1;
                } else if (!strcmp(key, "read_error_after")) {
                    word v = 0;
                    if (!pp_parse_u32_strict(val, &v)) { ok = 0; break; }
                    sf->read_error_after = v;
                } else if (!strcmp(key, "close_error")) {
                    if (!pp_find_io_error(val, &sf->close_error)) { ok = 0; break; }
                    sf->has_close_error = 1;
                } else if (!strcmp(key, "close_uncertain")) {
                    if (!strcmp(val, "1") || !strcmp(val, "true")) sf->close_uncertain = 1;
                    else if (!strcmp(val, "0") || !strcmp(val, "false")) sf->close_uncertain = 0;
                    else { ok = 0; break; }
                } else if (!strcmp(key, "cancel_on_read")) {
                    if (!strcmp(val, "1") || !strcmp(val, "true")) sf->cancel_on_read = 1;
                    else if (!strcmp(val, "0") || !strcmp(val, "false")) sf->cancel_on_read = 0;
                    else { ok = 0; break; }
                } else {
                    ok = 0;
                    break;
                }
            }
        }
        if (!nl) break;
        p = nl + 1;
    }
    free(raw);
    return ok;
}
