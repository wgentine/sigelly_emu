# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2026 W. Gentine
"""Unit tests for Alfen register decoding (no live hardware required)."""

from __future__ import annotations

import math
import struct
import unittest

from app.alfen.registers import (
    REGISTER_COUNT,
    REGISTER_START,
    decode_float32,
    decode_float64,
    parse_registers,
)


def _f32_regs(value: float) -> list[int]:
    raw = struct.pack(">f", value)
    hi, lo = struct.unpack(">HH", raw)
    return [hi, lo]


def _f64_regs(value: float) -> list[int]:
    raw = struct.pack(">d", value)
    return list(struct.unpack(">HHHH", raw))


class RegisterDecodeTests(unittest.TestCase):
    def test_float32_roundtrip(self) -> None:
        regs = _f32_regs(230.5)
        self.assertAlmostEqual(decode_float32(regs, 0) or 0.0, 230.5, places=2)

    def test_float64_roundtrip(self) -> None:
        regs = _f64_regs(12345.67)
        self.assertAlmostEqual(decode_float64(regs, 0) or 0.0, 12345.67, places=2)

    def test_nan_regs(self) -> None:
        self.assertIsNone(decode_float32([0xFFFF, 0xFFFF], 0))

    def test_parse_powers(self) -> None:
        regs = [0] * REGISTER_COUNT

        def put_f32(addr: int, value: float) -> None:
            off = addr - REGISTER_START
            regs[off : off + 2] = _f32_regs(value)

        def put_f64(addr: int, value: float) -> None:
            off = addr - REGISTER_START
            regs[off : off + 4] = _f64_regs(value)

        put_f32(306, 230.0)
        put_f32(308, 231.0)
        put_f32(310, 229.0)
        put_f32(320, 10.0)
        put_f32(322, 0.0)
        put_f32(324, 0.0)
        put_f32(338, 2300.0)
        put_f32(340, 0.0)
        put_f32(342, 0.0)
        put_f32(344, 2300.0)
        put_f64(362, 100.5)
        put_f64(374, 100.5)

        m = parse_registers(regs)
        self.assertTrue(m.raw_ok)
        self.assertAlmostEqual(m.a_voltage, 230.0, places=1)
        self.assertAlmostEqual(m.a_act_power, 2300.0, places=1)
        self.assertAlmostEqual(m.total_act_power, 2300.0, places=1)
        self.assertAlmostEqual(m.a_total_act_energy or 0.0, 100.5, places=1)

    def test_synthesize_phase_power_from_total_and_current(self) -> None:
        """Alfen often publishes sum power + L1 current with phase power = 0xFFFF."""
        regs = [0xFFFF] * REGISTER_COUNT

        def put_f32(addr: int, value: float) -> None:
            off = addr - REGISTER_START
            regs[off : off + 2] = _f32_regs(value)

        put_f32(306, 229.0)
        put_f32(308, 229.0)
        put_f32(310, 232.0)
        put_f32(320, 6.0)
        put_f32(322, 0.0)
        put_f32(324, 0.0)
        put_f32(336, 50.1)
        put_f32(344, 1380.0)

        m = parse_registers(regs)
        self.assertTrue(m.raw_ok)
        self.assertAlmostEqual(m.total_act_power, 1380.0, places=1)
        self.assertAlmostEqual(m.a_act_power, 1380.0, places=1)
        self.assertAlmostEqual(m.b_act_power, 0.0, places=1)
        self.assertAlmostEqual(m.c_act_power, 0.0, places=1)
        self.assertGreater(m.a_aprt_power, 0.0)
        self.assertGreater(m.a_pf, 0.5)

    def test_short_read_and_nan_payloads(self) -> None:
        short = parse_registers([0] * 10)
        self.assertFalse(short.raw_ok)
        self.assertIn("short_read", short.errors[0])
        self.assertIsNone(decode_float32([1], 0))
        self.assertIsNone(decode_float64([0xFFFF, 0xFFFF, 0xFFFF, 0xFFFF], 0))
        nan_regs = list(struct.unpack(">HH", struct.pack(">f", float("nan"))))
        self.assertIsNone(decode_float32(nan_regs, 0))

        full = [0] * REGISTER_COUNT
        off = 344 - REGISTER_START
        full[off : off + 2] = nan_regs
        invalid = parse_registers(full)
        self.assertFalse(invalid.raw_ok)
        self.assertIn("invalid_float32:344", invalid.errors[0])

    def test_sum_power_when_total_register_missing(self) -> None:
        regs = [0xFFFF] * REGISTER_COUNT

        def put_f32(addr: int, value: float) -> None:
            off = addr - REGISTER_START
            regs[off : off + 2] = _f32_regs(value)

        put_f32(338, 100.0)
        put_f32(340, 200.0)
        put_f32(342, 50.0)
        parsed = parse_registers(regs)
        self.assertTrue(parsed.raw_ok)
        self.assertAlmostEqual(parsed.total_act_power, 350.0, places=2)

    def test_published_totals_stay_when_they_disagree_with_the_phases(self) -> None:
        """A non-zero sum register is kept even when it is not a+b+c.

        The zero-total path synthesizes a sum from the phases. A charger that
        publishes both must not have that sum rewritten, or EM status and the
        Wh counters bill a different total than the socket register.
        """
        regs = [0] * REGISTER_COUNT

        def put_f32(addr: int, value: float) -> None:
            off = addr - REGISTER_START
            regs[off : off + 2] = _f32_regs(value)

        put_f32(338, 1000.0)
        put_f32(340, 1000.0)
        put_f32(344, -500.0)
        put_f32(346, 400.0)
        put_f32(348, 100.0)
        put_f32(352, 50.0)

        parsed = parse_registers(regs)
        self.assertTrue(parsed.raw_ok)
        self.assertAlmostEqual(parsed.a_act_power, 1000.0, places=2)
        self.assertAlmostEqual(parsed.b_act_power, 1000.0, places=2)
        self.assertAlmostEqual(parsed.c_act_power, 0.0, places=2)
        self.assertAlmostEqual(parsed.total_act_power, -500.0, places=2)
        self.assertAlmostEqual(parsed.a_aprt_power, 400.0, places=2)
        self.assertAlmostEqual(parsed.b_aprt_power, 100.0, places=2)
        self.assertAlmostEqual(parsed.c_aprt_power, 0.0, places=2)
        self.assertAlmostEqual(parsed.total_aprt_power, 50.0, places=2)

    def test_split_power_across_phases_by_current(self) -> None:
        regs = [0xFFFF] * REGISTER_COUNT

        def put_f32(addr: int, value: float) -> None:
            off = addr - REGISTER_START
            regs[off : off + 2] = _f32_regs(value)

        put_f32(306, 230.0)
        put_f32(308, 230.0)
        put_f32(310, 230.0)
        put_f32(320, 2.0)
        put_f32(322, 1.0)
        put_f32(324, 1.0)
        put_f32(344, 400.0)

        parsed = parse_registers(regs)
        self.assertAlmostEqual(parsed.a_act_power, 200.0, places=2)
        self.assertAlmostEqual(parsed.b_act_power, 100.0, places=2)
        self.assertAlmostEqual(parsed.c_act_power, 100.0, places=2)

    def test_power_factor_clamped_and_apparent_from_voltage_current(self) -> None:
        regs = [0xFFFF] * REGISTER_COUNT

        def put_f32(addr: int, value: float) -> None:
            off = addr - REGISTER_START
            regs[off : off + 2] = _f32_regs(value)

        put_f32(306, 100.0)
        put_f32(308, 100.0)
        put_f32(320, 1.0)
        put_f32(322, 1.0)
        put_f32(338, 250.0)
        put_f32(340, -250.0)

        parsed = parse_registers(regs)
        self.assertAlmostEqual(parsed.a_pf, 1.0, places=3)
        self.assertAlmostEqual(parsed.b_pf, -1.0, places=3)
        self.assertAlmostEqual(parsed.c_pf, 0.0, places=3)
        self.assertAlmostEqual(parsed.a_aprt_power, 100.0, places=2)
        self.assertAlmostEqual(parsed.b_aprt_power, 100.0, places=2)
        self.assertAlmostEqual(parsed.total_aprt_power, 200.0, places=2)
        self.assertAlmostEqual(parsed.total_act_power, 0.0, places=2)

    def test_published_power_factor_is_kept(self) -> None:
        regs = [0xFFFF] * REGISTER_COUNT

        def put_f32(addr: int, value: float) -> None:
            off = addr - REGISTER_START
            regs[off : off + 2] = _f32_regs(value)

        put_f32(306, 230.0)
        put_f32(320, 10.0)
        put_f32(328, 0.5)
        put_f32(338, 2300.0)
        parsed = parse_registers(regs)
        self.assertAlmostEqual(parsed.a_pf, 0.5, places=3)
        self.assertAlmostEqual(parsed.a_act_power, 2300.0, places=2)

    def test_missing_apparent_power_splits_by_current(self) -> None:
        regs = [0xFFFF] * REGISTER_COUNT

        def put_f32(addr: int, value: float) -> None:
            off = addr - REGISTER_START
            regs[off : off + 2] = _f32_regs(value)

        put_f32(320, 1.0)
        put_f32(322, 1.0)
        put_f32(324, 2.0)
        put_f32(352, 800.0)
        parsed = parse_registers(regs)
        self.assertAlmostEqual(parsed.a_aprt_power, 200.0, places=2)
        self.assertAlmostEqual(parsed.b_aprt_power, 200.0, places=2)
        self.assertAlmostEqual(parsed.c_aprt_power, 400.0, places=2)
        self.assertAlmostEqual(parsed.total_aprt_power, 800.0, places=2)

    def test_zero_current_puts_sum_power_on_phase_a(self) -> None:
        regs = [0xFFFF] * REGISTER_COUNT
        off = 344 - REGISTER_START
        regs[off : off + 2] = _f32_regs(500.0)
        parsed = parse_registers(regs)
        self.assertAlmostEqual(parsed.a_act_power, 500.0, places=2)
        self.assertAlmostEqual(parsed.b_act_power, 0.0, places=2)
        self.assertAlmostEqual(parsed.c_act_power, 0.0, places=2)

    def test_one_ffff_word_is_still_a_float(self) -> None:
        value = decode_float32([0x3F80, 0xFFFF], 0)
        self.assertIsNotNone(value)
        self.assertGreater(value or 0.0, 1.0)
        self.assertIsNone(decode_float64([1, 2, 3], 0))

    def test_float64_valid_despite_interior_float32_nonfinite(self) -> None:
        """FLOAT64 energy must not be validated as overlapping FLOAT32 slots."""
        energy_wh = 9961213.80278883
        regs = [0] * REGISTER_COUNT

        def put_f32(addr: int, value: float) -> None:
            off = addr - REGISTER_START
            regs[off : off + 2] = _f32_regs(value)

        def put_f64(addr: int, value: float) -> None:
            off = addr - REGISTER_START
            regs[off : off + 4] = _f64_regs(value)

        put_f32(306, 230.0)
        put_f32(344, 1500.0)
        put_f64(374, energy_wh)

        words = regs[374 - REGISTER_START : 374 - REGISTER_START + 4]
        interior = struct.unpack(">f", struct.pack(">HH", words[1], words[2]))[0]
        self.assertFalse(math.isfinite(interior))

        parsed = parse_registers(regs)
        self.assertTrue(parsed.raw_ok)
        self.assertAlmostEqual(parsed.total_act or 0.0, energy_wh, places=2)

    def test_nonfinite_float64_rejects_the_whole_block(self) -> None:
        regs = [0] * REGISTER_COUNT
        regs[344 - REGISTER_START : 344 - REGISTER_START + 2] = _f32_regs(1500.0)
        regs[374 - REGISTER_START : 374 - REGISTER_START + 4] = _f64_regs(float("nan"))

        parsed = parse_registers(regs)
        self.assertFalse(parsed.raw_ok)
        self.assertEqual(parsed.errors, ["invalid_float64:374"])
        self.assertEqual(parsed.total_act_power, 0.0)
        self.assertIsNone(parsed.total_act)
        self.assertIsNone(decode_float64(_f64_regs(float("inf")), 0))

    def test_earliest_invalid_register_is_the_reported_error(self) -> None:
        regs = [0] * REGISTER_COUNT
        regs[306 - REGISTER_START : 306 - REGISTER_START + 2] = _f32_regs(float("inf"))
        regs[374 - REGISTER_START : 374 - REGISTER_START + 4] = _f64_regs(float("nan"))

        parsed = parse_registers(regs)
        self.assertFalse(parsed.raw_ok)
        self.assertEqual(parsed.errors, ["invalid_float32:306"])

    def test_published_apparent_power_survives_a_missing_total(self) -> None:
        regs = [0xFFFF] * REGISTER_COUNT

        def put_f32(addr: int, value: float) -> None:
            off = addr - REGISTER_START
            regs[off : off + 2] = _f32_regs(value)

        put_f32(306, 230.0)
        put_f32(320, 1.0)
        put_f32(346, 500.0)

        parsed = parse_registers(regs)
        self.assertTrue(parsed.raw_ok)
        self.assertAlmostEqual(parsed.a_aprt_power, 500.0, places=2)
        self.assertAlmostEqual(parsed.total_aprt_power, 500.0, places=2)
        self.assertAlmostEqual(parsed.b_aprt_power, 0.0, places=2)

    def test_neutral_current_and_published_phase_power_factors(self) -> None:
        """Neutral is optional; a corrupt neutral must not publish the other phases."""
        regs = [0xFFFF] * REGISTER_COUNT

        def put_f32(addr: int, value: float) -> None:
            off = addr - REGISTER_START
            regs[off : off + 2] = _f32_regs(value)

        # P/(V*I) would be 0.25, ~0.238, and ~0.227. Published PF must win.
        put_f32(306, 200.0)
        put_f32(308, 210.0)
        put_f32(310, 220.0)
        put_f32(318, 1.25)
        put_f32(320, 2.0)
        put_f32(322, 2.0)
        put_f32(324, 2.0)
        put_f32(328, 0.8)
        put_f32(330, -0.6)
        put_f32(332, 0.4)
        put_f32(338, 100.0)
        put_f32(340, 100.0)
        put_f32(342, 100.0)

        parsed = parse_registers(regs)
        self.assertTrue(parsed.raw_ok)
        self.assertAlmostEqual(parsed.n_current or -1.0, 1.25, places=3)
        self.assertAlmostEqual(parsed.b_voltage, 210.0, places=2)
        self.assertAlmostEqual(parsed.c_voltage, 220.0, places=2)
        self.assertAlmostEqual(parsed.a_pf, 0.8, places=3)
        self.assertAlmostEqual(parsed.b_pf, -0.6, places=3)
        self.assertAlmostEqual(parsed.c_pf, 0.4, places=3)

        put_f32(318, 0.0)
        zero = parse_registers(regs)
        self.assertTrue(zero.raw_ok)
        self.assertEqual(zero.n_current, 0.0)

        regs[318 - REGISTER_START : 318 - REGISTER_START + 2] = [0xFFFF, 0xFFFF]
        missing = parse_registers(regs)
        self.assertTrue(missing.raw_ok)
        self.assertIsNone(missing.n_current)
        self.assertAlmostEqual(missing.a_pf, 0.8, places=3)

        regs[318 - REGISTER_START : 318 - REGISTER_START + 2] = _f32_regs(float("nan"))
        rejected = parse_registers(regs)
        self.assertFalse(rejected.raw_ok)
        self.assertEqual(rejected.errors, ["invalid_float32:318"])
        self.assertEqual(rejected.a_voltage, 0.0)
        self.assertIsNone(rejected.n_current)

    def test_signed_phase_currents_are_kept(self) -> None:
        """Power splits use |I|, so a dropped current sign would still pass those cases.

        Sigenstor reads signed amps from EM status and Modbus. Export on L2 must
        stay negative after decode.
        """
        regs = [0xFFFF] * REGISTER_COUNT

        def put_f32(addr: int, value: float) -> None:
            off = addr - REGISTER_START
            regs[off : off + 2] = _f32_regs(value)

        put_f32(320, 1.5)
        put_f32(322, -0.25)
        put_f32(324, 0.5)

        parsed = parse_registers(regs)
        self.assertTrue(parsed.raw_ok)
        self.assertAlmostEqual(parsed.a_current, 1.5, places=3)
        self.assertAlmostEqual(parsed.b_current, -0.25, places=3)
        self.assertAlmostEqual(parsed.c_current, 0.5, places=3)

    def test_lifetime_energy_slots_keep_import_export_and_unavailable(self) -> None:
        """Each FLOAT64 energy slot must land on its own field.

        Existing cases only write L1 import and the import total. A swapped L2/L3
        or export address would still pass, and treating 0xFFFF as 0 Wh would
        make ALFEN_USE_ENERGY replace lifetime counters with zeros.
        """
        regs = [0xFFFF] * REGISTER_COUNT

        def put_f64(addr: int, value: float) -> None:
            off = addr - REGISTER_START
            regs[off : off + 4] = _f64_regs(value)

        put_f64(362, 11.5)
        put_f64(366, 22.5)
        put_f64(370, 33.5)
        put_f64(374, 67.5)
        put_f64(378, 1.25)
        put_f64(382, 2.5)
        put_f64(386, 3.75)
        put_f64(390, 7.5)

        parsed = parse_registers(regs)
        self.assertTrue(parsed.raw_ok)
        self.assertIsNotNone(parsed.a_total_act_energy)
        self.assertIsNotNone(parsed.b_total_act_energy)
        self.assertIsNotNone(parsed.c_total_act_energy)
        self.assertIsNotNone(parsed.total_act)
        self.assertIsNotNone(parsed.a_total_act_ret_energy)
        self.assertIsNotNone(parsed.b_total_act_ret_energy)
        self.assertIsNotNone(parsed.c_total_act_ret_energy)
        self.assertIsNotNone(parsed.total_act_ret)
        self.assertAlmostEqual(parsed.a_total_act_energy, 11.5, places=2)
        self.assertAlmostEqual(parsed.b_total_act_energy, 22.5, places=2)
        self.assertAlmostEqual(parsed.c_total_act_energy, 33.5, places=2)
        self.assertAlmostEqual(parsed.total_act, 67.5, places=2)
        self.assertAlmostEqual(parsed.a_total_act_ret_energy, 1.25, places=2)
        self.assertAlmostEqual(parsed.b_total_act_ret_energy, 2.5, places=2)
        self.assertAlmostEqual(parsed.c_total_act_ret_energy, 3.75, places=2)
        self.assertAlmostEqual(parsed.total_act_ret, 7.5, places=2)

        missing = [0xFFFF] * REGISTER_COUNT
        unavailable = parse_registers(missing)
        self.assertTrue(unavailable.raw_ok)
        self.assertIsNone(unavailable.a_total_act_energy)
        self.assertIsNone(unavailable.b_total_act_energy)
        self.assertIsNone(unavailable.c_total_act_energy)
        self.assertIsNone(unavailable.total_act)
        self.assertIsNone(unavailable.a_total_act_ret_energy)
        self.assertIsNone(unavailable.b_total_act_ret_energy)
        self.assertIsNone(unavailable.c_total_act_ret_energy)
        self.assertIsNone(unavailable.total_act_ret)

        zeroed = [0xFFFF] * REGISTER_COUNT
        zeroed[362 - REGISTER_START : 362 - REGISTER_START + 4] = _f64_regs(0.0)
        zeroed[390 - REGISTER_START : 390 - REGISTER_START + 4] = _f64_regs(0.0)
        explicit_zero = parse_registers(zeroed)
        self.assertTrue(explicit_zero.raw_ok)
        self.assertEqual(explicit_zero.a_total_act_energy, 0.0)
        self.assertEqual(explicit_zero.total_act_ret, 0.0)
        self.assertIsNone(explicit_zero.b_total_act_energy)

    def test_nonfinite_export_energy_rejects_the_whole_block(self) -> None:
        regs = [0] * REGISTER_COUNT
        regs[344 - REGISTER_START : 344 - REGISTER_START + 2] = _f32_regs(1500.0)
        regs[390 - REGISTER_START : 390 - REGISTER_START + 4] = _f64_regs(float("nan"))

        parsed = parse_registers(regs)
        self.assertFalse(parsed.raw_ok)
        self.assertEqual(parsed.errors, ["invalid_float64:390"])
        self.assertEqual(parsed.total_act_power, 0.0)
        self.assertIsNone(parsed.total_act_ret)


if __name__ == "__main__":
    unittest.main()
