#include "kernels.h"

/* Independent scalar oracle, built without vectorization or LTO. uint64_t
 * intermediates avoid signed integer promotion for uint8_t/uint16_t products.
 * Narrowing each result implements modulo 2^SEW; uint64_t wraps naturally.
 */
#define REFERENCE(S) \
static void reference_##S(enum kernel_id id, const struct kernel_args *p, \
                          void *output) \
{ \
    const uint##S##_t *a = p->a, *b = p->b, *c = p->c, *coeff = p->coeff; \
    uint##S##_t *reference = output; \
    for (size_t i = 0; i < p->n; i++) { \
        uint##S##_t y = c[i]; \
        switch (id) { \
        case K_MACC: \
            y = (uint64_t)y + (uint64_t)a[i] * b[i]; \
            break; \
        case K_NMSAC: \
            y = (uint64_t)y - (uint64_t)a[i] * b[i]; \
            break; \
        case K_MADD: \
            y = (uint64_t)y * a[i] + b[i]; \
            break; \
        case K_NMSUB: \
            y = (uint64_t)b[i] - (uint64_t)y * a[i]; \
            break; \
        case K_HORNER: \
            for (size_t k = 0; k < p->stages; k++) { \
                y = (uint64_t)y * a[i] + coeff[k]; \
            } \
            break; \
        case K_DOT8: \
            for (size_t k = 0; k < 8; k++) { \
                y = (uint64_t)y + (uint64_t)a[k * p->n + i] * b[k * p->n + i]; \
            } \
            break; \
        default: \
            return; \
        } \
        reference[i] = y; \
    } \
}

REFERENCE(8)
REFERENCE(16)
REFERENCE(32)
REFERENCE(64)

void scalar_reference(enum kernel_id id, const struct kernel_args *p,
                      void *reference, unsigned sew)
{
    switch (sew) {
    case 8: reference_8(id, p, reference); break;
    case 16: reference_16(id, p, reference); break;
    case 32: reference_32(id, p, reference); break;
    case 64: reference_64(id, p, reference); break;
    }
}
