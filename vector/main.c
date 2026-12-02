#define _POSIX_C_SOURCE 200809L
#include "kernels.h"
#include <errno.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static const char *names[K_COUNT] = {
    "macc", "nmsac", "madd", "nmsub", "horner", "dot8"
};
struct variant {
    unsigned sew;
    const char *lmul, *tail_policy;
    kernel_fn functions[K_COUNT];
};
#define V(S, L, T) { S, #L, #T, { \
    KERNEL_NAME(macc, S, L, T), KERNEL_NAME(nmsac, S, L, T), \
    KERNEL_NAME(madd, S, L, T), KERNEL_NAME(nmsub, S, L, T), \
    KERNEL_NAME(horner, S, L, T), KERNEL_NAME(dot8, S, L, T) } },
static const struct variant variants[] = {
#include "variants.def"
};
#undef V

static size_t number(const char *s, const char *name, int zero_ok)
{
    char *end;
    errno = 0;
    unsigned long long value = strtoull(s, &end, 10);
    if (!*s || *s == '-' || *end || errno || value > SIZE_MAX ||
        (!zero_ok && !value)) {
        fprintf(stderr, "Invalid %s: %s\n", name, s);
        exit(2);
    }
    return (size_t)value;
}

static void *buffer(size_t count, unsigned sew)
{
    void *p;
    if (count > SIZE_MAX / (sew / 8) ||
        posix_memalign(&p, 64, count * (sew / 8))) {
        fprintf(stderr, "Allocation failed\n");
        exit(2);
    }
    return p;
}

static uint64_t next_value(uint64_t *state)
{
    uint64_t x = *state;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    *state = x;
    return x;
}

static void put(void *p, size_t i, unsigned sew, uint64_t value)
{
    switch (sew) {
    case 8: ((uint8_t *)p)[i] = value; break;
    case 16: ((uint16_t *)p)[i] = value; break;
    case 32: ((uint32_t *)p)[i] = value; break;
    case 64: ((uint64_t *)p)[i] = value; break;
    }
}

static uint64_t get(const void *p, size_t i, unsigned sew)
{
    switch (sew) {
    case 8: return ((const uint8_t *)p)[i];
    case 16: return ((const uint16_t *)p)[i];
    case 32: return ((const uint32_t *)p)[i];
    case 64: return ((const uint64_t *)p)[i];
    }
    return 0;
}

int main(int argc, char **argv)
{
    if (argc != 7 && argc != 10) {
        fprintf(stderr, "Usage: bench KERNEL N STAGES ROW_LENGTH REPETITIONS WARMUPS [SEW LMUL TAIL]\n");
        return 2;
    }
    enum kernel_id id;
    for (id = 0; id < K_COUNT && strcmp(names[id], argv[1]); id++) { }
    if (id == K_COUNT) {
        fprintf(stderr, "Unknown kernel: %s\n", argv[1]);
        return 2;
    }
    size_t n = number(argv[2], "N", 0);
    size_t stages = number(argv[3], "STAGES", 0);
    size_t row_length = number(argv[4], "ROW_LENGTH", 0);
    size_t repetitions = number(argv[5], "REPETITIONS", 0);
    size_t warmups = number(argv[6], "WARMUPS", 1);
    size_t sew_arg = argc == 10 ? number(argv[7], "SEW", 0) : 32;
    const char *lmul = argc == 10 ? argv[8] : "m1";
    const char *tail = argc == 10 ? argv[9] : "ta";
    const struct variant *variant = NULL;
    for (size_t i = 0; i < sizeof(variants) / sizeof(variants[0]); i++) {
        if (variants[i].sew == sew_arg && !strcmp(variants[i].lmul, lmul) &&
            !strcmp(variants[i].tail_policy, tail)) {
            variant = &variants[i];
            break;
        }
    }
    if (!variant) {
        fprintf(stderr, "Unsupported SEW/LMUL/tail policy: %zu/%s/%s\n", sew_arg, lmul, tail);
        return 2;
    }
    unsigned sew = variant->sew;
    if (n > SIZE_MAX / (8 * (sew / 8)) || stages > 1024) {
        fprintf(stderr, "N or STAGES exceeds supported limits\n");
        return 2;
    }
    size_t input_n = id == K_DOT8 ? 8 * n : n;
    void *a = buffer(input_n, sew), *b = buffer(input_n, sew), *c = buffer(n, sew);
    void *coeff = buffer(stages, sew), *out = buffer(n, sew), *reference = buffer(n, sew);
    uint64_t state = UINT64_C(0x243f6a8885a308d3);
    for (size_t i = 0; i < input_n; i++) {
        put(a, i, sew, next_value(&state));
        put(b, i, sew, next_value(&state));
    }
    for (size_t i = 0; i < n; i++) {
        put(c, i, sew, next_value(&state));
        put(out, i, sew, UINT64_C(0xdeadbeefdeadbeef));
    }
    for (size_t i = 0; i < stages; i++) {
        put(coeff, i, sew, next_value(&state));
    }
    uint64_t maximum = sew == 64 ? UINT64_MAX : (UINT64_C(1) << sew) - 1;
    uint64_t sign_bit = UINT64_C(1) << (sew - 1);
    const uint64_t edge_a[] = {0, 1, maximum, maximum, sign_bit,
                              sign_bit - 1, maximum - 1, UINT64_C(0xaaaaaaaaaaaaaaaa)};
    const uint64_t edge_b[] = {maximum, maximum, maximum, 2, sign_bit,
                              2, maximum - 1, UINT64_C(0x5555555555555555)};
    const uint64_t edge_c[] = {0, maximum, 1, 0, maximum, sign_bit, 1, maximum};
    for (size_t i = 0; i < 8 && i < input_n; i++) {
        put(a, i, sew, edge_a[i]);
        put(b, i, sew, edge_b[i]);
    }
    for (size_t i = 0; i < 8 && i < n; i++) {
        put(c, i, sew, edge_c[i]);
    }
    struct kernel_args p = { a, b, c, coeff, out, n, stages, row_length };
    scalar_reference(id, &p, reference, sew);
    kernel_fn fn = variant->functions[id];
    for (size_t i = 0; i < warmups; i++) {
        fn(&p);
    }
    struct timespec begin, end;
    __asm__ volatile("" ::: "memory");
    if (clock_gettime(CLOCK_MONOTONIC, &begin)) {
        perror("clock_gettime");
        return 2;
    }
    __asm__ volatile("" ::: "memory");
    for (size_t i = 0; i < repetitions; i++) {
        fn(&p);
    }
    __asm__ volatile("" ::: "memory");
    if (clock_gettime(CLOCK_MONOTONIC, &end)) {
        perror("clock_gettime");
        return 2;
    }
    __asm__ volatile("" ::: "memory");
    uint64_t total_ns = (uint64_t)(end.tv_sec - begin.tv_sec) * UINT64_C(1000000000)
                        + end.tv_nsec - begin.tv_nsec;
    uint64_t checksum = UINT64_C(14695981039346656037);
    for (size_t i = 0; i < n; i++) {
        uint64_t got = get(out, i, sew), expected = get(reference, i, sew);
        if (got != expected) {
            fprintf(stderr, "Mismatch kernel=%s sew=%u lmul=%s tail=%s index=%zu got=%016" PRIx64
                    " expected=%016" PRIx64 "\n", names[id], sew, lmul, tail, i, got, expected);
            return 1;
        }
        for (unsigned shift = 0; shift < sew; shift += 8) {
            checksum ^= (got >> shift) & 255;
            checksum *= UINT64_C(1099511628211);
        }
    }
    uint64_t vlenb;
    __asm__ volatile("csrr %0,vlenb" : "=r"(vlenb));
    printf("{\"kernel\":\"%s\",\"n\":%zu,\"stages\":%zu,\"row_length\":%zu,"
           "\"repetitions\":%zu,\"warmups\":%zu,\"vlenb\":%" PRIu64 ","
           "\"sew\":%u,\"lmul\":\"%s\",\"tail_policy\":\"%s\","
           "\"total_ns\":%" PRIu64 ",\"checksum\":\"%016" PRIx64 "\",\"verified\":true}\n",
           names[id], n, stages, row_length, repetitions, warmups, vlenb,
           sew, lmul, tail, total_ns, checksum);
    free(reference); free(out); free(coeff); free(c); free(b); free(a);
    return 0;
}
