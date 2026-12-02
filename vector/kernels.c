/* AI-assisted local experiment only; not intended for upstream submission. */
#include "kernels.h"
#include <riscv_vector.h>

/* Every row is independently strip-mined: a short row is never packed with
 * its successor to fill VLMAX. The final row may be shorter than row_length.
 */
#define FOREACH_CHUNK(P) \
    for (size_t row = 0, end; row < (P)->n; row = end) \
        for (size_t i = row, vl, once = \
                 (end = row + ((P)->n - row < (P)->row_length ? \
                         (P)->n - row : (P)->row_length), 1); \
             once && i < end && (vl = __riscv_vsetvl_e32m1(end - i)); i += vl)

__attribute__((noinline))
void kernel_macc(const struct kernel_args *p)
{
    FOREACH_CHUNK(p) {
        vuint32m1_t a = __riscv_vle32_v_u32m1(p->a + i, vl);
        vuint32m1_t b = __riscv_vle32_v_u32m1(p->b + i, vl);
        vuint32m1_t c = __riscv_vle32_v_u32m1(p->c + i, vl);
        vuint32m1_t y = __riscv_vmacc_vv_u32m1(c, a, b, vl);
        __riscv_vse32_v_u32m1(p->out + i, y, vl);
    }
}

__attribute__((noinline))
void kernel_nmsac(const struct kernel_args *p)
{
    FOREACH_CHUNK(p) {
        vuint32m1_t a = __riscv_vle32_v_u32m1(p->a + i, vl);
        vuint32m1_t b = __riscv_vle32_v_u32m1(p->b + i, vl);
        vuint32m1_t c = __riscv_vle32_v_u32m1(p->c + i, vl);
        vuint32m1_t y = __riscv_vnmsac_vv_u32m1(c, a, b, vl);
        __riscv_vse32_v_u32m1(p->out + i, y, vl);
    }
}

__attribute__((noinline))
void kernel_madd(const struct kernel_args *p)
{
    FOREACH_CHUNK(p) {
        vuint32m1_t a = __riscv_vle32_v_u32m1(p->a + i, vl);
        vuint32m1_t b = __riscv_vle32_v_u32m1(p->b + i, vl);
        vuint32m1_t c = __riscv_vle32_v_u32m1(p->c + i, vl);
        vuint32m1_t y = __riscv_vmadd_vv_u32m1(c, a, b, vl);
        __riscv_vse32_v_u32m1(p->out + i, y, vl);
    }
}

__attribute__((noinline))
void kernel_nmsub(const struct kernel_args *p)
{
    FOREACH_CHUNK(p) {
        vuint32m1_t a = __riscv_vle32_v_u32m1(p->a + i, vl);
        vuint32m1_t b = __riscv_vle32_v_u32m1(p->b + i, vl);
        vuint32m1_t c = __riscv_vle32_v_u32m1(p->c + i, vl);
        vuint32m1_t y = __riscv_vnmsub_vv_u32m1(c, a, b, vl);
        __riscv_vse32_v_u32m1(p->out + i, y, vl);
    }
}

__attribute__((noinline))
void kernel_horner(const struct kernel_args *p)
{
    FOREACH_CHUNK(p) {
        vuint32m1_t x = __riscv_vle32_v_u32m1(p->a + i, vl);
        vuint32m1_t y = __riscv_vle32_v_u32m1(p->c + i, vl);
        for (size_t k = 0; k < p->stages; k++) {
            vuint32m1_t coefficient = __riscv_vmv_v_x_u32m1(p->coeff[k], vl);
            y = __riscv_vmadd_vv_u32m1(y, x, coefficient, vl);
        }
        __riscv_vse32_v_u32m1(p->out + i, y, vl);
    }
}

__attribute__((noinline))
void kernel_dot8(const struct kernel_args *p)
{
    FOREACH_CHUNK(p) {
        vuint32m1_t y = __riscv_vle32_v_u32m1(p->c + i, vl);
        for (size_t k = 0; k < 8; k++) {
            const size_t offset = k * p->n + i;
            vuint32m1_t a = __riscv_vle32_v_u32m1(p->a + offset, vl);
            vuint32m1_t b = __riscv_vle32_v_u32m1(p->b + offset, vl);
            y = __riscv_vmacc_vv_u32m1(y, a, b, vl);
        }
        __riscv_vse32_v_u32m1(p->out + i, y, vl);
    }
}
