"""Observe XNU startup through the first kmem request. Never read random buffers."""
SELFTESTS = ("_mc_digest_selftest", "_mc_aes_selftest", "_mc_chacha_selftest")
SYMBOLS = {
    *SELFTESTS, "_minicrypto_init", "_crypto_init", "_prng_ready", "_g_crypto_funcs",
    "_mc_funcs", "_register_crypto_functions", "_register_and_init_prng", "_mc_prng",
    "_prng_ctx", "_mc_prng_funcs", "_entropy_init", "_mc_prng_init_with_getentropy",
    "_mc_prng_initgen", "_mc_prng_reseed", "_vm_map_store_crypto_init", "_ks_rng_ctx",
    "_crypto_random_kmem_ctx_size", "_mc_random_kmem_ctx_size", "_mc_random_kmem_init",
    "_read_random", "_mc_prng_generate", "_start_pulse", "_pulse_call",
    "_thread_call_enter_delayed", "_trust_cache_runtime_init", "_img4if", "_amfi",
}


def registrations(cpu, symbols):
    """Snapshot both slots, retaining only presence bits."""
    return tuple(bool(int.from_bytes(cpu.read(symbols[name], 8), "little"))
                 for name in ("_img4if", "_amfi"))


def exercise_provider(cpu, symbols):
    def visit(name):
        cpu.run_to(symbols[name])

    def number(name, size=8):
        return int.from_bytes(cpu.read(symbols[name], size), "little")

    def check(ok, message):
        if not ok:
            raise ValueError(message)

    visit("_minicrypto_init")
    check(not number("_crypto_init", 1) and not number("_prng_ready", 4)
          and not number("_g_crypto_funcs"), "provider already present before startup")
    for name in SELFTESTS:
        visit(name)
        cpu.run_to(cpu.reg(30))
        check(cpu.reg(0) == 0, f"{name} did not succeed")

    visit("_register_crypto_functions")
    check(cpu.reg(0) == symbols["_mc_funcs"], "unexpected service table")
    cpu.run_to(cpu.reg(30))
    check(cpu.reg(0) == 0 and number("_crypto_init", 1) == 1
          and number("_g_crypto_funcs") == symbols["_mc_funcs"], "registration failed")
    visit("_register_and_init_prng")
    check(cpu.reg(0) == symbols["_mc_prng"] and cpu.reg(1) == symbols["_mc_prng_funcs"],
          "unexpected PRNG registration")
    for name in ("_entropy_init", "_mc_prng_init_with_getentropy", "_mc_prng_initgen",
                 "_mc_prng_reseed", "_vm_map_store_crypto_init"):
        visit(name)
    check(number("_prng_ready", 4) == 1 and number("_prng_ctx") == symbols["_mc_prng"],
          "PRNG not ready when virtual memory requested it")
    check(not number("_ks_rng_ctx"), "kmem already initialized")
    visit("_crypto_random_kmem_ctx_size")
    visit("_mc_random_kmem_ctx_size")
    cpu.run_to(cpu.reg(30))
    check(cpu.reg(0) > 0, "empty kmem context")
    visit("_mc_random_kmem_init")
    check(cpu.reg(0) != 0 and number("_ks_rng_ctx") != 0, "kmem allocation failed")
    return_pc = cpu.reg(30)
    visit("_read_random")
    requested = cpu.reg(1)
    check(requested > 0, "empty kmem request")
    visit("_mc_prng_generate")
    check(cpu.reg(0) == symbols["_mc_prng"] and cpu.reg(2) == requested,
          "kmem request did not reach the registered generator")
    cpu.run_to(return_pc)
    visit("_start_pulse")
    check(number("_pulse_call") == 0, "unexpected pre-existing heartbeat")
    visit("_thread_call_enter_delayed")
    check(cpu.reg(0) != 0 and cpu.reg(0) == number("_pulse_call"), "wrong timer handle")
    cpu.run_to(cpu.reg(30))
    if "_umi26_trust_sample" in symbols:
        visit("_umi26_trust_sample")
        check(cpu.reg(0) == symbols["_umi26_live"] + 233, "wrong trust log destination")
        early = registrations(cpu, symbols)
    # Stop at entry. No emulated registration, no continuing through an absent interface.
    visit("_trust_cache_runtime_init")
    current = registrations(cpu, symbols)
    if "_umi26_trust_sample" in symbols:
        check(early == current, "registration changed after EARLY_BOOT, review timeline")
    return current
