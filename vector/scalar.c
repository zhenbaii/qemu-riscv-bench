/* AI-assisted local experiment only; not intended for upstream submission. */
#include "kernels.h"

/* This independent oracle is compiled without vectorization or LTO. All
 * operations are unsigned and deliberately wrap modulo 2^32.
 */
void scalar_reference(enum kernel_id id, const struct kernel_args *p,
                      uint32_t *reference)
{
    for (size_t i = 0; i < p->n; i++) {
        uint32_t y = p->c[i];
        switch (id) {
        case K_MACC:
            y += p->a[i] * p->b[i];
            break;
        case K_NMSAC:
            y -= p->a[i] * p->b[i];
            break;
        case K_MADD:
            y = y * p->a[i] + p->b[i];
            break;
        case K_NMSUB:
            y = p->b[i] - y * p->a[i];
            break;
        case K_HORNER:
            for (size_t k = 0; k < p->stages; k++) {
                y = y * p->a[i] + p->coeff[k];
            }
            break;
        case K_DOT8:
            for (size_t k = 0; k < 8; k++) {
                y += p->a[k * p->n + i] * p->b[k * p->n + i];
            }
            break;
        default:
            return;
        }
        reference[i] = y;
    }
}
