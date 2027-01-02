"""Check the fail-closed evidence required by the standalone BSD observer."""
import unittest

from tools import probe_bsd_boot as boot

BASE = boot.mm.BASE + boot.mm.LOAD - boot.mm.PHYS
RAM = b"\x00" * 64 + boot.IMAGE4_MESSAGE


def symbols():
    return {name: BASE + 0x1000 + i * 0x100 for i, name in enumerate(sorted(boot.NEEDED))}


class Guest:
    def __init__(self):
        self.syms = symbols()
        self.stops = list(boot.EXPECTED)
        self.watched = set()
        self.pc = None
        self.provider = None
        self.task = 1234
        self.reason = BASE + 64
        self.lr = self.syms["_trust_cache_runtime_init"] + 32
        self.finished = False

    def start(self):
        self.pc = 0

    def packet(self, request):
        assert self.pc is not None and not self.finished
        if request.startswith("Z1,"):
            self.watched.add(int(request.split(",")[1], 16))
            return "OK"
        if request == "s":
            self.pc += 4
        else:
            assert request == "c"
            self.pc = self.syms[self.stops.pop(0)]
            assert self.pc in self.watched
            self.finished = self.pc == self.syms["_panic"]
        return "T05"

    def reg(self, index):
        if index == 32:
            return self.pc
        if self.pc == self.syms["_panic"]:
            return {0: self.reason, 30: self.lr}[index]
        assert self.pc == self.syms["_proc_ro_alloc"]
        return (0, 0, self.task, 23)[index]

    def read(self, address, size):
        assert size == 8
        if address == self.syms["_kernel_task"]:
            return (1234).to_bytes(8, "little")
        assert address in (self.syms["_img4if"], self.syms["_amfi"])
        return (address == self.syms.get(self.provider)).to_bytes(8, "little")

    def run(self, ram=RAM):
        return boot.observe(self, self.syms, self.syms["_trust_cache_runtime_init"] + 256, ram)


class BootTests(unittest.TestCase):
    def test_only_exact_path_and_no_execution_after_panic(self):
        guest = Guest()
        self.assertEqual(guest.run(), boot.EXPECTED)
        self.assertEqual(guest.watched, {guest.syms[n] for n in boot.POINTS})
        self.assertTrue(guest.finished)

    def test_trampoline_can_step_directly_to_next_entry(self):
        for target in ("_umi26_irq_selftest", "_panic"):
            guest = Guest()
            packet = guest.packet

            def with_branch(request):
                if request == "s" and guest.pc == guest.syms["_arm_init"]:
                    guest.stops.pop(0)
                    guest.pc = guest.syms[target]
                    return "T05"
                return packet(request)

            guest.packet = with_branch
            if target == "_panic":
                with self.assertRaisesRegex(ValueError, "unexpected startup stop"):
                    guest.run()
            else:
                self.assertEqual(guest.run(), boot.EXPECTED)

    def test_premature_repeated_and_other_stops(self):
        for name in (*boot.OTHER, "_panic", "_arm_init"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "unexpected startup"):
                guest = Guest()
                guest.stops.insert(2, name)
                guest.run()

    def test_task_registration_and_panic_must_match(self):
        for field, value in (("provider", "_img4if"), ("provider", "_amfi"), ("task", 999),
                             ("reason", BASE), ("lr", BASE), ("lr", BASE + 1)):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                guest = Guest()
                setattr(guest, field, value)
                guest.run()
        for ram in (b"", RAM + RAM):
            with self.assertRaisesRegex(ValueError, "unknown panic format"):
                Guest().run(ram)

    def test_unambiguous_virtual_symbols_required(self):
        syms = symbols()
        lines = [f"{addr:x} s {name}" for name, addr in syms.items()]
        self.assertEqual(boot.symbols_from(lines)[0], syms)
        for bad in (lines[:-1], lines + lines[:1], lines + ["0 s _umi26_volume_root_init"],
                    lines + ["0 s _umi26_m18_off"], ["0 s " + lines[0].split()[-1]] + lines[1:]):
            with self.assertRaises(ValueError):
                boot.symbols_from(bad)
