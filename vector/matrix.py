"""Shared RVV case construction for recipe previews and measurement runs."""
from __future__ import annotations

LMUL = {"mf4": (1, 4), "mf2": (1, 2), "m1": (1, 1),
        "m2": (2, 1), "m4": (4, 1), "m8": (8, 1)}
BASIC_KERNELS = ("macc", "nmsac", "madd", "nmsub")
KERNELS = (*BASIC_KERNELS, "horner", "dot8")
BASE_VARIANT = {"sew": 32, "lmul": "m1", "tail_policy": "ta"}
DIMENSIONS = ("sew", "lmul", "tail_policy", "vlmax", "vector_bytes")


def validate_variants(variants):
    if not isinstance(variants, list) or not variants:
        raise ValueError("variants must be a nonempty list")
    seen = set()
    for variant in variants:
        if not isinstance(variant, dict) or set(variant) != set(BASE_VARIANT):
            raise ValueError("each variant requires exactly sew, lmul and tail_policy")
        sew, lmul, policy = (variant[key] for key in BASE_VARIANT)
        if type(sew) is not int or sew not in (8, 16, 32, 64):
            raise ValueError("SEW must be 8, 16, 32 or 64")
        if not isinstance(lmul, str) or lmul not in LMUL or policy not in ("ta", "tu"):
            raise ValueError("invalid LMUL or tail policy")
        numerator, denominator = LMUL[lmul]
        if sew * denominator > 64 * numerator:
            raise ValueError(f"e{sew},{lmul} is unsupported with ELEN=64")
        identity = (sew, lmul, policy)
        if identity in seen:
            raise ValueError(f"duplicate variant: {identity}")
        seen.add(identity)
    if BASE_VARIANT not in variants:
        raise ValueError("variants must include the normal-array e32,m1,ta configuration")


def make_cases(settings, variants):
    """Build the matrix without guessing whether the host emits SIMD or a helper."""
    validate_variants(variants)
    kernels, sizes, vlens = (settings[key] for key in ("kernels", "sizes", "vlens"))
    for key, values in (("kernels", kernels), ("sizes", sizes), ("vlens", vlens)):
        if not isinstance(values, list) or not values or len(values) != len(set(values)):
            raise ValueError(f"{key} must be a nonempty list without duplicates")
    if (any(kernel not in KERNELS for kernel in kernels) or
            any(type(n) is not int or n < 1 for n in sizes) or
            any(type(vlen) is not int or vlen not in (128, 256) for vlen in vlens)):
        raise ValueError("invalid kernel, array size or VLEN")
    for key in ("stages", "configuration_size", "short_rows_size"):
        minimum = 0 if key == "configuration_size" else 1
        if type(settings[key]) is not int or settings[key] < minimum:
            raise ValueError(f"{key} must be an integer >= {minimum}")
    if "dot8" in kernels and settings["stages"] != 8:
        raise ValueError("dot8 requires exactly eight stages")
    if type(settings["no_short_rows"]) is not bool:
        raise ValueError("no_short_rows must be boolean")
    cases = []

    def add(group, kernel, variant, vlen, n=None):
        numerator, denominator = LMUL[variant["lmul"]]
        vector_bytes = vlen * numerator // (8 * denominator)
        vlmax = vector_bytes * 8 // variant["sew"]
        if vlmax < 1:
            raise ValueError("configuration has no active elements")
        if group == "configuration":
            n = settings["configuration_size"] or 2 * vlmax + 3
            if n < 2 * vlmax:
                raise ValueError("configuration_size must allow at least one guaranteed full vector")
        elif group == "shortrows":
            n = settings["short_rows_size"]
        row_length = min(3, vlmax - 1) if group == "shortrows" else n
        if row_length < 1:
            raise ValueError("shortrows requires VLMAX > 1")
        case = {"group": group, "kernel": kernel, **variant, "n": n,
                "stages": settings["stages"], "row_length": row_length,
                "vlen": vlen, "vlmax": vlmax, "vector_bytes": vector_bytes,
                "gvec_eligible_full": (group != "shortrows" and n >= vlmax and vector_bytes >= 8 and
                                       not (numerator < denominator and variant["tail_policy"] == "ta"))}
        case["id"] = (f"{group}-{kernel}-e{variant['sew']}-{variant['lmul']}-"
                      f"{variant['tail_policy']}-n{n}-s{settings['stages']}-r{row_length}-v{vlen}")
        case["arithmetic_ops_per_element"] = 2 * settings["stages"] if kernel in ("horner", "dot8") else 2
        cases.append(case)

    for kernel in kernels:
        for n in sizes:
            for vlen in vlens:
                add("normal", kernel, BASE_VARIANT, vlen, n)
    for variant in variants:
        if variant == BASE_VARIANT:
            continue
        for kernel in BASIC_KERNELS:
            if kernel in kernels:
                for vlen in vlens:
                    add("configuration", kernel, variant, vlen)
    if not settings["no_short_rows"]:
        for variant in variants:
            for kernel in BASIC_KERNELS:
                if kernel in kernels:
                    for vlen in vlens:
                        add("shortrows", kernel, variant, vlen)
    return cases


def validate_guest_result(payload, case, repetitions, warmups):
    """Reject execution of the wrong variant even when its checksum happens to match."""
    expected = {key: case[key] for key in ("kernel", "n", "stages", "row_length",
                                          "sew", "lmul", "tail_policy")}
    expected.update(repetitions=repetitions, warmups=warmups, vlenb=case["vlen"] // 8)
    if not isinstance(payload, dict) or any(
            payload.get(key) != value or type(payload.get(key)) is not type(value)
            for key, value in expected.items()):
        raise RuntimeError(f"Guest input echo mismatch: {case['id']}")
    if payload.get("verified") is not True:
        raise RuntimeError(f"Guest verification did not pass: {case['id']}")
    if type(payload.get("total_ns")) is not int or payload["total_ns"] <= 0 or not isinstance(payload.get("checksum"), str):
        raise RuntimeError(f"Invalid guest timing/checksum: {case['id']}")
