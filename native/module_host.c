/* Standalone CLI. The target supplies the usual C runtime and the initial
 * C locale. Parsing has no mechanism for invoking PePoLa functions. */
static void space(const char **s) {
    while (**s==' ' || **s=='\t' || **s=='\n' || **s=='\r') ++*s;
}
static int accept(const char **s, const char *prefix) {
    space(s);
    size_t len = strlen(prefix);
    if (strncmp(*s,prefix,len)) return 0;
    *s += len;
    return 1;
}
static int digit(char c) { return c>='0' && c<='9'; }
static int decimal(const char **s, word *n) {
    space(s);
    if (!digit(**s) || (**s=='0' && digit((*s)[1]))) return 0;
    word v=0;
    while (digit(**s)) {
        word d=(word)(*(*s)++ - '0');
        if (v > (UINT32_MAX-d)/10) return 0;
        v=v*10+d;
    }
    *n=v;
    return 1;
}
static int digits(const char **s, int allow_zeroes) {
    if (!digit(**s) || (!allow_zeroes && **s=='0' && digit((*s)[1]))) return 0;
    while (digit(**s)) ++*s;
    return 1;
}
static int read_real(const char **s, word *d) {
    const char *start=*s;
    if (**s=='-') ++*s;
    if (!digits(s,0) || **s!='.') return 0;
    ++*s;
    if (!digits(s,1)) return 0;
    if (**s=='e') {
        ++*s;
        if (**s=='-') ++*s;
        if (!digits(s,0)) return 0;
    }
    if (*s-start>64) return 0;
    char *end;
    float f=strtof(start,&end);
    return end==*s && store_real(d,f)==PPM_SUCCESS;
}
static int read_text(const char **s, word *d) {
    if (!accept(s,"\"")) return 0;
    word length=0, pos=0, ch;
    while (**s!='"') {
        unsigned char c=(unsigned char)*(*s)++;
        if (c<32 || length==PP_TEXT_MAX) return 0;
        if (c=='\\') {
            c=(unsigned char)*(*s)++;
            switch (c) {
            case '\\': case '"': break;
            case 'n': c='\n'; break;
            case 'r': c='\r'; break;
            case 't': c='\t'; break;
            default: return 0;
            }
        }
        d[++length]=c;
    }
    ++*s;
    d[0]=length;
    while (pos<length) if (next_scalar(d,&pos,&ch)!=1) return 0;
    return 1;
}

static int read_value(const char **s, word id, word *d) {
    descriptor t=types[id];
    space(s);
    switch (t.tag) {
    case PPM_U32: return decimal(s,d);
    case PPM_U8: {
        int wrap=accept(s,"u8");
        if (wrap && !accept(s,"(")) return 0;
        return decimal(s,d) && *d<=255 && (!wrap || accept(s,")"));
    }
    case PPM_I32: {
        int wrap=accept(s,"i32");
        if (wrap && !accept(s,"(")) return 0;
        space(s);
        int negative=**s=='-';
        if (negative) ++*s;
        if (!digit(**s) || !decimal(s,d)) return 0;
        if (negative) {
            if (!*d || *d>UINT32_C(2147483648)) return 0;
            *d=0u-*d;
        } else if (*d>INT32_MAX) return 0;
        return !wrap || accept(s,")");
    }
    case PPM_F32: return read_real(s,d);
    case PPM_TEXT: return read_text(s,d);
    case PPM_BOOL_VALUE:
        if (accept(s,"true")) { *d=1; return 1; }
        *d=0; return accept(s,"false");
    case PPM_UNIT: return accept(s,"unit");
    case PPM_BYTES:
        if (!accept(s,"[")) return 0;
        for (word i=0;i<t.count;++i) {
            if ((i && !accept(s,",")) || !decimal(s,d+i) || d[i]>255) return 0;
        }
        return accept(s,"]");
    case PPM_OPTION:
        if (accept(s,"none")) return 1;
        if (!accept(s,"some") || !accept(s,"(")) return 0;
        *d=1;
        return read_value(s,refs[t.base],d+1) && accept(s,")");
    case PPM_RESULT:
        if (accept(s,"ok")) *d=1;
        else if (!accept(s,"err")) return 0;
        if (!accept(s,"(")) return 0;
        return read_value(s,refs[t.base+!*d],d+1) && accept(s,")");
    case PPM_VARIANT:
        if (!accept(s,t.name) || !accept(s,"(")) return 0;
        for (word i=0;i<t.count;++i) {
            const char *look=*s;
            if (accept(&look,labels[t.base+i]) && accept(&look,")")) {
                *s=look; *d=i; return 1;
            }
        }
        return 0;
    case PPM_LIST: case PPM_RECORD:
        if (!accept(s,t.name) || !accept(s,"(")) return 0;
        for (word i=0;i<t.count;++i) {
            word elem=refs[t.base+(t.tag==PPM_LIST?0:i)];
            if ((i && !accept(s,",")) || !read_value(s,elem,d)) return 0;
            d+=types[elem].width;
        }
        return accept(s,")");
    case PPM_BUF:
        return 0;
    }
    return 0;
}

/* The --json envelope contains one canonical value string. Escape the inner
 * literal once for PePoLa and again for the outer JSON string. */
static void out_char(unsigned char ch, int json) {
    if (json && (ch=='"' || ch=='\\')) putchar('\\');
    putchar(ch);
}
static void show_text(const word *s,int json) {
    out_char('"',json);
    for (word i=1;i<=*s;++i) {
        unsigned char ch=(unsigned char)s[i];
        if (ch=='"' || ch=='\\' || ch=='\n' || ch=='\r' || ch=='\t') {
            out_char('\\',json);
            if (ch=='\n') ch='n';
            else if (ch=='\r') ch='r';
            else if (ch=='\t') ch='t';
        }
        out_char(ch,json);
    }
    out_char('"',json);
}
static void show_real(float v) {
    if (v>=-16777216.0f && v<=16777216.0f && (float)(int32_t)v==v) {
        printf("%.1f",(double)v);
        return;
    }
    char buf[32];
    snprintf(buf,sizeof buf,"%.8e",(double)v);
    char *end=strchr(buf,'e');
    int exponent=atoi(end+1);
    while (end>buf+1 && end[-1]=='0' && end[-2]!='.') --end;
    *end=0;
    fputs(buf,stdout);
    if (exponent) printf("e%d",exponent);
}
static void show(word id,const word *v,int json) {
    descriptor t=types[id];
    switch (t.tag) {
    case PPM_U8: printf("u8(%" PRIu32 ")",*v); break;
    case PPM_U32: printf("%" PRIu32,*v); break;
    case PPM_I32: printf("i32(%" PRId64 ")",signed_value(*v)); break;
    case PPM_F32: show_real(real(*v)); break;
    case PPM_BOOL_VALUE: fputs(*v?"true":"false",stdout); break;
    case PPM_UNIT: fputs("unit",stdout); break;
    case PPM_TEXT: show_text(v,json); break;
    case PPM_BYTES:
        putchar('[');
        for (word i=0;i<t.count;++i) {
            if (i) putchar(',');
            printf("%" PRIu32,v[i]);
        }
        putchar(']');
        break;
    case PPM_OPTION: case PPM_RESULT:
        if (t.tag==PPM_OPTION && !*v) { fputs("none",stdout); break; }
        fputs(t.tag==PPM_OPTION?"some(":*v?"ok(":"err(",stdout);
        show(refs[t.base+!*v],v+1,json);
        putchar(')');
        break;
    case PPM_VARIANT: printf("%s(%s)",t.name,labels[t.base+*v]); break;
    case PPM_LIST: case PPM_RECORD:
        printf("%s(",t.name);
        for (word i=0;i<t.count;++i) {
            if (i) putchar(',');
            word elem=refs[t.base+(t.tag==PPM_LIST?0:i)];
            show(elem,v,json);
            v+=types[elem].width;
        }
        putchar(')');
        break;
    case PPM_BUF:
        printf("byte_buf(%" PRIu32 ")",*v);
        break;
    }
}

static int error_input(int json, int usage, const char *message) {
    if (json)
        printf("{" PP_META "\"ok\":false,\"code\":\"%s\",\"stage\":\"%s\",\"message\":\"%s\"}\n",
               usage?"usage":"input",usage?"cli":"arguments",message);
    else fprintf(stderr,"%s\n",message);
    return 2;
}

static int report_result(int json, const state *s) {
    if (!s->error) {
        if (json) printf("{" PP_META "\"ok\":true,\"symbol\":\"%s\",\"type\":\"%s\",\"value\":\"",PP_NAME,PP_RETURN_NAME);
        show(PP_RETURN,s->m+PP_RESULT_CELL,json);
        if (json) printf("\",\"steps\":%" PRIu32 "}",s->steps);
        putchar('\n');
        return 0;
    }
    static const char *codes[]={"","trap.overflow","trap.divide_zero","trap.domain",
                                "trap.nonfinite","trap.capacity","L001"};
    const char *code=codes[s->error];
    point p=points[s->site];
    if (json) {
        printf("{" PP_META "\"ok\":false,\"code\":\"%s\",\"stage\":\"eval\",\"symbol\":\"%s\",\"path\":%s,"
               "\"span\":[%" PRIu32 ",%" PRIu32 "],\"source_span\":[%" PRIu32 ",%" PRIu32 "],"
               "\"steps\":%" PRIu32,code,p.symbol,p.path,p.start,p.end,p.raw_start,p.raw_end,s->steps);
#ifdef PP_HAS_RESOURCES
        uint64_t live_ids[PP_MAX_FILES + PP_MAX_BUFS];
        size_t nlive = pp_collect_live_ids(s, live_ids);
        if (nlive) {
            fputs(",\"aborted\":true,\"aborted_identities\":[", stdout);
            for (size_t i = 0; i < nlive; ++i) {
                if (i) putchar(',');
                printf("%" PRIu64, live_ids[i]);
            }
            putchar(']');
        }
#endif
        puts("}");
    } else fprintf(stderr,"%s in %s at %s after %" PRIu32 " steps\n",code,p.symbol,p.path,s->steps);
    return s->error==PPM_EXHAUSTED?4:3;
}

/* One canonical UTF-8 value per line. Keep large CLI buffers out of the
 * compiled program's execution state and release them on every exit. */
static int stream_failure(int json) {
    if (json) puts("{" PP_META "\"ok\":false,\"code\":\"H001\",\"stage\":\"io\","
                   "\"message\":\"could not read or buffer standard input\"}");
    else fputs("H001 [io] could not read or buffer standard input\n",stderr);
    return 5;
}

static int pp_valid_argument(const unsigned char *p);
static int stream_inputs(state *s, int count, const char **message) {
    size_t capacity=1024;
    char *text=malloc(capacity);
    if (!text) return -1;
    int status=0;
    for (int i=0;i<count;++i) {
        size_t n=0;
        int c;
        while ((c=fgetc(stdin))!=EOF && c!='\n') {
            if (!c || n>PP_VALUE_MAX) goto done;
            if (n+1>=capacity) {
                capacity*=2;
                if (capacity>PP_VALUE_MAX+2) capacity=PP_VALUE_MAX+2;
                char *larger=realloc(text,capacity);
                if (!larger) { status=-1; goto done; }
                text=larger;
            }
            text[n++]=(char)c;
        }
        if (c=='\n' && n && text[n-1]=='\r') --n;
        if ((!n && c==EOF) || n>PP_VALUE_MAX) goto done;
        text[n]=0;
        if (!pp_valid_argument((const unsigned char *)text)) goto done;
        const char *p=text;
        if (!read_value(&p,inputs[i],s->m+locations[i])) {
            *message=pp_expected[i];
            goto done;
        }
        space(&p);
        if (*p) {
            *message=pp_expected[i];
            goto done;
        }
    }
    status=fgetc(stdin)==EOF;
done:
    free(text);
    return ferror(stdin)?-1:status;
}

static int pp_cli(int argc, char **argv) {
    static state storage;
    state *s=&storage;
    s->fuel=PP_FUEL;
#ifdef PP_HAS_RESOURCES
    pp_res_init(s);
    int seen_max_bytes=0, seen_fixture=0;
    const char *fixture_path=NULL;
#endif
    int json=0, positional=0, seen_fuel=0, use_stdin=0, invalid=0;
    const char *args[PP_ARITY+1];
    int count=0;
    for (int i=1;i<argc;++i) {
        const char *arg=argv[i];
        if (!positional && arg[0]=='-' && arg[1]) {
            if (!strcmp(arg,"--")) positional=1;
            else if (!strcmp(arg,"--stdin") && !use_stdin) use_stdin=1;
            else if (!strcmp(arg,"--json")) { if (json) invalid=1; json=1; }
            else if (!strcmp(arg,"--fuel") && i+1<argc && !seen_fuel) {
                const char *p=argv[i+1];
                seen_fuel=1;
                if (!digit(*p) || !decimal(&p,&s->fuel) || *p) invalid=1;
                else ++i;
#ifdef PP_HAS_RESOURCES
            } else if (!strcmp(arg,"--resource-trace") && !s->res.trace) {
                s->res.trace=1;
            } else if (!strcmp(arg,"--max-bytes") && i+1<argc && !seen_max_bytes) {
                const char *p=argv[i+1];
                word lim=0;
                seen_max_bytes=1;
                if (!digit(*p) || !decimal(&p,&lim) || *p) invalid=1;
                else { s->res.max_bytes=lim<1048576u?lim:1048576u; ++i; }
            } else if (!strcmp(arg,"--read-file") && i+1<argc) {
                const char *spec=argv[++i];
                const char *eq=strchr(spec,'=');
                if (!eq || !eq[1] || eq==spec) invalid=1;
                else {
                    char num[16];
                    size_t nlen=(size_t)(eq-spec);
                    word slot=0;
                    if (nlen>=sizeof num) invalid=1;
                    else {
                        memcpy(num,spec,nlen); num[nlen]=0;
                        if (!pp_parse_u32_strict(num,&slot) || slot>=PP_MAX_FILES || s->res.read_paths[slot]) invalid=1;
                        else s->res.read_paths[slot]=eq+1;
                    }
                }
            } else if (!strcmp(arg,"--io-fixture") && i+1<argc && !seen_fixture) {
                seen_fixture=1;
                fixture_path=argv[++i];
                if (!*fixture_path) invalid=1;
#endif
            } else invalid=1;
        } else if (count<=PP_ARITY) args[count++]=arg;
    }
    if (invalid || (use_stdin && count))
        return error_input(json,1,"expected [--fuel N] [--json] [--stdin | arguments]");
#ifdef PP_HAS_RESOURCES
    if (fixture_path) {
        int loaded=pp_load_fixture(s,fixture_path);
        if (loaded==-2) {
            pp_supervisor_teardown(s);
            if (json) puts("{" PP_META "\"ok\":false,\"code\":\"L001\",\"stage\":\"io\",\"message\":\"io fixture exceeds 65535 bytes\"}");
            else fputs("L001 [io] io fixture exceeds 65535 bytes\n",stderr);
            return 4;
        }
        if (loaded<0) {
            pp_supervisor_teardown(s);
            if (json) puts("{" PP_META "\"ok\":false,\"code\":\"H001\",\"stage\":\"io\",\"message\":\"cannot open io fixture\"}");
            else fputs("H001 [io] cannot open io fixture\n",stderr);
            return 5;
        }
        if (!loaded) {
            pp_supervisor_teardown(s);
            return error_input(json,0,"invalid io fixture");
        }
    }
#endif
    if (use_stdin) {
#ifdef _WIN32
        /* The CRT's text mode can convert an embedded Ctrl-Z to end of input. */
        if (_setmode(_fileno(stdin), _O_BINARY) == -1) {
#ifdef PP_HAS_RESOURCES
            pp_supervisor_teardown(s);
#endif
            return stream_failure(json);
        }
#endif
        const char *message="expected one UTF-8 line per argument, each at most 16 MiB";
        int ok=stream_inputs(s,PP_ARITY,&message);
        if (ok<0) {
#ifdef PP_HAS_RESOURCES
            pp_supervisor_teardown(s);
#endif
            return stream_failure(json);
        }
        if (!ok) {
#ifdef PP_HAS_RESOURCES
            pp_supervisor_teardown(s);
#endif
            return error_input(json,0,message);
        }
    } else if (count!=PP_ARITY) {
#ifdef PP_HAS_RESOURCES
        pp_supervisor_teardown(s);
#endif
        return error_input(json,0,"wrong argument count");
    }
    for (int i=0;i<count;++i) {
        const char *p=args[i];
        if (strlen(p)>PP_VALUE_MAX || !read_value(&p,inputs[i],s->m+locations[i])) {
#ifdef PP_HAS_RESOURCES
            pp_supervisor_teardown(s);
#endif
            return error_input(json,0,pp_expected[i]);
        }
        space(&p);
        if (*p) {
#ifdef PP_HAS_RESOURCES
            pp_supervisor_teardown(s);
#endif
            return error_input(json,0,pp_expected[i]);
        }
    }
    PP_ENTRY(s);
    int code=report_result(json,s);
#ifdef PP_HAS_RESOURCES
    if (!s->error) pp_release_value(s,PP_RETURN,s->m+PP_RESULT_CELL);
    pp_supervisor_teardown(s);
#endif
    return code;
}
