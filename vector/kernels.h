#ifndef RVV_VECTOR_KERNELS_H
#define RVV_VECTOR_KERNELS_H

#include <stddef.h>
#include <stdint.h>

enum kernel_id { K_MACC, K_NMSAC, K_MADD, K_NMSUB, K_HORNER, K_DOT8, K_COUNT };

struct kernel_args {
    const void *a, *b, *c, *coeff;
    void *out;
    size_t n, stages, row_length;
};

typedef void (*kernel_fn)(const struct kernel_args *);

#define KERNEL_NAME_I(K, S, L, T) kernel_##K##_e##S##_##L##_##T
#define KERNEL_NAME(K, S, L, T) KERNEL_NAME_I(K, S, L, T)
#define V(S, L, T) \
    void KERNEL_NAME(macc, S, L, T)(const struct kernel_args *); \
    void KERNEL_NAME(nmsac, S, L, T)(const struct kernel_args *); \
    void KERNEL_NAME(madd, S, L, T)(const struct kernel_args *); \
    void KERNEL_NAME(nmsub, S, L, T)(const struct kernel_args *); \
    void KERNEL_NAME(horner, S, L, T)(const struct kernel_args *); \
    void KERNEL_NAME(dot8, S, L, T)(const struct kernel_args *);
#include "variants.def"
#undef V

void scalar_reference(enum kernel_id, const struct kernel_args *, void *, unsigned);

#endif
