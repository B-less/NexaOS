/* NexaLang runtime v0.2. Included at the top of every generated program.
 *
 * Memory: strings and lists are reference counted. A value is freed the
 * moment its last owner lets go; there is no garbage collector and no
 * pause. Lists are values: copying one shares it until one copy is
 * changed, and then that copy is made private (copy-on-write).
 * Counts are not atomic: NexaLang 0.2 programs are single-threaded.
 *
 * Every check that can fail stops the program with a plain message
 * (file and line), never undefined behaviour. */
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>
#include <math.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <signal.h>
#include <sys/resource.h>

#define NX_RT static inline __attribute__((unused))

/* nexac refuses functions that always call themselves (with a message);
   the C compiler's own, different analysis of the same thing must never
   turn into "the C compiler failed". Running out of stack is reported
   by nx_on_segv below. All the hardened flags stay. */
#if defined(__clang__)
#pragma clang diagnostic ignored "-Winfinite-recursion"
#elif defined(__GNUC__) && __GNUC__ >= 12
#pragma GCC diagnostic ignored "-Winfinite-recursion"
#endif

typedef void (*nx_efn)(void *);
/* rc is NULL for text that lives forever (literals, program arguments). */
typedef struct { const char *p; int64_t len; int64_t *rc; } nx_str;
typedef struct {
    int64_t rc, len, cap, esz;
    unsigned char *data;
    nx_efn retain, release; /* per element; NULL when elements own nothing */
} nx_arr;
typedef struct { bool has; int64_t v; } nx_M_i;
typedef struct { bool has; double v; } nx_M_f;
typedef struct { bool has; nx_str v; } nx_M_s;
/* !T results: ok, the value (when ok), the error message (when not). */
typedef struct { bool ok; nx_str v; nx_str e; } nx_R_s;
typedef struct { bool ok; nx_str e; } nx_R_v;
typedef struct { bool ok; nx_arr *v; nx_str e; } nx_R_Ls;

static int nx_argc;
static char **nx_argv;
static int64_t nx_live; /* blocks currently allocated (for the leak check) */

/* Source files, by index; a location is index * 1000000 + line. */
static const char *const nx_files[] = { NX_FILES };
static const bool nx_std_files[] = { NX_STD_FILES };
/* Where the program last called into a standard module: a runtime error
   inside one is reported there, in the program's own file. */
__attribute__((unused)) static int nx_user_loc;

__attribute__((noreturn, format(printf, 2, 3), unused))
static void nx_trap(int loc, const char *fmt, ...) {
    va_list ap;
    if (nx_std_files[loc / 1000000] && nx_user_loc > 0) loc = nx_user_loc;
    int line = loc % 1000000;
    const char *file = nx_files[loc / 1000000];
    fflush(stdout);
    if (line > 0) fprintf(stderr, "nexa: runtime error in %s at line %d: ", file, line);
    else fprintf(stderr, "nexa: runtime error in %s: ", file);
    va_start(ap, fmt);
    vfprintf(stderr, fmt, ap);
    va_end(ap);
    fputc('\n', stderr);
    exit(1);
}

/* Running out of stack (a function calling itself too deeply) is a
   runtime error with a message, not a silent crash. The handler runs on
   its own small stack and only uses async-signal-safe calls. Any other
   crash is left alone (it's a bug in the runtime, not the program). */
static uintptr_t nx_stack_top; /* roughly where main's stack starts */
static size_t nx_stack_size;
static void nx_on_segv(int sig, siginfo_t *si, void *ctx) {
    (void)ctx;
    uintptr_t a = (uintptr_t)si->si_addr;
    if (nx_stack_top && a < nx_stack_top && nx_stack_top - a <= nx_stack_size + ((size_t)1 << 20)) {
        static const char a1[] = "nexa: runtime error in ";
        static const char a2[] = ": the program ran out of stack space (a function called itself too many times)\n";
        ssize_t w = write(2, a1, sizeof a1 - 1);
        w = write(2, nx_files[0], strlen(nx_files[0])); /* the program's main file */
        w = write(2, a2, sizeof a2 - 1);
        (void)w;
        _exit(1);
    }
    signal(sig, SIG_DFL); /* fault again, the normal way */
}
static void nx_init(void) {
    /* `nexac run` asks for output line by line (0.8): someone is watching
       it, maybe through a pipe (a code editor's output view), not only
       when 4 KB have piled up or the program ends */
    const char *lines = getenv("NEXALANG_LINE_OUTPUT");
    if (lines && strcmp(lines, "1") == 0) setvbuf(stdout, NULL, _IOLBF, 0);
    static char alt[65536];
    stack_t ss;
    memset(&ss, 0, sizeof ss);
    ss.ss_sp = alt;
    ss.ss_size = sizeof alt;
    if (sigaltstack(&ss, NULL) != 0) return;
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sa.sa_sigaction = nx_on_segv;
    sa.sa_flags = SA_SIGINFO | SA_ONSTACK;
    sigemptyset(&sa.sa_mask);
    sigaction(SIGSEGV, &sa, NULL);
    struct rlimit rl;
    if (getrlimit(RLIMIT_STACK, &rl) == 0 && rl.rlim_cur != RLIM_INFINITY) nx_stack_size = (size_t)rl.rlim_cur;
    else nx_stack_size = (size_t)1 << 32;
    nx_stack_top = (uintptr_t)__builtin_frame_address(0);
}

NX_RT void *nx_alloc(size_t n) {
    void *p = malloc(n ? n : 1);
    if (!p) nx_trap(0, "out of memory");
    nx_live++;
    return p;
}
NX_RT void nx_free(void *p) {
    if (p) { nx_live--; free(p); }
}
NX_RT int nx_finish(void) {
    fflush(stdout);
#ifdef NX_LEAK_CHECK
    if (nx_live != 0) {
        fprintf(stderr, "nexa: leak check: %" PRId64 " block(s) never freed\n", nx_live);
        return 3;
    }
#endif
    return 0;
}

/* ---- int: every operation is checked ---- */
NX_RT int64_t nx_add(int64_t a, int64_t b, int line) {
    int64_t r;
    if (__builtin_add_overflow(a, b, &r)) nx_trap(line, "the number got too big for an int (in +)");
    return r;
}
NX_RT int64_t nx_sub(int64_t a, int64_t b, int line) {
    int64_t r;
    if (__builtin_sub_overflow(a, b, &r)) nx_trap(line, "the number got too big for an int (in -)");
    return r;
}
NX_RT int64_t nx_mul(int64_t a, int64_t b, int line) {
    int64_t r;
    if (__builtin_mul_overflow(a, b, &r)) nx_trap(line, "the number got too big for an int (in *)");
    return r;
}
NX_RT int64_t nx_div(int64_t a, int64_t b, int line) {
    if (b == 0) nx_trap(line, "division by zero");
    if (a == INT64_MIN && b == -1) nx_trap(line, "the number got too big for an int (in /)");
    return a / b;
}
NX_RT int64_t nx_rem(int64_t a, int64_t b, int line) {
    if (b == 0) nx_trap(line, "division by zero (in %%)");
    if (a == INT64_MIN && b == -1) return 0;
    return a % b;
}
NX_RT int64_t nx_neg(int64_t a, int line) {
    if (a == INT64_MIN) nx_trap(line, "the number got too big for an int (in -)");
    return -a;
}
NX_RT int64_t nx_to_int(double d, int line) {
    if (!(d >= -9223372036854775808.0 && d < 9223372036854775808.0))
        nx_trap(line, "to_int: %g doesn't fit in an int", d);
    return (int64_t)d;
}

/* ---- str ---- */
NX_RT nx_str nx_str_lit(const char *p, int64_t len) { nx_str s = {p, len, NULL}; return s; }
NX_RT nx_str nx_str_retain(nx_str s) { if (s.rc) ++*s.rc; return s; }
NX_RT void nx_str_release(nx_str s) { if (s.rc && --*s.rc == 0) nx_free(s.rc); }
NX_RT void nx_str_eretain(void *p) { (void)nx_str_retain(*(nx_str *)p); }
NX_RT void nx_str_erelease(void *p) { nx_str_release(*(nx_str *)p); }

/* New text of n bytes with one owner; *out is where to write the bytes. */
NX_RT nx_str nx_str_new(size_t n, char **out) {
    if (n == 0) { *out = NULL; return nx_str_lit("", 0); }
    if (n > (size_t)INT64_MAX - sizeof(int64_t)) nx_trap(0, "the text is too big");
    int64_t *h = nx_alloc(sizeof(int64_t) + n);
    *h = 1;
    *out = (char *)(h + 1);
    nx_str s = {*out, (int64_t)n, h};
    return s;
}
NX_RT nx_str nx_str_heap(const char *src, size_t n) {
    char *w;
    nx_str s = nx_str_new(n, &w);
    if (n) memcpy(w, src, n);
    return s;
}
/* A piece of s that shares its bytes. */
NX_RT nx_str nx_str_sub(nx_str s, int64_t a, int64_t b) {
    if (a == b) return nx_str_lit("", 0);
    nx_str r = {s.p + a, b - a, s.rc};
    return nx_str_retain(r);
}
NX_RT nx_str nx_str_cat(nx_str a, nx_str b) {
    /* lengths are never negative; saying so also lets gcc's checks see it */
    if (a.len < 0 || b.len < 0) nx_trap(0, "internal error: text with a negative length");
    if (b.len == 0) return nx_str_retain(a);
    if (a.len == 0) return nx_str_retain(b);
    if (a.len > INT64_MAX - b.len) nx_trap(0, "the text is too big");
    char *w;
    nx_str s = nx_str_new((size_t)a.len + (size_t)b.len, &w);
    memcpy(w, a.p, (size_t)a.len);
    memcpy(w + a.len, b.p, (size_t)b.len);
    return s;
}
NX_RT bool nx_str_eq(nx_str a, nx_str b) {
    return a.len == b.len && (a.len == 0 || memcmp(a.p, b.p, (size_t)a.len) == 0);
}
NX_RT int nx_str_cmp(nx_str a, nx_str b) {
    size_t n = (size_t)(a.len < b.len ? a.len : b.len);
    int c = n ? memcmp(a.p, b.p, n) : 0;
    if (c != 0) return c < 0 ? -1 : 1;
    return a.len < b.len ? -1 : (a.len > b.len ? 1 : 0);
}
NX_RT nx_str nx_int_str(int64_t v) {
    char buf[32];
    int n = snprintf(buf, sizeof buf, "%" PRId64, v);
    return nx_str_heap(buf, (size_t)n);
}
NX_RT nx_str nx_float_str(double v) {
    /* Plain notation is only used below 1e17 (short), but the buffer fits
       any double written with %f (at most 332 bytes), so the C compiler
       can check it without knowing that (found by the fuzzer: print(1e308)
       failed -Werror=format-truncation). */
    char buf[384];
    if (isnan(v)) return nx_str_lit("nan", 3);
    if (isinf(v)) return v > 0 ? nx_str_lit("inf", 3) : nx_str_lit("-inf", 4);
    /* fewest significant digits that read back as the same number */
    int prec = 1;
    for (; prec < 17; prec++) {
        snprintf(buf, sizeof buf, "%.*e", prec - 1, v);
        if (strtod(buf, NULL) == v) break;
    }
    snprintf(buf, sizeof buf, "%.*e", prec - 1, v);
    int exp10 = atoi(strchr(buf, 'e') + 1);
    if (exp10 >= -5 && exp10 < 17) {
        /* plain notation: 1000.0, 0.001, 3.14159 */
        int decimals = prec - 1 - exp10;
        snprintf(buf, sizeof buf, "%.*f", decimals > 0 ? decimals : 0, v);
    }
    size_t n = strlen(buf);
    if (!strpbrk(buf, ".e")) { buf[n++] = '.'; buf[n++] = '0'; buf[n] = 0; }
    return nx_str_heap(buf, n);
}
/* Length of the valid UTF-8 letter at p[0..n), or 0 if it isn't one. */
NX_RT int nx_utf8_letter(const unsigned char *p, int64_t n) {
    unsigned c = p[0];
    if (c < 0x80) return 1;
    int k; unsigned min, v;
    if ((c & 0xE0) == 0xC0) { k = 1; v = c & 0x1F; min = 0x80; }
    else if ((c & 0xF0) == 0xE0) { k = 2; v = c & 0x0F; min = 0x800; }
    else if ((c & 0xF8) == 0xF0) { k = 3; v = c & 0x07; min = 0x10000; }
    else return 0;
    if (k >= n) return 0;
    for (int j = 1; j <= k; j++) {
        if ((p[j] & 0xC0) != 0x80) return 0;
        v = (v << 6) | (p[j] & 0x3F);
    }
    if (v < min || v > 0x10FFFF || (v >= 0xD800 && v <= 0xDFFF)) return 0;
    return k + 1;
}
/* Text from bytes that should be UTF-8: anything that isn't becomes U+FFFD,
   so every `str` in a NexaLang program is valid UTF-8. */
NX_RT nx_str nx_str_lossy(const char *src, size_t n) {
    const unsigned char *p = (const unsigned char *)src;
    size_t bad = 0;
    for (size_t i = 0; i < n;) {
        int k = nx_utf8_letter(p + i, (int64_t)(n - i));
        if (k == 0) { bad++; i++; } else i += (size_t)k;
    }
    if (bad == 0) return nx_str_heap(src, n);
    char *w;
    nx_str s = nx_str_new(n + bad * 2, &w);
    for (size_t i = 0; i < n;) {
        int k = nx_utf8_letter(p + i, (int64_t)(n - i));
        if (k == 0) { memcpy(w, "\357\277\275", 3); w += 3; i++; }
        else { memcpy(w, p + i, (size_t)k); w += k; i += (size_t)k; }
    }
    return s;
}
NX_RT nx_str nx_bool_str(bool b) { return b ? nx_str_lit("true", 4) : nx_str_lit("false", 5); }
NX_RT void nx_print(nx_str s) {
    if (s.len) fwrite(s.p, 1, (size_t)s.len, stdout);
    fputc('\n', stdout);
}
NX_RT void nx_assert(bool ok, int line) {
    if (!ok) nx_trap(line, "assert failed");
}

/* ---- lists ---- */
NX_RT nx_arr *nx_arr_new(int64_t esz, int64_t cap, nx_efn retain, nx_efn release) {
    nx_arr *a = nx_alloc(sizeof *a);
    a->rc = 1;
    a->len = 0;
    a->cap = cap;
    a->esz = esz;
    a->retain = retain;
    a->release = release;
    a->data = cap ? nx_alloc((size_t)(cap * esz)) : NULL;
    return a;
}
NX_RT nx_arr *nx_arr_retain(nx_arr *a) { a->rc++; return a; }
NX_RT void nx_arr_release(nx_arr *a) {
    if (--a->rc > 0) return;
    if (a->release)
        for (int64_t i = 0; i < a->len; i++) a->release(a->data + i * a->esz);
    nx_free(a->data);
    nx_free(a);
}
NX_RT void nx_arr_eretain(void *p) { (void)nx_arr_retain(*(nx_arr **)p); }
NX_RT void nx_arr_erelease(void *p) { nx_arr_release(*(nx_arr **)p); }
NX_RT int64_t nx_arr_len(const nx_arr *a) { return a->len; }
/* Make *pa safe to change: if it's shared, give it its own copy. */
NX_RT nx_arr *nx_arr_mut(nx_arr **pa, int line) {
    (void)line;
    nx_arr *a = *pa;
    if (a->rc == 1) return a;
    nx_arr *c = nx_arr_new(a->esz, a->len, a->retain, a->release);
    if (a->len) memcpy(c->data, a->data, (size_t)(a->len * a->esz));
    c->len = a->len;
    if (c->retain)
        for (int64_t i = 0; i < c->len; i++) c->retain(c->data + i * c->esz);
    a->rc--;
    *pa = c;
    return c;
}
NX_RT void *nx_arr_at(nx_arr *a, int64_t i, int line) {
    if (i < 0 || i >= a->len)
        nx_trap(line, "position %" PRId64 " is outside the list (length %" PRId64 ")", i, a->len);
    return a->data + i * a->esz;
}
/* Moves the value at v into the list. */
NX_RT void nx_arr_push(nx_arr *a, const void *v, int line) {
    if (a->len == a->cap) {
        int64_t cap = a->cap ? a->cap * 2 : 4;
        if (cap > INT64_MAX / a->esz / 2) nx_trap(line, "the list is too big");
        unsigned char *d = a->data ? realloc(a->data, (size_t)(cap * a->esz)) : nx_alloc((size_t)(cap * a->esz));
        if (!d) nx_trap(line, "out of memory");
        a->data = d;
        a->cap = cap;
    }
    memcpy(a->data + a->len * a->esz, v, (size_t)a->esz);
    a->len++;
}
/* Moves the last value out of the list into *out. */
NX_RT void nx_arr_pop(nx_arr *a, void *out, int line) {
    if (a->len == 0) nx_trap(line, "pop from an empty list");
    a->len--;
    memcpy(out, a->data + a->len * a->esz, (size_t)a->esz);
}

/* ---- dictionaries (0.13) ----
   Pairs are kept in the order they were put in, so a program's output is
   the same every time. `slot` finds a pair by its key: open addressing,
   each slot holding a pair's number + 1, or 0. A removed pair stays as a
   gap (dead) until the pairs are moved together. Text keys are hashed with
   SipHash-2-4 and a random seed, so data from outside (JSON, a web server)
   can't be chosen to make a dictionary slow. */
typedef struct {
    int64_t rc, live, used, cap; /* used counts the gaps too */
    int64_t ksz, vsz;
    bool text;                   /* keys are str, not int */
    unsigned char *keys, *vals;
    uint64_t *hash;
    bool *dead;
    int64_t *slot;
    int64_t slots;               /* a power of two, more than used; or 0 */
    nx_efn retain, release;      /* per value; NULL when values own nothing */
} nx_dict;

/* A key on its way into or through a dictionary. */
typedef union { int64_t i; nx_str s; } nx_key;

NX_RT uint64_t nx_rotl(uint64_t x, int b) { return (x << b) | (x >> (64 - b)); }
NX_RT void nx_sip_round(uint64_t v[4]) {
    v[0] += v[1]; v[1] = nx_rotl(v[1], 13); v[1] ^= v[0]; v[0] = nx_rotl(v[0], 32);
    v[2] += v[3]; v[3] = nx_rotl(v[3], 16); v[3] ^= v[2];
    v[0] += v[3]; v[3] = nx_rotl(v[3], 21); v[3] ^= v[0];
    v[2] += v[1]; v[1] = nx_rotl(v[1], 17); v[1] ^= v[2]; v[2] = nx_rotl(v[2], 32);
}
NX_RT uint64_t nx_hash_bytes(const void *p, size_t n) {
    static uint64_t seed[2];
    static bool seeded;
    if (!seeded) {
        FILE *f = fopen("/dev/urandom", "rb");
        if (!f || fread(seed, sizeof seed, 1, f) != 1) {
            struct timespec ts;
            clock_gettime(CLOCK_REALTIME, &ts);
            seed[0] = (uint64_t)ts.tv_nsec * UINT64_C(0x9E3779B97F4A7C15);
            seed[1] = (uint64_t)ts.tv_sec ^ ((uint64_t)getpid() << 32);
        }
        if (f) fclose(f);
        seeded = true;
    }
    uint64_t v[4] = {seed[0] ^ UINT64_C(0x736f6d6570736575), seed[1] ^ UINT64_C(0x646f72616e646f6d),
                     seed[0] ^ UINT64_C(0x6c7967656e657261), seed[1] ^ UINT64_C(0x7465646279746573)};
    const unsigned char *b = p;
    uint64_t last = (uint64_t)n << 56, m;
    for (; n >= 8; n -= 8, b += 8) {
        memcpy(&m, b, 8);
        v[3] ^= m; nx_sip_round(v); nx_sip_round(v); v[0] ^= m;
    }
    for (size_t i = 0; i < n; i++) last |= (uint64_t)b[i] << (8 * i);
    v[3] ^= last; nx_sip_round(v); nx_sip_round(v); v[0] ^= last;
    v[2] ^= 0xff;
    for (int i = 0; i < 4; i++) nx_sip_round(v);
    return v[0] ^ v[1] ^ v[2] ^ v[3];
}
NX_RT uint64_t nx_dict_hash(const nx_dict *d, const nx_key *k) {
    if (!d->text) return nx_hash_bytes(&k->i, sizeof k->i);
    return nx_hash_bytes(k->s.p, (size_t)k->s.len);
}
NX_RT nx_dict *nx_dict_new(int64_t ksz, int64_t vsz, bool text, nx_efn retain, nx_efn release) {
    nx_dict *d = nx_alloc(sizeof *d);
    memset(d, 0, sizeof *d);
    d->rc = 1;
    d->ksz = ksz;
    d->vsz = vsz;
    d->text = text;
    d->retain = retain;
    d->release = release;
    return d;
}
NX_RT int64_t nx_dict_len(const nx_dict *d) { return d->live; }
NX_RT void *nx_dict_key(nx_dict *d, int64_t i) { return d->keys + i * d->ksz; }
NX_RT void *nx_dict_value(nx_dict *d, int64_t i) { return d->vals + i * d->vsz; }
/* The first pair at or after i, or -1. */
NX_RT int64_t nx_dict_next(const nx_dict *d, int64_t i) {
    while (i < d->used && d->dead[i]) i++;
    return i < d->used ? i : -1;
}
NX_RT nx_dict *nx_dict_retain(nx_dict *d) { d->rc++; return d; }
NX_RT void nx_dict_free_parts(nx_dict *d) {
    nx_free(d->keys); nx_free(d->vals); nx_free(d->hash); nx_free(d->dead); nx_free(d->slot);
}
NX_RT void nx_dict_release(nx_dict *d) {
    if (--d->rc > 0) return;
    for (int64_t i = 0; i < d->used; i++) {
        if (d->dead[i]) continue;
        if (d->text) nx_str_release(*(nx_str *)nx_dict_key(d, i));
        if (d->release) d->release(nx_dict_value(d, i));
    }
    nx_dict_free_parts(d);
    nx_free(d);
}
NX_RT void nx_dict_eretain(void *p) { (void)nx_dict_retain(*(nx_dict **)p); }
NX_RT void nx_dict_erelease(void *p) { nx_dict_release(*(nx_dict **)p); }
/* Give d new space for `cap` pairs, moving the pairs together. The old
   space is left to the caller, which has a copy of *d. */
NX_RT void nx_dict_rebuild(nx_dict *d, int64_t cap) {
    nx_dict old = *d;
    int64_t slots = 8;
    while (slots < cap * 2) slots *= 2;
    d->keys = nx_alloc((size_t)(cap * d->ksz));
    d->vals = nx_alloc((size_t)(cap * d->vsz));
    d->hash = nx_alloc((size_t)cap * sizeof *d->hash);
    d->dead = nx_alloc((size_t)cap * sizeof *d->dead);
    d->slot = nx_alloc((size_t)slots * sizeof *d->slot);
    memset(d->dead, 0, (size_t)cap * sizeof *d->dead);
    memset(d->slot, 0, (size_t)slots * sizeof *d->slot);
    d->cap = cap;
    d->slots = slots;
    d->used = 0;
    for (int64_t i = 0; i < old.used; i++) {
        if (old.dead[i]) continue;
        int64_t n = d->used++;
        memcpy(nx_dict_key(d, n), old.keys + i * d->ksz, (size_t)d->ksz);
        memcpy(nx_dict_value(d, n), old.vals + i * d->vsz, (size_t)d->vsz);
        d->hash[n] = old.hash[i];
        uint64_t s = old.hash[i] & (uint64_t)(slots - 1);
        while (d->slot[s]) s = (s + 1) & (uint64_t)(slots - 1);
        d->slot[s] = n + 1;
    }
}
/* Make *pd safe to change: if it's shared, give it its own copy. */
NX_RT nx_dict *nx_dict_mut(nx_dict **pd) {
    nx_dict *d = *pd;
    if (d->rc == 1) return d;
    nx_dict *c = nx_alloc(sizeof *c);
    *c = *d;
    c->rc = 1;
    if (d->used) nx_dict_rebuild(c, d->live > 4 ? d->live : 4);
    for (int64_t i = 0; i < c->used; i++) {
        if (c->text) (void)nx_str_retain(*(nx_str *)nx_dict_key(c, i));
        if (c->retain) c->retain(nx_dict_value(c, i));
    }
    d->rc--;
    *pd = c;
    return c;
}
NX_RT int64_t nx_dict_find_hash(nx_dict *d, const nx_key *k, uint64_t h) {
    if (!d->slots) return -1;
    uint64_t mask = (uint64_t)(d->slots - 1);
    for (uint64_t s = h & mask; d->slot[s]; s = (s + 1) & mask) {
        int64_t i = d->slot[s] - 1;
        if (d->dead[i] || d->hash[i] != h) continue;
        if (d->text ? nx_str_eq(*(nx_str *)nx_dict_key(d, i), k->s)
                    : *(int64_t *)nx_dict_key(d, i) == k->i)
            return i;
    }
    return -1;
}
NX_RT int64_t nx_dict_find(nx_dict *d, const nx_key *k) {
    return d->live ? nx_dict_find_hash(d, k, nx_dict_hash(d, k)) : -1;
}
/* Moves the key and the value in. A key that's there keeps its place. */
NX_RT void nx_dict_set(nx_dict *d, const nx_key *k, const void *v, int line) {
    uint64_t h = nx_dict_hash(d, k);
    int64_t i = nx_dict_find_hash(d, k, h);
    if (i >= 0) {
        if (d->text) nx_str_release(k->s);
        /* `v` holds its own references, so the old value can go first */
        void *at = nx_dict_value(d, i);
        if (d->release) d->release(at);
        memcpy(at, v, (size_t)d->vsz);
        return;
    }
    if (d->used == d->cap) {
        /* grow, or only close the gaps when there are many */
        int64_t cap = d->live < 4 ? 8 : d->live * 2;
        int64_t big = d->vsz > d->ksz ? d->vsz : d->ksz;
        if (cap > INT64_MAX / big / 32) nx_trap(line, "the dictionary is too big");
        nx_dict old = *d;
        nx_dict_rebuild(d, cap);
        nx_dict_free_parts(&old);
    }
    i = d->used++;
    memcpy(nx_dict_key(d, i), k, (size_t)d->ksz);
    memcpy(nx_dict_value(d, i), v, (size_t)d->vsz);
    d->hash[i] = h;
    d->dead[i] = false;
    uint64_t mask = (uint64_t)(d->slots - 1), s = h & mask;
    while (d->slot[s]) s = (s + 1) & mask;
    d->slot[s] = i + 1;
    d->live++;
}
NX_RT bool nx_dict_remove(nx_dict *d, const nx_key *k) {
    int64_t i = nx_dict_find(d, k);
    if (i < 0) return false;
    d->dead[i] = true;
    d->live--;
    /* `k` may be this very key, so it isn't used after this */
    if (d->text) nx_str_release(*(nx_str *)nx_dict_key(d, i));
    if (d->release) d->release(nx_dict_value(d, i));
    return true;
}
NX_RT nx_arr *nx_dict_keys(nx_dict *d, int line) {
    nx_arr *a = nx_arr_new(d->ksz, d->live, d->text ? nx_str_eretain : NULL, d->text ? nx_str_erelease : NULL);
    for (int64_t i = 0; (i = nx_dict_next(d, i)) >= 0; i++) {
        if (a->retain) a->retain(nx_dict_key(d, i));
        nx_arr_push(a, nx_dict_key(d, i), line);
    }
    return a;
}
NX_RT nx_arr *nx_dict_values(nx_dict *d, int line) {
    nx_arr *a = nx_arr_new(d->vsz, d->live, d->retain, d->release);
    for (int64_t i = 0; (i = nx_dict_next(d, i)) >= 0; i++) {
        if (a->retain) a->retain(nx_dict_value(d, i));
        nx_arr_push(a, nx_dict_value(d, i), line);
    }
    return a;
}

/* ---- built-in text functions (nx_b_<name>) ---- */
NX_RT bool nx_is_cont(nx_str s, int64_t i) {
    return i > 0 && i < s.len && ((unsigned char)s.p[i] & 0xC0) == 0x80;
}
NX_RT nx_str nx_b_slice(nx_str s, int64_t a, int64_t b, int line) {
    if (a < 0 || b < a || b > s.len)
        nx_trap(line, "slice(%" PRId64 ", %" PRId64 ") is outside the text (length %" PRId64 ")", a, b, s.len);
    if (nx_is_cont(s, a) || nx_is_cont(s, b))
        nx_trap(line, "slice(%" PRId64 ", %" PRId64 ") would cut a letter in half", a, b);
    return nx_str_sub(s, a, b);
}
NX_RT int64_t nx_find_from(nx_str s, nx_str sub, int64_t from) {
    if (sub.len == 0) return from;
    for (int64_t i = from; i + sub.len <= s.len; i++)
        if (s.p[i] == sub.p[0] && memcmp(s.p + i, sub.p, (size_t)sub.len) == 0) return i;
    return -1;
}
NX_RT nx_M_i nx_b_find(nx_str s, nx_str sub, int line) {
    (void)line;
    int64_t i = nx_find_from(s, sub, 0);
    nx_M_i r = {i >= 0, i >= 0 ? i : 0};
    return r;
}
NX_RT bool nx_b_contains(nx_str s, nx_str sub, int line) { (void)line; return nx_find_from(s, sub, 0) >= 0; }
NX_RT bool nx_b_starts_with(nx_str s, nx_str p, int line) {
    (void)line;
    return p.len <= s.len && (p.len == 0 || memcmp(s.p, p.p, (size_t)p.len) == 0);
}
NX_RT bool nx_b_ends_with(nx_str s, nx_str p, int line) {
    (void)line;
    return p.len <= s.len && (p.len == 0 || memcmp(s.p + s.len - p.len, p.p, (size_t)p.len) == 0);
}
NX_RT nx_arr *nx_b_split(nx_str s, nx_str sep, int line) {
    if (sep.len == 0) nx_trap(line, "split needs a separator that isn't empty");
    nx_arr *a = nx_arr_new((int64_t)sizeof(nx_str), 0, nx_str_eretain, nx_str_erelease);
    int64_t start = 0;
    for (;;) {
        int64_t i = nx_find_from(s, sep, start);
        int64_t end = i < 0 ? s.len : i;
        nx_str part = nx_str_sub(s, start, end);
        nx_arr_push(a, &part, line);
        if (i < 0) break;
        start = i + sep.len;
    }
    return a;
}
NX_RT nx_str nx_b_join(nx_arr *a, nx_str sep, int line) {
    int64_t total = 0;
    for (int64_t i = 0; i < a->len; i++) {
        int64_t add = ((nx_str *)a->data)[i].len + (i ? sep.len : 0);
        if (total > INT64_MAX - add) nx_trap(line, "the text is too big");
        total += add;
    }
    char *w;
    nx_str r = nx_str_new((size_t)total, &w);
    for (int64_t i = 0; i < a->len; i++) {
        nx_str p = ((nx_str *)a->data)[i];
        if (i && sep.len) { memcpy(w, sep.p, (size_t)sep.len); w += sep.len; }
        if (p.len) { memcpy(w, p.p, (size_t)p.len); w += p.len; }
    }
    return r;
}
NX_RT bool nx_is_space(char c) { return c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\v' || c == '\f'; }
NX_RT nx_str nx_b_trim(nx_str s, int line) {
    (void)line;
    int64_t a = 0, b = s.len;
    while (a < b && nx_is_space(s.p[a])) a++;
    while (b > a && nx_is_space(s.p[b - 1])) b--;
    return nx_str_sub(s, a, b);
}
NX_RT nx_str nx_case(nx_str s, bool upper) {
    char *w;
    nx_str r = nx_str_new((size_t)s.len, &w);
    for (int64_t i = 0; i < s.len; i++) {
        char c = s.p[i];
        if (upper && c >= 'a' && c <= 'z') c = (char)(c - 32);
        if (!upper && c >= 'A' && c <= 'Z') c = (char)(c + 32);
        w[i] = c;
    }
    return r;
}
NX_RT nx_str nx_b_to_upper(nx_str s, int line) { (void)line; return nx_case(s, true); }
NX_RT nx_str nx_b_to_lower(nx_str s, int line) { (void)line; return nx_case(s, false); }
NX_RT nx_str nx_b_replace(nx_str s, nx_str from, nx_str to, int line) {
    if (from.len == 0) nx_trap(line, "replace needs text to look for that isn't empty");
    int64_t count = 0;
    for (int64_t i = nx_find_from(s, from, 0); i >= 0; i = nx_find_from(s, from, i + from.len)) count++;
    if (count == 0) return nx_str_retain(s);
    int64_t grow = to.len - from.len;
    if (grow > 0 && count > (INT64_MAX - s.len) / grow) nx_trap(line, "the text is too big");
    char *w;
    nx_str r = nx_str_new((size_t)(s.len + count * grow), &w);
    int64_t at = 0;
    for (int64_t i = nx_find_from(s, from, 0); i >= 0; i = nx_find_from(s, from, at)) {
        if (i > at) { memcpy(w, s.p + at, (size_t)(i - at)); w += i - at; }
        if (to.len) { memcpy(w, to.p, (size_t)to.len); w += to.len; }
        at = i + from.len;
    }
    if (s.len > at) memcpy(w, s.p + at, (size_t)(s.len - at));
    return r;
}
NX_RT nx_str nx_b_repeat(nx_str s, int64_t n, int line) {
    if (n < 0) nx_trap(line, "repeat needs a count that isn't negative (got %" PRId64 ")", n);
    if (s.len && n > INT64_MAX / s.len) nx_trap(line, "the text is too big");
    char *w;
    nx_str r = nx_str_new((size_t)(s.len * n), &w);
    for (int64_t i = 0; i < n && s.len; i++) memcpy(w + i * s.len, s.p, (size_t)s.len);
    return r;
}
NX_RT nx_M_i nx_b_parse_int(nx_str s, int line) {
    (void)line;
    nx_M_i none = {false, 0};
    int64_t i = 0, v = 0;
    bool neg = false;
    if (i < s.len && (s.p[i] == '-' || s.p[i] == '+')) neg = s.p[i++] == '-';
    if (i == s.len) return none;
    for (; i < s.len; i++) {
        char c = s.p[i];
        if (c < '0' || c > '9') return none;
        /* build as a negative number so INT64_MIN fits */
        if (__builtin_mul_overflow(v, 10, &v) || __builtin_sub_overflow(v, c - '0', &v)) return none;
    }
    if (!neg) {
        if (v == INT64_MIN) return none;
        v = -v;
    }
    nx_M_i r = {true, v};
    return r;
}
NX_RT nx_M_f nx_b_parse_float(nx_str s, int line) {
    (void)line;
    nx_M_f none = {false, 0.0};
    if (s.len == 0 || s.len > 400) return none;
    char buf[401];
    for (int64_t i = 0; i < s.len; i++) {
        char c = s.p[i];
        /* digits, sign, point, exponent only: no spaces, hex, "nan", "inf" */
        if (!((c >= '0' && c <= '9') || c == '-' || c == '+' || c == '.' || c == 'e' || c == 'E')) return none;
        buf[i] = c;
    }
    buf[s.len] = 0;
    char *end;
    double d = strtod(buf, &end);
    if (end != buf + s.len || !isfinite(d)) return none;
    nx_M_f r = {true, d};
    return r;
}
NX_RT nx_M_s nx_b_read_line(int line) {
    nx_M_s none = {false, {"", 0, NULL}};
    size_t cap = 128, n = 0;
    char *buf = malloc(cap);
    if (!buf) nx_trap(line, "out of memory");
    int c;
    while ((c = getchar()) != EOF && c != '\n') {
        if (n + 1 >= cap) {
            if (cap >= ((size_t)1 << 30)) { free(buf); nx_trap(line, "read_line: the line is longer than 1 GiB"); }
            char *nb = realloc(buf, cap * 2);
            if (!nb) { free(buf); nx_trap(line, "out of memory"); }
            buf = nb;
            cap *= 2;
        }
        buf[n++] = (char)c;
    }
    if (c == EOF && n == 0) { free(buf); return none; }
    if (n && buf[n - 1] == '\r') n--;
    nx_M_s r = {true, nx_str_lossy(buf, n)};
    free(buf);
    return r;
}
NX_RT bool nx_utf8_ok_raw(const char *s, size_t n) {
    for (size_t i = 0; i < n;) {
        int k = nx_utf8_letter((const unsigned char *)s + i, (int64_t)(n - i));
        if (k == 0) return false;
        i += (size_t)k;
    }
    return true;
}
NX_RT nx_arr *nx_b_args(int line) {
    nx_arr *a = nx_arr_new((int64_t)sizeof(nx_str), 0, nx_str_eretain, nx_str_erelease);
    for (int i = 1; i < nx_argc; i++) {
        size_t len = strlen(nx_argv[i]);
        nx_str s = nx_utf8_ok_raw(nx_argv[i], len) ? nx_str_lit(nx_argv[i], (int64_t)len) : nx_str_lossy(nx_argv[i], len);
        nx_arr_push(a, &s, line);
    }
    return a;
}

/* ---- bytes and letters ---- */
NX_RT int64_t nx_b_byte_at(nx_str s, int64_t i, int line) {
    if (i < 0 || i >= s.len)
        nx_trap(line, "byte_at: position %" PRId64 " is outside the text (length %" PRId64 ")", i, s.len);
    return (unsigned char)s.p[i];
}
/* The letter with Unicode number `c`, as UTF-8 text. */
NX_RT nx_str nx_b_char_from_code(int64_t c, int line) {
    char b[4];
    size_t n;
    if (c < 0 || c > 0x10FFFF || (c >= 0xD800 && c <= 0xDFFF))
        nx_trap(line, "char_from_code: %" PRId64 " isn't a Unicode letter number", c);
    if (c < 0x80) { b[0] = (char)c; n = 1; }
    else if (c < 0x800) { b[0] = (char)(0xC0 | (c >> 6)); b[1] = (char)(0x80 | (c & 0x3F)); n = 2; }
    else if (c < 0x10000) {
        b[0] = (char)(0xE0 | (c >> 12)); b[1] = (char)(0x80 | ((c >> 6) & 0x3F)); b[2] = (char)(0x80 | (c & 0x3F)); n = 3;
    } else {
        b[0] = (char)(0xF0 | (c >> 18)); b[1] = (char)(0x80 | ((c >> 12) & 0x3F));
        b[2] = (char)(0x80 | ((c >> 6) & 0x3F)); b[3] = (char)(0x80 | (c & 0x3F)); n = 4;
    }
    return nx_str_heap(b, n);
}
/* The number of Unicode letters in s (not bytes: len gives bytes). */
NX_RT int64_t nx_b_char_count(nx_str s, int line) {
    (void)line;
    int64_t count = 0;
    for (int64_t i = 0; i < s.len;) {
        int k = nx_utf8_letter((const unsigned char *)s.p + i, s.len - i);
        i += k > 0 ? k : 1;
        count++;
    }
    return count;
}
/* s with its Unicode letters in the opposite order (bytes of each letter stay put). */
NX_RT nx_str nx_b_reverse(nx_str s, int line) {
    (void)line;
    char *w;
    nx_str r = nx_str_new((size_t)s.len, &w);
    int64_t out = s.len;
    for (int64_t i = 0; i < s.len;) {
        int k = nx_utf8_letter((const unsigned char *)s.p + i, s.len - i);
        if (k <= 0) k = 1;
        out -= k;
        memcpy(w + out, s.p + i, (size_t)k);
        i += k;
    }
    return r;
}
/* How many bytes of `pad` (repeating) hold the first `letters` letters. */
NX_RT int64_t nx_pad_bytes(nx_str pad, int64_t letters) {
    int64_t bytes = 0, done = 0, i = 0;
    while (done < letters) {
        if (i >= pad.len) i = 0;
        int k = nx_utf8_letter((const unsigned char *)pad.p + i, pad.len - i);
        if (k <= 0) k = 1;
        i += k; bytes += k; done++;
    }
    return bytes;
}
/* Write `letters` letters of `pad` (repeating) into w; returns bytes written. */
NX_RT int64_t nx_pad_fill(char *w, nx_str pad, int64_t letters) {
    int64_t done = 0, i = 0; char *start = w;
    while (done < letters) {
        if (i >= pad.len) i = 0;
        int k = nx_utf8_letter((const unsigned char *)pad.p + i, pad.len - i);
        if (k <= 0) k = 1;
        memcpy(w, pad.p + i, (size_t)k);
        w += k; i += k; done++;
    }
    return w - start;
}
/* s with `pad` added on the left (pad_start) or right (pad_end) until it is
   at least `width` letters wide; `pad` repeats and is cut to fit exactly. */
NX_RT nx_str nx_pad(nx_str s, int64_t width, nx_str pad, bool start, int line) {
    int64_t have = nx_b_char_count(s, line);
    if (width <= have || pad.len == 0) return nx_str_retain(s);
    int64_t need = width - have;
    int64_t add_bytes = nx_pad_bytes(pad, need);
    char *w;
    nx_str r = nx_str_new((size_t)(s.len + add_bytes), &w);
    if (start) {
        nx_pad_fill(w, pad, need);
        memcpy(w + add_bytes, s.p, (size_t)s.len);
    } else {
        memcpy(w, s.p, (size_t)s.len);
        nx_pad_fill(w + s.len, pad, need);
    }
    return r;
}
NX_RT nx_str nx_b_pad_start(nx_str s, int64_t width, nx_str pad, int line) { return nx_pad(s, width, pad, true, line); }
NX_RT nx_str nx_b_pad_end(nx_str s, int64_t width, nx_str pad, int line) { return nx_pad(s, width, pad, false, line); }
/* numbers */
NX_RT int64_t nx_b_abs(int64_t x, int line) {
    if (x == INT64_MIN) nx_trap(line, "abs: the smallest whole number has no positive form");
    return x < 0 ? -x : x;
}
NX_RT int64_t nx_b_min(int64_t a, int64_t b, int line) { (void)line; return a < b ? a : b; }
NX_RT int64_t nx_b_max(int64_t a, int64_t b, int line) { (void)line; return a > b ? a : b; }
NX_RT double nx_b_sqrt(double x, int line) {
    if (x < 0) nx_trap(line, "sqrt: no real square root of a negative number (%g)", x);
    return sqrt(x);
}
NX_RT double nx_b_pow(double a, double b, int line) { (void)line; return pow(a, b); }
NX_RT double nx_b_floor(double x, int line) { (void)line; return floor(x); }
NX_RT double nx_b_ceil(double x, int line) { (void)line; return ceil(x); }
NX_RT double nx_b_round(double x, int line) { (void)line; return round(x); }
NX_RT double nx_b_absf(double x, int line) { (void)line; return fabs(x); }
NX_RT double nx_b_minf(double a, double b, int line) { (void)line; return a < b ? a : b; }
NX_RT double nx_b_maxf(double a, double b, int line) { (void)line; return a > b ? a : b; }
NX_RT void nx_b_exit(int64_t code, int line) {
    (void)line;
    fflush(stdout);
    exit(code < 0 || code > 255 ? 1 : (int)code);
}

/* ---- operating system primitives (only the std modules call these) ---- */
#define NX_MAX_FILE ((int64_t)256 << 20) /* files bigger than 256 MiB are refused */

/* A NUL-terminated copy of s for the C library (free it), or NULL if s is
   empty or contains a NUL byte. */
NX_RT char *nx_cstr(nx_str s) {
    if (s.len == 0 || memchr(s.p, 0, (size_t)s.len)) return NULL;
    char *c = malloc((size_t)s.len + 1);
    if (!c) nx_trap(0, "out of memory");
    memcpy(c, s.p, (size_t)s.len);
    c[s.len] = 0;
    return c;
}
NX_RT nx_str nx_fmt(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
NX_RT nx_str nx_fmt(const char *fmt, ...) {
    char buf[1024];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(buf, sizeof buf, fmt, ap);
    va_end(ap);
    if (n < 0) n = 0;
    if ((size_t)n >= sizeof buf) n = (int)sizeof buf - 1;
    return nx_str_heap(buf, (size_t)n);
}
/* "can't read notes.txt: it doesn't exist" */
NX_RT nx_str nx_os_err(const char *what, nx_str path, int e) {
    const char *why;
    switch (e) {
    case ENOENT: why = "it doesn't exist"; break;
    case EACCES: case EPERM: why = "permission denied (the app may not have access to that folder)"; break;
    case EISDIR: why = "it's a folder"; break;
    case ENOTDIR: why = "part of the path isn't a folder"; break;
    case ENOSPC: why = "the disk is full"; break;
    case EROFS: why = "the disk is read-only"; break;
    case EEXIST: why = "it already exists"; break;
    case ENOTEMPTY: why = "the folder isn't empty"; break;
    case ENAMETOOLONG: why = "the name is too long"; break;
    case ELOOP: why = "too many links in the path"; break;
    default: why = strerror(e); break;
    }
    int plen = path.len > 300 ? 300 : (int)path.len;
    return nx_fmt("can't %s %.*s: %s", what, plen, path.p, why);
}
#define NX_BAD_PATH(what, path) nx_fmt("can't %s: %s", what, (path).len == 0 ? "the path is empty" : "the path contains a zero byte")

/* Strict UTF-8 check: no overlong forms, surrogates or values past U+10FFFF. */
NX_RT bool nx_utf8_ok(const unsigned char *p, int64_t n) {
    for (int64_t i = 0; i < n;) {
        int k = nx_utf8_letter(p + i, n - i);
        if (k == 0) return false;
        i += k;
    }
    return true;
}

NX_RT nx_R_s nx_b___files_read(nx_str path, int line) {
    (void)line;
    nx_R_s r = {false, {"", 0, NULL}, {"", 0, NULL}};
    char *c = nx_cstr(path);
    if (!c) { r.e = NX_BAD_PATH("read", path); return r; }
    int fd = open(c, O_RDONLY | O_CLOEXEC);
    free(c);
    if (fd < 0) { r.e = nx_os_err("read", path, errno); return r; }
    struct stat st;
    if (fstat(fd, &st) == 0 && S_ISDIR(st.st_mode)) { close(fd); r.e = nx_os_err("read", path, EISDIR); return r; }
    size_t cap = 4096, n = 0;
    char *buf = malloc(cap);
    if (!buf) nx_trap(0, "out of memory");
    for (;;) {
        if (n == cap) {
            if ((int64_t)cap >= NX_MAX_FILE) {
                free(buf); close(fd);
                int plen = path.len > 300 ? 300 : (int)path.len;
                r.e = nx_fmt("can't read %.*s: it's bigger than 256 MiB", plen, path.p);
                return r;
            }
            char *nb = realloc(buf, cap * 2);
            if (!nb) { free(buf); nx_trap(0, "out of memory"); }
            buf = nb; cap *= 2;
        }
        ssize_t got = read(fd, buf + n, cap - n);
        if (got < 0) {
            if (errno == EINTR) continue;
            int e = errno; free(buf); close(fd);
            r.e = nx_os_err("read", path, e);
            return r;
        }
        if (got == 0) break;
        n += (size_t)got;
    }
    close(fd);
    if (!nx_utf8_ok((const unsigned char *)buf, (int64_t)n)) {
        free(buf);
        int plen = path.len > 300 ? 300 : (int)path.len;
        r.e = nx_fmt("can't read %.*s as text: it isn't UTF-8", plen, path.p);
        return r;
    }
    r.ok = true;
    r.v = nx_str_heap(buf, n);
    free(buf);
    return r;
}

NX_RT bool nx_write_all(int fd, nx_str s) {
    int64_t off = 0;
    while (off < s.len) {
        ssize_t w = write(fd, s.p + off, (size_t)(s.len - off));
        if (w < 0) { if (errno == EINTR) continue; return false; }
        off += w;
    }
    return true;
}

static int64_t nx_tmp_counter;

/* Write the whole file or nothing: write a temporary file next to it,
   flush it to disk, then rename it over the old one. */
NX_RT nx_R_v nx_b___files_write(nx_str path, nx_str text, int line) {
    (void)line;
    nx_R_v r = {false, {"", 0, NULL}};
    char *c = nx_cstr(path);
    if (!c) { r.e = NX_BAD_PATH("write", path); return r; }
    size_t tl = strlen(c) + 64;
    char *tmp = malloc(tl);
    if (!tmp) nx_trap(0, "out of memory");
    snprintf(tmp, tl, "%s.nexa-tmp-%ld-%" PRId64, c, (long)getpid(), nx_tmp_counter++);
    int fd = open(tmp, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0644);
    if (fd < 0) { int e = errno; free(c); free(tmp); r.e = nx_os_err("write", path, e); return r; }
    if (!nx_write_all(fd, text) || fsync(fd) != 0) {
        int e = errno; close(fd); unlink(tmp); free(c); free(tmp);
        r.e = nx_os_err("write", path, e);
        return r;
    }
    if (close(fd) != 0 || rename(tmp, c) != 0) {
        int e = errno; unlink(tmp); free(c); free(tmp);
        r.e = nx_os_err("write", path, e);
        return r;
    }
    free(c); free(tmp);
    r.ok = true;
    return r;
}

NX_RT nx_R_v nx_b___files_append(nx_str path, nx_str text, int line) {
    (void)line;
    nx_R_v r = {false, {"", 0, NULL}};
    char *c = nx_cstr(path);
    if (!c) { r.e = NX_BAD_PATH("add to", path); return r; }
    int fd = open(c, O_WRONLY | O_APPEND | O_CREAT | O_CLOEXEC, 0644);
    free(c);
    if (fd < 0) { r.e = nx_os_err("add to", path, errno); return r; }
    if (!nx_write_all(fd, text)) { int e = errno; close(fd); r.e = nx_os_err("add to", path, e); return r; }
    if (close(fd) != 0) { r.e = nx_os_err("add to", path, errno); return r; }
    r.ok = true;
    return r;
}

/* The size of a file in bytes, as decimal text (so it can use the runtime's
   existing `!str`; std/files.nx turns it into an int). Folders are refused. */
NX_RT nx_R_s nx_b___files_size(nx_str path, int line) {
    (void)line;
    nx_R_s r = {false, {"", 0, NULL}, {"", 0, NULL}};
    char *c = nx_cstr(path);
    if (!c) { r.e = NX_BAD_PATH("find the size of", path); return r; }
    struct stat st;
    int rc = stat(c, &st);
    int e = errno;
    free(c);
    if (rc != 0) { r.e = nx_os_err("find the size of", path, e); return r; }
    if (S_ISDIR(st.st_mode)) { r.e = nx_os_err("find the size of", path, EISDIR); return r; }
    r.v = nx_fmt("%lld", (long long)st.st_size);
    r.ok = true;
    return r;
}

NX_RT bool nx_b___files_exists(nx_str path, int line) {
    (void)line;
    char *c = nx_cstr(path);
    if (!c) return false;
    struct stat st;
    bool ok = stat(c, &st) == 0;
    free(c);
    return ok;
}
NX_RT bool nx_b___files_is_dir(nx_str path, int line) {
    (void)line;
    char *c = nx_cstr(path);
    if (!c) return false;
    struct stat st;
    bool ok = stat(c, &st) == 0 && S_ISDIR(st.st_mode);
    free(c);
    return ok;
}

NX_RT int nx_cmp_str_ptr(const void *a, const void *b) { return nx_str_cmp(*(const nx_str *)a, *(const nx_str *)b); }

/* Names in a folder, sorted; "." and ".." and names that aren't UTF-8 are left out. */
NX_RT nx_R_Ls nx_b___files_list(nx_str path, int line) {
    nx_R_Ls r = {false, NULL, {"", 0, NULL}};
    char *c = nx_cstr(path);
    if (!c) { r.e = NX_BAD_PATH("list", path); return r; }
    DIR *d = opendir(c);
    free(c);
    if (!d) { r.e = nx_os_err("list", path, errno); return r; }
    nx_arr *a = nx_arr_new((int64_t)sizeof(nx_str), 0, nx_str_eretain, nx_str_erelease);
    struct dirent *ent;
    while ((ent = readdir(d)) != NULL) {
        const char *n = ent->d_name;
        if (strcmp(n, ".") == 0 || strcmp(n, "..") == 0) continue;
        size_t len = strlen(n);
        if (!nx_utf8_ok((const unsigned char *)n, (int64_t)len)) continue;
        nx_str s = nx_str_heap(n, len);
        nx_arr_push(a, &s, line);
    }
    closedir(d);
    if (a->len > 1) qsort(a->data, (size_t)a->len, sizeof(nx_str), nx_cmp_str_ptr);
    r.ok = true;
    r.v = a;
    return r;
}

/* Make a folder and any missing folders above it. */
NX_RT nx_R_v nx_b___files_make_dir(nx_str path, int line) {
    (void)line;
    nx_R_v r = {false, {"", 0, NULL}};
    char *c = nx_cstr(path);
    if (!c) { r.e = NX_BAD_PATH("make the folder", path); return r; }
    size_t n = strlen(c);
    for (size_t i = 1; i <= n; i++) {
        if (c[i] != '/' && c[i] != 0) continue;
        char keep = c[i];
        c[i] = 0;
        if (mkdir(c, 0755) != 0 && errno != EEXIST) {
            int e = errno; free(c);
            r.e = nx_os_err("make the folder", path, e);
            return r;
        }
        c[i] = keep;
    }
    struct stat st;
    bool ok = stat(c, &st) == 0 && S_ISDIR(st.st_mode);
    free(c);
    if (!ok) { r.e = nx_os_err("make the folder", path, EEXIST); return r; }
    r.ok = true;
    return r;
}

/* Remove a file, or an empty folder. Never removes a folder's contents. */
NX_RT nx_R_v nx_b___files_remove(nx_str path, int line) {
    (void)line;
    nx_R_v r = {false, {"", 0, NULL}};
    char *c = nx_cstr(path);
    if (!c) { r.e = NX_BAD_PATH("remove", path); return r; }
    struct stat st;
    int rc;
    if (lstat(c, &st) == 0 && S_ISDIR(st.st_mode)) rc = rmdir(c);
    else rc = unlink(c);
    int e = errno;
    free(c);
    if (rc != 0) { r.e = nx_os_err("remove", path, e); return r; }
    r.ok = true;
    return r;
}

/* Copy the bytes of one open file to another. Returns 0, or an errno. */
NX_RT int nx_copy_fd(int in, int out) {
    char buf[65536];
    for (;;) {
        ssize_t got = read(in, buf, sizeof buf);
        if (got < 0) { if (errno == EINTR) continue; return errno; }
        if (got == 0) return 0;
        ssize_t off = 0;
        while (off < got) {
            ssize_t w = write(out, buf + off, (size_t)(got - off));
            if (w < 0) { if (errno == EINTR) continue; return errno; }
            off += w;
        }
    }
}

/* Copy one file to `to`, all or nothing: write a temporary next to `to`,
   flush it, then rename it over. `to` must be a file path, not a folder.
   Returns 0, or an errno (with *who naming the step that failed). */
NX_RT int nx_copy_file(const char *from, const char *to, const char **who) {
    *who = "read";
    int in = open(from, O_RDONLY | O_CLOEXEC);
    if (in < 0) return errno;
    struct stat st;
    if (fstat(in, &st) != 0) { int e = errno; close(in); return e; }
    if (S_ISDIR(st.st_mode)) { close(in); return EISDIR; }
    mode_t mode = st.st_mode & 0777;
    size_t tl = strlen(to) + 64;
    char *tmp = malloc(tl);
    if (!tmp) nx_trap(0, "out of memory");
    snprintf(tmp, tl, "%s.nexa-tmp-%ld-%" PRId64, to, (long)getpid(), nx_tmp_counter++);
    *who = "copy to";
    int out = open(tmp, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, mode);
    if (out < 0) { int e = errno; close(in); free(tmp); return e; }
    int e = nx_copy_fd(in, out);
    close(in);
    if (e != 0 || fsync(out) != 0) { if (e == 0) e = errno; close(out); unlink(tmp); free(tmp); return e; }
    if (close(out) != 0) { e = errno; unlink(tmp); free(tmp); return e; }
    if (rename(tmp, to) != 0) { e = errno; unlink(tmp); free(tmp); return e; }
    free(tmp);
    return 0;
}

/* Copy a file to another path. Folders are refused. */
NX_RT nx_R_v nx_b___files_copy(nx_str from, nx_str to, int line) {
    (void)line;
    nx_R_v r = {false, {"", 0, NULL}};
    char *cf = nx_cstr(from);
    if (!cf) { r.e = NX_BAD_PATH("copy", from); return r; }
    char *ct = nx_cstr(to);
    if (!ct) { free(cf); r.e = NX_BAD_PATH("copy to", to); return r; }
    const char *who;
    int e = nx_copy_file(cf, ct, &who);
    free(cf);
    if (e != 0) { r.e = nx_os_err(who, strcmp(who, "read") == 0 ? from : to, e); free(ct); return r; }
    free(ct);
    r.ok = true;
    return r;
}

/* Move or rename. Tries rename; across filesystems, copies the file then
   removes the original. A folder can't be moved across filesystems. */
NX_RT nx_R_v nx_b___files_move(nx_str from, nx_str to, int line) {
    (void)line;
    nx_R_v r = {false, {"", 0, NULL}};
    char *cf = nx_cstr(from);
    if (!cf) { r.e = NX_BAD_PATH("move", from); return r; }
    char *ct = nx_cstr(to);
    if (!ct) { free(cf); r.e = NX_BAD_PATH("move to", to); return r; }
    if (rename(cf, ct) == 0) { free(cf); free(ct); r.ok = true; return r; }
    if (errno != EXDEV) { int e = errno; free(cf); free(ct); r.e = nx_os_err("move", from, e); return r; }
    struct stat st;
    if (lstat(cf, &st) == 0 && (S_ISDIR(st.st_mode) || !S_ISREG(st.st_mode))) {
        free(cf); free(ct);
        int plen = from.len > 300 ? 300 : (int)from.len;
        r.e = nx_fmt("can't move %.*s: it's on another filesystem (only a plain file can be moved across filesystems)", plen, from.p);
        return r;
    }
    const char *who;
    int e = nx_copy_file(cf, ct, &who);
    if (e != 0) { r.e = nx_os_err(who, strcmp(who, "read") == 0 ? from : to, e); free(cf); free(ct); return r; }
    if (unlink(cf) != 0) { e = errno; free(cf); free(ct); r.e = nx_os_err("move", from, e); return r; }
    free(cf); free(ct);
    r.ok = true;
    return r;
}

/* Remove a path and everything inside it. Doesn't follow symlinks: a link is
   removed, not what it points at. Returns 0, or an errno in *e with the
   offending path kept in a static buffer pointed at by *bad. */
NX_RT int nx_rm_rf(char *path, char **bad) {
    struct stat st;
    if (lstat(path, &st) != 0) return errno == ENOENT ? 0 : (*bad = path, errno);
    if (S_ISDIR(st.st_mode)) {
        DIR *d = opendir(path);
        if (!d) { *bad = path; return errno; }
        struct dirent *ent;
        size_t plen = strlen(path);
        while ((ent = readdir(d)) != NULL) {
            const char *n = ent->d_name;
            if (strcmp(n, ".") == 0 || strcmp(n, "..") == 0) continue;
            size_t cl = plen + 1 + strlen(n) + 1;
            char *child = malloc(cl);
            if (!child) { closedir(d); nx_trap(0, "out of memory"); }
            snprintf(child, cl, "%s/%s", path, n);
            int e = nx_rm_rf(child, bad);
            if (e != 0) {
                if (*bad == child) { static char keep[4096]; snprintf(keep, sizeof keep, "%s", child); *bad = keep; }
                free(child); closedir(d); return e;
            }
            free(child);
        }
        closedir(d);
        if (rmdir(path) != 0) { *bad = path; return errno; }
        return 0;
    }
    if (unlink(path) != 0) { *bad = path; return errno; }
    return 0;
}

/* Remove a file, or a folder and everything inside it. */
NX_RT nx_R_v nx_b___files_remove_all(nx_str path, int line) {
    (void)line;
    nx_R_v r = {false, {"", 0, NULL}};
    char *c = nx_cstr(path);
    if (!c) { r.e = NX_BAD_PATH("remove", path); return r; }
    char *bad = c;
    int e = nx_rm_rf(c, &bad);
    if (e != 0) {
        r.e = nx_fmt("can't remove %s: %s", bad, strerror(e));
        free(c);
        return r;
    }
    free(c);
    r.ok = true;
    return r;
}

/* The time a path was last changed, as Unix seconds in decimal text
   (std/files.nx turns it into an int). Works for files and folders. */
NX_RT nx_R_s nx_b___files_modified(nx_str path, int line) {
    (void)line;
    nx_R_s r = {false, {"", 0, NULL}, {"", 0, NULL}};
    char *c = nx_cstr(path);
    if (!c) { r.e = NX_BAD_PATH("find the time of", path); return r; }
    struct stat st;
    int rc = stat(c, &st);
    int e = errno;
    free(c);
    if (rc != 0) { r.e = nx_os_err("find the time of", path, e); return r; }
    r.v = nx_fmt("%lld", (long long)st.st_mtime);
    r.ok = true;
    return r;
}

/* ---- trash (the freedesktop.org spec, home trash only) ---- */

/* Make a folder and any missing folders above it. Returns 0 or an errno. */
NX_RT int nx_mkdirs(const char *path) {
    char *c = strdup(path);
    if (!c) nx_trap(0, "out of memory");
    size_t n = strlen(c);
    for (size_t i = 1; i <= n; i++) {
        if (c[i] != '/' && c[i] != 0) continue;
        char keep = c[i];
        c[i] = 0;
        if (mkdir(c, 0700) != 0 && errno != EEXIST) { int e = errno; free(c); return e; }
        c[i] = keep;
    }
    free(c);
    return 0;
}

/* The home trash directory ($XDG_DATA_HOME/Trash, else ~/.local/share/Trash),
   malloc'd. NULL if there's no home. */
NX_RT char *nx_trash_dir(void) {
    const char *d = getenv("XDG_DATA_HOME");
    char *base;
    if (d && d[0] == '/') {
        base = strdup(d);
    } else {
        const char *h = getenv("HOME");
        if (!h || h[0] != '/') return NULL;
        size_t l = strlen(h) + 32;
        base = malloc(l);
        if (!base) nx_trap(0, "out of memory");
        snprintf(base, l, "%s/.local/share", h);
    }
    if (!base) nx_trap(0, "out of memory");
    size_t l = strlen(base) + 8;
    char *t = malloc(l);
    if (!t) nx_trap(0, "out of memory");
    snprintf(t, l, "%s/Trash", base);
    free(base);
    return t;
}

/* The absolute path of `p`, keeping the last part as-is (a final symlink is
   not followed), malloc'd. NULL with *e set on failure. */
NX_RT char *nx_abs_keep_leaf(const char *p, int *e) {
    char *c = strdup(p);
    if (!c) nx_trap(0, "out of memory");
    size_t n = strlen(c);
    while (n > 1 && c[n - 1] == '/') c[--n] = 0;
    char *slash = strrchr(c, '/');
    const char *base;
    char *dir;
    if (!slash) { dir = strdup("."); base = c; }
    else if (slash == c) { dir = strdup("/"); base = slash + 1; }
    else { *slash = 0; dir = strdup(c); base = slash + 1; }
    if (!dir) nx_trap(0, "out of memory");
    if (base[0] == 0 || strcmp(base, ".") == 0 || strcmp(base, "..") == 0) { free(c); free(dir); *e = EINVAL; return NULL; }
    char rp[4096];
    if (!realpath(dir, rp)) { *e = errno; free(c); free(dir); return NULL; }
    free(dir);
    size_t l = strlen(rp) + 1 + strlen(base) + 1;
    char *out = malloc(l);
    if (!out) nx_trap(0, "out of memory");
    snprintf(out, l, "%s/%s", strcmp(rp, "/") == 0 ? "" : rp, base);
    free(c);
    return out;
}

static const char nx_hex[] = "0123456789ABCDEF";

/* Percent-encode a path for a .trashinfo Path= line (spec: URL-encode, but
   keep '/'). Returns a malloc'd string. */
NX_RT char *nx_pct_encode(const char *s) {
    size_t n = strlen(s);
    char *out = malloc(n * 3 + 1);
    if (!out) nx_trap(0, "out of memory");
    size_t j = 0;
    for (size_t i = 0; i < n; i++) {
        unsigned char ch = (unsigned char)s[i];
        if ((ch >= 'A' && ch <= 'Z') || (ch >= 'a' && ch <= 'z') ||
            (ch >= '0' && ch <= '9') || ch == '-' || ch == '_' || ch == '.' || ch == '~' || ch == '/') {
            out[j++] = (char)ch;
        } else {
            out[j++] = '%'; out[j++] = nx_hex[ch >> 4]; out[j++] = nx_hex[ch & 15];
        }
    }
    out[j] = 0;
    return out;
}

/* Decode a percent-encoded path in place-ish; returns a malloc'd string. */
NX_RT char *nx_pct_decode(const char *s, size_t n) {
    char *out = malloc(n + 1);
    if (!out) nx_trap(0, "out of memory");
    size_t j = 0;
    for (size_t i = 0; i < n; i++) {
        if (s[i] == '%' && i + 2 < n) {
            int hi = s[i + 1], lo = s[i + 2];
            const char *H = strchr(nx_hex, hi >= 'a' && hi <= 'f' ? hi - 32 : hi);
            const char *L = strchr(nx_hex, lo >= 'a' && lo <= 'f' ? lo - 32 : lo);
            if (H && L && *H && *L) { out[j++] = (char)(((H - nx_hex) << 4) | (L - nx_hex)); i += 2; continue; }
        }
        out[j++] = s[i];
    }
    out[j] = 0;
    return out;
}

/* Move a file or folder to the trash. Returns the entry's name inside the
   trash (for an undo), so the caller can restore it. */
NX_RT nx_R_s nx_b___files_trash(nx_str path, int line) {
    (void)line;
    nx_R_s r = {false, {"", 0, NULL}, {"", 0, NULL}};
    char *c = nx_cstr(path);
    if (!c) { r.e = NX_BAD_PATH("trash", path); return r; }
    int e = 0;
    char *abs = nx_abs_keep_leaf(c, &e);
    free(c);
    if (!abs) { r.e = nx_os_err("trash", path, e); return r; }
    char *tdir = nx_trash_dir();
    if (!tdir) { free(abs); r.e = nx_str_lit("can't trash: there's no home folder", 35); return r; }
    size_t fl = strlen(tdir) + 8, il = strlen(tdir) + 8;
    char *files = malloc(fl), *info = malloc(il);
    if (!files || !info) nx_trap(0, "out of memory");
    snprintf(files, fl, "%s/files", tdir);
    snprintf(info, il, "%s/info", tdir);
    if ((e = nx_mkdirs(files)) != 0 || (e = nx_mkdirs(info)) != 0) {
        free(abs); free(tdir); free(files); free(info);
        r.e = nx_fmt("can't trash %.*s: can't open the trash (%s)", (int)(path.len > 200 ? 200 : path.len), path.p, strerror(e));
        return r;
    }
    char *leaf = strrchr(abs, '/');
    leaf = leaf ? leaf + 1 : abs;
    /* find a free name in the trash */
    char entry[512], fpath[4096], ipath[4096];
    for (int k = 1; ; k++) {
        if (k == 1) snprintf(entry, sizeof entry, "%s", leaf);
        else snprintf(entry, sizeof entry, "%s.%d", leaf, k);
        snprintf(ipath, sizeof ipath, "%s/%s.trashinfo", info, entry);
        snprintf(fpath, sizeof fpath, "%s/%s", files, entry);
        int fd = open(ipath, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
        if (fd >= 0) {
            char when[32];
            time_t now = time(NULL);
            struct tm tm;
            localtime_r(&now, &tm);
            strftime(when, sizeof when, "%Y-%m-%dT%H:%M:%S", &tm);
            char *enc = nx_pct_encode(abs);
            FILE *f = fdopen(fd, "w");
            if (!f) { int ee = errno; close(fd); unlink(ipath); free(enc); free(abs); free(tdir); free(files); free(info); r.e = nx_os_err("trash", path, ee); return r; }
            fprintf(f, "[Trash Info]\nPath=%s\nDeletionDate=%s\n", enc, when);
            free(enc);
            if (fclose(f) != 0) { int ee = errno; unlink(ipath); free(abs); free(tdir); free(files); free(info); r.e = nx_os_err("trash", path, ee); return r; }
            break;
        }
        if (errno != EEXIST) { int ee = errno; free(abs); free(tdir); free(files); free(info); r.e = nx_os_err("trash", path, ee); return r; }
        if (k > 10000) { free(abs); free(tdir); free(files); free(info); r.e = nx_str_lit("can't trash: the trash is full of items with this name", 54); return r; }
    }
    if (rename(abs, fpath) != 0) {
        int ee = errno;
        unlink(ipath);
        free(abs); free(tdir); free(files); free(info);
        if (ee == EXDEV) { int plen = path.len > 200 ? 200 : (int)path.len; r.e = nx_fmt("can't trash %.*s: it's on another filesystem from the trash", plen, path.p); return r; }
        r.e = nx_os_err("trash", path, ee);
        return r;
    }
    r.v = nx_str_heap(entry, strlen(entry));
    free(abs); free(tdir); free(files); free(info);
    r.ok = true;
    return r;
}

/* Restore a trashed entry (by the name `trash` returned) to where it came
   from. Fails if something is already in that place. */
NX_RT nx_R_v nx_b___files_restore(nx_str entry, int line) {
    (void)line;
    nx_R_v r = {false, {"", 0, NULL}};
    char *ce = nx_cstr(entry);
    if (!ce) { r.e = NX_BAD_PATH("restore", entry); return r; }
    if (strchr(ce, '/')) { free(ce); r.e = nx_str_lit("a trash entry is a name, not a path", 35); return r; }
    char *tdir = nx_trash_dir();
    if (!tdir) { free(ce); r.e = nx_str_lit("can't restore: there's no home folder", 37); return r; }
    char ipath[4096], fpath[4096];
    snprintf(ipath, sizeof ipath, "%s/info/%s.trashinfo", tdir, ce);
    snprintf(fpath, sizeof fpath, "%s/files/%s", tdir, ce);
    FILE *f = fopen(ipath, "r");
    if (!f) { int e = errno; free(ce); free(tdir); r.e = nx_os_err("restore", entry, e); return r; }
    char linebuf[4800];
    char *dest = NULL;
    while (fgets(linebuf, sizeof linebuf, f)) {
        if (strncmp(linebuf, "Path=", 5) == 0) {
            size_t ln = strlen(linebuf);
            while (ln > 5 && (linebuf[ln - 1] == '\n' || linebuf[ln - 1] == '\r')) linebuf[--ln] = 0;
            dest = nx_pct_decode(linebuf + 5, ln - 5);
            break;
        }
    }
    fclose(f);
    if (!dest) { free(ce); free(tdir); r.e = nx_str_lit("can't restore: the trash record has no original path", 52); return r; }
    struct stat st;
    if (lstat(dest, &st) == 0) { free(dest); free(ce); free(tdir); int plen = entry.len > 200 ? 200 : (int)entry.len; r.e = nx_fmt("can't restore %.*s: something is already where it was", plen, entry.p); return r; }
    if (rename(fpath, dest) != 0) { int e = errno; free(dest); free(ce); free(tdir); r.e = nx_os_err("restore", entry, e); return r; }
    unlink(ipath);
    free(dest); free(ce); free(tdir);
    r.ok = true;
    return r;
}

NX_RT nx_M_s nx_b___env(nx_str name, int line) {
    (void)line;
    nx_M_s r = {false, {"", 0, NULL}};
    char *c = nx_cstr(name);
    if (!c) return r;
    const char *v = getenv(c);
    free(c);
    if (!v) return r;
    size_t len = strlen(v);
    if (!nx_utf8_ok((const unsigned char *)v, (int64_t)len)) return r;
    r.has = true;
    r.v = nx_str_heap(v, len);
    return r;
}

/* ---- time ---- */
NX_RT int64_t nx_b___time_unix(int line) { (void)line; return (int64_t)time(NULL); }
NX_RT int64_t nx_b___time_millis(int line) {
    (void)line;
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}
NX_RT void nx_b___time_sleep_ms(int64_t ms, int line) {
    (void)line;
    if (ms <= 0) return;
    struct timespec ts = {(time_t)(ms / 1000), (long)(ms % 1000) * 1000000L};
    while (nanosleep(&ts, &ts) != 0 && errno == EINTR) {}
}
NX_RT nx_R_s nx_b___time_format(int64_t t, nx_str fmt, bool utc, int line) {
    (void)line;
    nx_R_s r = {false, {"", 0, NULL}, {"", 0, NULL}};
    char *f = nx_cstr(fmt);
    if (!f) { r.e = nx_str_lit("the time format is empty or has a zero byte", 43); return r; }
    time_t tt = (time_t)t;
    struct tm tm;
    if ((utc ? gmtime_r(&tt, &tm) : localtime_r(&tt, &tm)) == NULL) {
        free(f);
        r.e = nx_str_lit("that time can't be shown as a date", 34);
        return r;
    }
    char buf[512];
    size_t n = strftime(buf, sizeof buf, f, &tm);
    free(f);
    if (n == 0) { r.e = nx_str_lit("the formatted time would be empty or too long", 45); return r; }
    r.ok = true;
    r.v = nx_str_heap(buf, n);
    return r;
}

/* ---- one request over a unix socket: send a line, read one line back ---- */
/* One request over a Unix socket, done by plain C that touches no
   NexaLang memory (no nx_alloc, no counts, no traps), so a window can run
   it on a helper thread and keep drawing meanwhile (see nx_run_blocking).
   The message is borrowed: no NexaLang code runs until the job is done. */
typedef struct {
    struct sockaddr_un addr;
    const char *msg; size_t msglen;
    int64_t timeout_ms;
    char *buf; size_t n; /* the reply (malloc'd), when stage == 0 */
    int stage, err;      /* stage: 0 done, 1 socket, 2 connect, 3 send, 4 read, 5 too long, 6 no memory */
} nx_sock_job;

__attribute__((unused)) static void nx_sock_job_run(void *arg) {
    nx_sock_job *j = arg;
    j->buf = NULL; j->n = 0; j->err = 0;
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0) { j->stage = 1; j->err = errno; return; }
    if (j->timeout_ms > 0) {
        struct timeval tv = {(time_t)(j->timeout_ms / 1000), (suseconds_t)((j->timeout_ms % 1000) * 1000)};
        setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
        setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
    }
    if (connect(fd, (struct sockaddr *)&j->addr, sizeof j->addr) != 0) { j->stage = 2; j->err = errno; close(fd); return; }
    size_t off = 0;
    while (off < j->msglen) {
        ssize_t w = send(fd, j->msg + off, j->msglen - off, MSG_NOSIGNAL);
        if (w < 0) { if (errno == EINTR) continue; j->stage = 3; j->err = errno; close(fd); return; }
        off += (size_t)w;
    }
    size_t cap = 4096, n = 0;
    char *buf = malloc(cap);
    if (!buf) { j->stage = 6; close(fd); return; }
    for (;;) {
        if (n == cap) {
            if (cap >= ((size_t)1 << 20)) { free(buf); close(fd); j->stage = 5; return; }
            char *nb = realloc(buf, cap * 2);
            if (!nb) { free(buf); close(fd); j->stage = 6; return; }
            buf = nb; cap *= 2;
        }
        ssize_t got = recv(fd, buf + n, cap - n, 0);
        if (got < 0) {
            if (errno == EINTR) continue;
            j->stage = 4; j->err = errno; free(buf); close(fd); return;
        }
        if (got == 0) break;
        char *nl = memchr(buf + n, '\n', (size_t)got);
        n += (size_t)got;
        if (nl) { n = (size_t)(nl - buf); break; }
    }
    close(fd);
    j->stage = 0; j->buf = buf; j->n = n;
}

/* How a blocking job runs: directly (NULL), or, once a window is open, on
   a helper thread while the window keeps drawing (set by the ui runtime). */
__attribute__((unused)) static void (*nx_run_blocking)(void (*fn)(void *), void *arg);

NX_RT nx_R_s nx_b___unix_request(nx_str path, nx_str msg, int64_t timeout_ms, int line) {
    (void)line;
    nx_R_s r = {false, {"", 0, NULL}, {"", 0, NULL}};
    nx_sock_job j;
    memset(&j, 0, sizeof j);
    j.addr.sun_family = AF_UNIX;
    if (path.len <= 0 || path.len >= (int64_t)sizeof j.addr.sun_path || memchr(path.p, 0, (size_t)path.len)) {
        r.e = nx_str_lit("the socket path is empty, too long or has a zero byte", 53);
        return r;
    }
    memcpy(j.addr.sun_path, path.p, (size_t)path.len);
    j.msg = msg.p; j.msglen = (size_t)msg.len; j.timeout_ms = timeout_ms;
    if (nx_run_blocking) nx_run_blocking(nx_sock_job_run, &j);
    else nx_sock_job_run(&j);
    switch (j.stage) {
    case 0: break;
    case 1: r.e = nx_os_err("open a socket for", path, j.err); return r;
    case 2: r.e = nx_os_err("connect to", path, j.err); return r;
    case 3: r.e = nx_os_err("send to", path, j.err); return r;
    case 4:
        r.e = (j.err == EAGAIN || j.err == EWOULDBLOCK) ? nx_str_lit("no reply in time", 16) : nx_os_err("read the reply from", path, j.err);
        return r;
    case 5: r.e = nx_str_lit("the reply is longer than 1 MiB", 30); return r;
    default: nx_trap(0, "out of memory");
    }
    if (!nx_utf8_ok((const unsigned char *)j.buf, (int64_t)j.n)) { free(j.buf); r.e = nx_str_lit("the reply isn't UTF-8 text", 26); return r; }
    r.ok = true;
    r.v = nx_str_heap(j.buf, j.n);
    free(j.buf);
    return r;
}
