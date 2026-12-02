#include "kernels.h"
#include <riscv_vector.h>

/* The build compiles this file once for each entry in variants.def. */
#define ELEMENT_I(S) uint##S##_t
#define ELEMENT(S) ELEMENT_I(S)
#define VECTOR_I(S, L) vuint##S##L##_t
#define VECTOR(S, L) VECTOR_I(S, L)
#define SETVL_I(S, L) __riscv_vsetvl_e##S##L
#define SETVL(S, L) SETVL_I(S, L)
#define LOAD_I(S, L) __riscv_vle##S##_v_u##S##L
#define LOAD(S, L) LOAD_I(S, L)
#define STORE_I(S, L) __riscv_vse##S##_v_u##S##L
#define STORE(S, L) STORE_I(S, L)
#define BROADCAST_I(S, L) __riscv_vmv_v_x_u##S##L
#define BROADCAST(S, L) BROADCAST_I(S, L)
#define OP_I(K, S, L, SUFFIX) __riscv_##K##_vv_u##S##L##SUFFIX
#define OP(K, S, L, SUFFIX) OP_I(K, S, L, SUFFIX)
#if BENCH_TU
#define ARITH(K) OP(K, BENCH_SEW, BENCH_LMUL, _tu)
#else
#define ARITH(K) OP(K, BENCH_SEW, BENCH_LMUL, )
#endif
#define FUNCTION(K) KERNEL_NAME(K, BENCH_SEW, BENCH_LMUL, BENCH_TAIL)
#define PTR(P) ((const element_t *)(P))
typedef ELEMENT(BENCH_SEW) element_t;
typedef VECTOR(BENCH_SEW, BENCH_LMUL) vector_t;

/* Every row is independently strip-mined: a short row is never packed with
 * its successor to fill VLMAX. The final row may be shorter than row_length.
 */
#define FOREACH_CHUNK(P) \
    for (size_t row = 0, end; row < (P)->n; row = end) \
        for (size_t i = row, vl, once = \
                 (end = row + ((P)->n - row < (P)->row_length ? \
                         (P)->n - row : (P)->row_length), 1); \
             once && i < end && (vl = SETVL(BENCH_SEW, BENCH_LMUL)(end - i)); i += vl)

__attribute__((noinline))
void FUNCTION(macc)(const struct kernel_args *p)
{
    FOREACH_CHUNK(p) {
        vector_t a = LOAD(BENCH_SEW, BENCH_LMUL)(PTR(p->a) + i, vl);
        vector_t b = LOAD(BENCH_SEW, BENCH_LMUL)(PTR(p->b) + i, vl);
        vector_t c = LOAD(BENCH_SEW, BENCH_LMUL)(PTR(p->c) + i, vl);
        vector_t y = ARITH(vmacc)(c, a, b, vl);
        STORE(BENCH_SEW, BENCH_LMUL)((element_t *)p->out + i, y, vl);
    }
}

__attribute__((noinline))
void FUNCTION(nmsac)(const struct kernel_args *p)
{
    FOREACH_CHUNK(p) {
        vector_t a = LOAD(BENCH_SEW, BENCH_LMUL)(PTR(p->a) + i, vl);
        vector_t b = LOAD(BENCH_SEW, BENCH_LMUL)(PTR(p->b) + i, vl);
        vector_t c = LOAD(BENCH_SEW, BENCH_LMUL)(PTR(p->c) + i, vl);
        vector_t y = ARITH(vnmsac)(c, a, b, vl);
        STORE(BENCH_SEW, BENCH_LMUL)((element_t *)p->out + i, y, vl);
    }
}

__attribute__((noinline))
void FUNCTION(madd)(const struct kernel_args *p)
{
    FOREACH_CHUNK(p) {
        vector_t a = LOAD(BENCH_SEW, BENCH_LMUL)(PTR(p->a) + i, vl);
        vector_t b = LOAD(BENCH_SEW, BENCH_LMUL)(PTR(p->b) + i, vl);
        vector_t c = LOAD(BENCH_SEW, BENCH_LMUL)(PTR(p->c) + i, vl);
        vector_t y = ARITH(vmadd)(c, a, b, vl);
        STORE(BENCH_SEW, BENCH_LMUL)((element_t *)p->out + i, y, vl);
    }
}

__attribute__((noinline))
void FUNCTION(nmsub)(const struct kernel_args *p)
{
    FOREACH_CHUNK(p) {
        vector_t a = LOAD(BENCH_SEW, BENCH_LMUL)(PTR(p->a) + i, vl);
        vector_t b = LOAD(BENCH_SEW, BENCH_LMUL)(PTR(p->b) + i, vl);
        vector_t c = LOAD(BENCH_SEW, BENCH_LMUL)(PTR(p->c) + i, vl);
        vector_t y = ARITH(vnmsub)(c, a, b, vl);
        STORE(BENCH_SEW, BENCH_LMUL)((element_t *)p->out + i, y, vl);
    }
}

__attribute__((noinline))
void FUNCTION(horner)(const struct kernel_args *p)
{
    FOREACH_CHUNK(p) {
        vector_t x = LOAD(BENCH_SEW, BENCH_LMUL)(PTR(p->a) + i, vl);
        vector_t y = LOAD(BENCH_SEW, BENCH_LMUL)(PTR(p->c) + i, vl);
        for (size_t k = 0; k < p->stages; k++) {
            vector_t coefficient = BROADCAST(BENCH_SEW, BENCH_LMUL)(PTR(p->coeff)[k], vl);
            y = ARITH(vmadd)(y, x, coefficient, vl);
        }
        STORE(BENCH_SEW, BENCH_LMUL)((element_t *)p->out + i, y, vl);
    }
}

__attribute__((noinline))
void FUNCTION(dot8)(const struct kernel_args *p)
{
    FOREACH_CHUNK(p) {
        vector_t y = LOAD(BENCH_SEW, BENCH_LMUL)(PTR(p->c) + i, vl);
        for (size_t k = 0; k < 8; k++) {
            const size_t offset = k * p->n + i;
            vector_t a = LOAD(BENCH_SEW, BENCH_LMUL)(PTR(p->a) + offset, vl);
            vector_t b = LOAD(BENCH_SEW, BENCH_LMUL)(PTR(p->b) + offset, vl);
            y = ARITH(vmacc)(y, a, b, vl);
        }
        STORE(BENCH_SEW, BENCH_LMUL)((element_t *)p->out + i, y, vl);
    }
}
