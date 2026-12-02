/* AI-assisted local experiment only; not intended for upstream submission. */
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
static kernel_fn functions[K_COUNT] = {
    kernel_macc, kernel_nmsac, kernel_madd, kernel_nmsub, kernel_horner, kernel_dot8
};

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

static uint32_t *buffer(size_t count)
{
    void *p;
    if (count > SIZE_MAX / sizeof(uint32_t) ||
        posix_memalign(&p, 64, count * sizeof(uint32_t))) {
        fprintf(stderr, "Allocation failed\n");
        exit(2);
    }
    return p;
}

static uint32_t next_value(uint64_t *state)
{
    uint64_t x = *state;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    *state = x;
    return (uint32_t)(x ^ (x >> 32));
}

int main(int argc, char **argv)
{
    if (argc != 7) {
        fprintf(stderr, "Usage: bench KERNEL N STAGES ROW_LENGTH REPETITIONS WARMUPS\n");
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
    if (n > SIZE_MAX / (8 * sizeof(uint32_t)) || stages > 1024) {
        fprintf(stderr, "N or STAGES exceeds supported limits\n");
        return 2;
    }
    size_t input_n = id == K_DOT8 ? 8 * n : n;
    uint32_t *a = buffer(input_n), *b = buffer(input_n), *c = buffer(n);
    uint32_t *coeff = buffer(stages), *out = buffer(n), *reference = buffer(n);
    uint64_t state = UINT64_C(0x243f6a8885a308d3);
    for (size_t i = 0; i < input_n; i++) {
        a[i] = next_value(&state);
        b[i] = next_value(&state);
    }
    for (size_t i = 0; i < n; i++) {
        c[i] = next_value(&state);
        out[i] = UINT32_C(0xdeadbeef);
    }
    for (size_t i = 0; i < stages; i++) {
        coeff[i] = next_value(&state);
    }
    struct kernel_args p = { a, b, c, coeff, out, n, stages, row_length };
    scalar_reference(id, &p, reference);
    kernel_fn fn = functions[id];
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
        if (out[i] != reference[i]) {
            fprintf(stderr, "Mismatch kernel=%s index=%zu got=%08" PRIx32
                    " expected=%08" PRIx32 "\n", names[id], i, out[i], reference[i]);
            return 1;
        }
        for (unsigned shift = 0; shift < 32; shift += 8) {
            checksum ^= (out[i] >> shift) & 255;
            checksum *= UINT64_C(1099511628211);
        }
    }
    uint64_t vlenb;
    __asm__ volatile("csrr %0,vlenb" : "=r"(vlenb));
    printf("{\"kernel\":\"%s\",\"n\":%zu,\"stages\":%zu,\"row_length\":%zu,"
           "\"repetitions\":%zu,\"warmups\":%zu,\"vlenb\":%" PRIu64 ","
           "\"total_ns\":%" PRIu64 ",\"checksum\":\"%016" PRIx64 "\",\"verified\":true}\n",
           names[id], n, stages, row_length, repetitions, warmups, vlenb,
           total_ns, checksum);
    free(reference); free(out); free(coeff); free(c); free(b); free(a);
    return 0;
}
