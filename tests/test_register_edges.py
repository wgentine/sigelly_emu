# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2026 W. Gentine
"""Alfen register edges that change which phase Sigenstor is billed for."""

from __future__ import annotations

import struct
import unittest

from app.alfen.registers import REGISTER_COUNT, REGISTER_START, parse_registers


def _f32_regs(value: float) -> list[int]:
    hi, lo = struct.unpack(">HH", struct.pack(">f", value))
    return [hi, lo]


def _put(regs: list[int], addr: int, value: float) -> None:
    offset = addr - REGISTER_START
    regs[offset : offset + 2] = _f32_regs(value)


class RegisterEdgeTests(unittest.TestCase):
    def test_mixed_sign_current_splits_by_magnitude(self) -> None:
        regs = [0xFFFF] * REGISTER_COUNT
        _put(regs, 320, 3.0)
        _put(regs, 322, -1.0)
        _put(regs, 324, 0.0)
        _put(regs, 344, 400.0)

        parsed = parse_registers(regs)
        self.assertAlmostEqual(parsed.a_act_power, 300.0, places=2)
        self.assertAlmostEqual(parsed.b_act_power, 100.0, places=2)
        self.assertAlmostEqual(parsed.c_act_power, 0.0, places=2)
        self.assertAlmostEqual(parsed.frequency, 50.0, places=2)

    def test_explicit_zero_frequency_is_kept(self) -> None:
        regs = [0xFFFF] * REGISTER_COUNT
        _put(regs, 336, 0.0)
        parsed = parse_registers(regs)
        self.assertEqual(parsed.frequency, 0.0)

    def test_one_apparent_phase_does_not_invent_the_others(self) -> None:
        regs = [0xFFFF] * REGISTER_COUNT
        _put(regs, 306, 230.0)
        _put(regs, 308, 230.0)
        _put(regs, 310, 230.0)
        _put(regs, 320, 2.0)
        _put(regs, 322, 2.0)
        _put(regs, 324, 2.0)
        _put(regs, 346, 100.0)
        _put(regs, 352, 500.0)

        parsed = parse_registers(regs)
        self.assertAlmostEqual(parsed.a_aprt_power, 100.0, places=2)
        self.assertAlmostEqual(parsed.b_aprt_power, 0.0, places=2)
        self.assertAlmostEqual(parsed.c_aprt_power, 0.0, places=2)
        self.assertAlmostEqual(parsed.total_aprt_power, 500.0, places=2)

    def test_published_phase_power_is_not_replaced_by_a_split(self) -> None:
        """A published L1 watt must survive even when a current split would rewrite it.

        Alfen often leaves L2/L3 power as 0xFFFF. If any phase power is present,
        the parser must keep those published watts. Splitting the total by equal
        currents would turn 50 W on L1 into 100 W on every phase.
        """
        regs = [0xFFFF] * REGISTER_COUNT
        _put(regs, 320, 1.0)
        _put(regs, 322, 1.0)
        _put(regs, 324, 1.0)
        _put(regs, 338, 50.0)
        _put(regs, 344, 300.0)

        parsed = parse_registers(regs)
        self.assertTrue(parsed.raw_ok)
        self.assertAlmostEqual(parsed.a_act_power, 50.0, places=2)
        self.assertAlmostEqual(parsed.b_act_power, 0.0, places=2)
        self.assertAlmostEqual(parsed.c_act_power, 0.0, places=2)
        self.assertAlmostEqual(parsed.total_act_power, 300.0, places=2)

    def test_export_total_splits_across_phases_with_sign_kept(self) -> None:
        """Missing phase watts on export must stay negative after the current split.

        Single-phase export often publishes only the sum register. Dropping the
        sign would make Sigenstor treat solar or V2G export as import.
        """
        regs = [0xFFFF] * REGISTER_COUNT
        _put(regs, 320, 2.0)
        _put(regs, 322, 1.0)
        _put(regs, 324, 1.0)
        _put(regs, 344, -400.0)

        parsed = parse_registers(regs)
        self.assertTrue(parsed.raw_ok)
        self.assertAlmostEqual(parsed.total_act_power, -400.0, places=2)
        self.assertAlmostEqual(parsed.a_act_power, -200.0, places=2)
        self.assertAlmostEqual(parsed.b_act_power, -100.0, places=2)
        self.assertAlmostEqual(parsed.c_act_power, -100.0, places=2)


if __name__ == "__main__":
    unittest.main()
