---
name: gem5-power
description: Use when estimating power, energy or temperature of a gem5 machine. Power models, DRAM energy, voltage and frequency changes (DVFS), McPAT.
---

# Power and heat

**gem5 has no built-in numbers for a CPU's power.** It calculates with a formula that you give it. Say where the numbers come from (a data sheet, a
measurement, McPAT), or say that they are made up. Results are for comparing designs, not for absolute watts.

| You want | Use |
|---|---|
| Power of a CPU or cache from a formula | `MathExprPowerModel`, below |
| Energy of the DRAM | Already in the statistics: patterns `dram.*totalEnergy` (picojoules) and `dram.*averagePower` (milliwatts) |
| Power and chip area from the structure of the CPU | McPAT, below |
| Temperature | A thermal model on top of the power model: `configs/example/arm/fs_power.py` and https://www.gem5.org/documentation/general_docs/thermal_model. Not tested |
| Voltage and frequency changes at run time | DVFS: `src/sim/DVFSHandler.py` in gem5's source. Not tested |

## A power model on a board

Add this to a board script with an `o3` CPU, after `board = ...`, and save it with `write_board`:

```python
from m5.objects import MathExprPowerModel, PowerModel

class On(MathExprPowerModel):
    dyn = "voltage * 2 * board.processor.cores.core.ipc"   # watts; example numbers, not a real CPU
    st = "0.1 * temp"

class Off(MathExprPowerModel):
    dyn = "0"
    st = "0"

cpu = board.get_processor().get_cores()[0].core
cpu.power_state.default_state = "ON"
cpu.power_model = PowerModel(pm=[On(), Off(), Off(), Off()])   # on, clock gated, SRAM retention, off
```

- A formula can use `voltage`, `temp` (degrees Celsius), `clock_period` and every statistic by its full name. Find names with `stats` and a pattern.
- **Set `default_state`.** Without it gem5 does not know that the part is on.
- Each part with its own power needs its own model: caches too. With several cores, give each core the names of its own statistics.
- The result: `stats([run_id], "power_model\.(dynamic|static)Power")`. In watts. Energy is power times `simSeconds`.

## McPAT

McPAT estimates power and area from a description of the chip and its activity, in an XML file.

- **The copy in gem5 v26 (`ext/mcpat`) is not ready to use.** It compiles, but it crashed on all 12 of its own example files here: it expects a
  `type` on each component, and those files do not have it.
- Use the original from https://github.com/hplabs/mcpat instead. Remove `-m32` from `mcpat.mk` and `cacti/cacti.mk`, and compile it with `make` in gem5's container.
  Its `ARM_A9_2GHz.xml` example worked here. `Xeon.xml` and `Niagara1.xml` had not ended after 75 seconds.
- gem5's statistics must be converted to McPAT's XML. There are converters, such as [Gem5ToMcPAT-Parser](https://github.com/Dhruv-Acharya/Gem5ToMcPAT-Parser) and
  [gem5McPATparse](https://github.com/UDC-GAC/gem5McPATparse), but they are for older gem5 versions and statistics have been renamed since. Compare every value in the
  XML with `stats` before you trust a result: a name that is not found often becomes 0.

## Check that it works

1. The power values are not zero, and they change when the activity changes: compare a busy program with an idle one.
2. Calculate one value by hand from the formula and `stats`.
3. Values are zero, or a formula names an unknown statistic: `gem5-debug`, with the `run_id`. Then come back here.

## Next

- `gem5-experiment` to compare energy and speed together.
- `gem5-cpu` or `gem5-memory` to change what costs most.
