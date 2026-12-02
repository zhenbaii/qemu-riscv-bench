/* AI-assisted local experiment only; not intended for upstream submission. */
#ifndef RVV_VECTOR_KERNELS_H
#define RVV_VECTOR_KERNELS_H

#include <stddef.h>
#include <stdint.h>

enum kernel_id { K_MACC, K_NMSAC, K_MADD, K_NMSUB, K_HORNER, K_DOT8, K_COUNT };

struct kernel_args {
    const uint32_t *a, *b, *c, *coeff;
    uint32_t *out;
    size_t n, stages, row_length;
};

typedef void (*kernel_fn)(const struct kernel_args *);

void kernel_macc(const struct kernel_args *);
void kernel_nmsac(const struct kernel_args *);
void kernel_madd(const struct kernel_args *);
void kernel_nmsub(const struct kernel_args *);
void kernel_horner(const struct kernel_args *);
void kernel_dot8(const struct kernel_args *);
void scalar_reference(enum kernel_id, const struct kernel_args *, uint32_t *);

#endif
