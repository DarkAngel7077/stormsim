# StormSim

**A storm restoration simulator and crew-dispatch planner for power distribution grids.**

StormSim builds a made-up but realistically shaped distribution system
(substations, feeder backbones, fused laterals, transformers and the customers
behind them, plus hospitals, water pumps and shelters), runs a seeded storm
through it, and then sends crews out to fix the damage under different
dispatch strategies. It reports the reliability indices utilities use
(SAIDI, SAIFI, CAIDI), customer-hours interrupted, when the last customer got
power back, how long critical facilities waited, and how busy the crews were.

The question it answers: **given this damage and these crews, which
restoration order gets the most people back on the fastest?**

> **Disclaimer.** StormSim is a simplified planning and learning model. The
> grids and storms are synthetic, and the durations, damage rates and travel
> speeds are illustrative values, not utility standards. It does not model
> switching, safety procedures or real-world crew rules, and it must not be
> used to make operational or safety decisions. See [Limitations](#limitations).

## Why

On a storm, the order work gets done matters as much as how fast it gets
done. Line crews learn the rule of thumb early: substation first, then the
main line, then the taps, then single services, while keeping hospitals and
water plants near the top of the list. But rules of thumb conflict. Do you
send the closest crew to the small job down the road, or drive across the
territory to the fuse that's holding 300 customers out? Is a broken pole on
the backbone worth more than three trees on laterals?

StormSim makes those trade-offs measurable. Every strategy runs on exactly the
same grid, damage and crews, so differences in the results come from the
dispatch decisions alone.

## Quick start

Requires Python 3.10+. No runtime dependencies beyond the standard library.

```bash
git clone <this repo> stormsim && cd stormsim
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

stormsim run                          # one storm, weighted strategy
stormsim compare --seeds 1-5          # every strategy, 5 storms, averaged
stormsim strategies                   # list strategies
python -m pytest                      # run the test suite
```

Useful options (all subcommands that simulate take them):

| Option | Default | Meaning |
|---|---|---|
| `--size small\|medium\|large` | `medium` | grid size preset |
| `--substations N`, `--feeders N` | preset | override substations / feeders per substation |
| `--storm wind\|ice` | `wind` | storm type |
| `--severity LEVEL` | `severe` | `light`, `moderate`, `severe`, `extreme`, or a number (`1.0` = moderate) |
| `--line-crews`, `--tree-crews`, `--assessment-crews` | 4, 2, 2 | crews available |
| `--speed-kmh` | 40 | truck speed in fair weather (ice storms cut it to 70%) |
| `--horizon` | 336 | hours an unrestored customer counts as out (14 days) |
| `--json` | off | machine-readable output |
| `run --strategy NAME --seed N` | `weighted`, 1 | strategy and seed for a single run |
| `compare --seeds SPEC --strategies a,b` | `1-5`, all | seeds (`1-5`, `3,7,11`) and an optional subset |

The same seed always produces the same grid, the same storm and the same
results, on any machine.

## Example output

All output below is real, produced by the commands shown (StormSim 0.1.0).

### Head-to-head comparison

`stormsim compare --seeds 1-5 --storm wind --severity severe`
(also saved in [docs/sample-benchmark.txt](docs/sample-benchmark.txt)):

```text
StormSim 0.1.0  |  compare  |  severe wind storm  |  seeds 1-5
Crews: 4 line, 2 tree, 2 assessment  |  grid: 2 substations x 3 feeders

Faults per seed: 39, 31, 22, 12, 28  |  customers out: 4,624 of 8,100 across all seeds (57.1%)

Means over 5 seeds, best customer-hours first:
Strategy        Wins  SAIDI min  CAIDI min  Cust-hrs  ETR h  24h %  Crit avg h  Crit max h  Util %
--------------  ----  ---------  ---------  --------  -----  -----  ----------  ----------  ------
weighted         2/5      297.4      497.6     8,241   23.7   97.5         6.6         8.7    59.0
backbone-first   2/5      302.0      504.8     8,359   23.8   97.7         9.9        17.0    60.6
largest-outage   1/5      314.8      523.3     8,704   24.0   95.4         9.4        15.2    59.9
critical-first   0/5      329.7      547.2     9,140   24.4   95.3         5.9         7.9    58.8
nearest          0/5      485.0      804.2    13,395   22.8   87.2        15.1        21.9    59.3

Mean SAIFI is 0.565 for every strategy: dispatch order changes how long customers are out,
not whether they lose power. Wins = seeds where the strategy had the fewest customer-hours.
```

What this shows, in plain language:

* **Nearest-first is the worst for customers.** It finishes the last job
  slightly sooner (lowest ETR) because it drives the least, but customers wait
  much longer on average: over 60% more customer-hours than the best
  strategy. Minimising windshield time is not the same as restoring people.
* **Weighted priority** (customers and critical loads restored per hour of
  travel plus work) has the lowest average customer-hours here, with
  backbone-first close behind. On individual storms they trade wins.
* **Critical-first** gets hospitals, pumps and shelters on fastest (lowest
  critical-facility times) but costs everyone else some outage time. That is a
  policy choice, and StormSim puts a number on it.
* **ETR barely moves between strategies.** The total amount of work is the
  same; order mostly changes *who* waits, not how long the whole job takes.

On a larger system the gaps widen
(`stormsim compare --size large --seeds 1-5 --severity severe`):

```text
StormSim 0.1.0  |  compare  |  severe wind storm  |  seeds 1-5
Crews: 4 line, 2 tree, 2 assessment  |  grid: 4 substations x 4 feeders

Faults per seed: 74, 81, 63, 55, 63  |  customers out: 11,804 of 27,570 across all seeds (42.8%)

Means over 5 seeds, best customer-hours first:
Strategy        Wins  SAIDI min  CAIDI min  Cust-hrs  ETR h  24h %  Crit avg h  Crit max h  Util %
--------------  ----  ---------  ---------  --------  -----  -----  ----------  ----------  ------
weighted         5/5      380.8      866.7    34,911   57.0   79.9         6.0        11.1    60.9
largest-outage   0/5      411.2      934.9    37,683   56.9   77.3        19.0        36.6    62.3
critical-first   0/5      424.1      960.3    38,888   56.6   76.3         4.5         6.8    62.4
backbone-first   0/5      424.7      968.1    38,952   58.3   75.6        19.6        39.2    61.4
nearest          0/5      709.6    1,596.5    65,071   52.7   44.8        27.5        40.6    61.4

Mean SAIFI is 0.429 for every strategy: dispatch order changes how long customers are out,
not whether they lose power. Wins = seeds where the strategy had the fewest customer-hours.
```

### A single run

`stormsim run --seed 2`:

```text
StormSim 0.1.0  |  strategy: weighted  |  seed 2

Grid    2 substations, 6 feeders, 63 laterals, 253 transformers, 1,695 customers, 5 critical facilities
Storm   severe wind storm: 31 faults (1 backbone, 4 blown fuse, 15 downed span, 3 broken pole, 8 tree on line)
Crews   4 line, 2 tree, 2 assessment
Outage  763 of 1,695 customers lost power (45.0%)

Reliability
Metric                            Value
----------------------------  ---------
SAIDI                         199.0 min
SAIFI                             0.450
CAIDI                         442.1 min
Customer-hours interrupted      5,621.5
ETR (last customer restored)    24.74 h
Restored within 24 h             99.7 %
Crew utilization                 58.2 %
Faults repaired                 31 / 31

Critical facilities
Facility      Type                Restored
------------  ----------  ----------------
Hospital 1    hospital              5.55 h
Water Pump 1  water pump            2.73 h
Water Pump 2  water pump            1.51 h
Shelter 1     shelter     never lost power
Shelter 2     shelter     never lost power

Restoration curve (customers still out)
     0.0 h  ##############################  763 out
     2.0 h  ###########################     690 out
     4.0 h  ###################             471 out
     8.0 h  ############                    314 out
    12.0 h  #####                           129 out
    16.0 h  ###                             65 out
    24.0 h                                  2 out
    24.7 h                                  0 out
```

## How it works

### The grid

Each substation feeds several feeders. A feeder backbone is a chain of
sections heading away from the substation; fused laterals tap off the
backbone, and transformers sit in a chain along each lateral, each serving
1 to 12 customers. Critical facilities are attached to randomly chosen
transformers. The result is a radial network: a tree rooted at each
substation.

A fault at node *X* means the span or device feeding *X* is broken, so *X* and
everything downstream of *X* is dark. A customer has power only when every
span between their transformer and the substation is intact. Fixing a lateral
while the backbone above it is still down restores nobody; those customers
come back the moment the last fault on their path is repaired.

| Preset | Substations | Feeders | Transformers (seeds 1-20) | Customers (seeds 1-20) |
|---|---|---|---|---|
| small | 1 | 2 | 14-60 | 90-420 |
| medium | 2 | 6 | 175-290 | 1,200-1,850 |
| large | 4 | 16 | 720-870 | 4,500-5,700 |

### The storm

A storm is a straight track across the territory. Each backbone section,
lateral tap and transformer span has a chance of damage that depends on its
kind, the storm's severity and type, and how far it is from the track. Each
damaged location gets one fault:

| Fault | Where | Work steps (in order) | Hours (wind) |
|---|---|---|---|
| Backbone feeder fault | backbone | damage assessment, then line crew | 0.5-1.5, then 2-5 |
| Blown lateral fuse | lateral tap | line crew (patrol + refuse) | 0.5-1.5 |
| Downed span | any span | line crew | 2-4 |
| Broken pole | any span | damage assessment, then line crew | 0.5-1, then 4-8 |
| Tree on line | any span | tree crew, then line crew | 1-3, then 1-3 |

Ice storms bring more downed spans and trees, make line work 25% slower and
cut travel speed to 70%. Wind storms bring more broken poles and backbone
faults. Durations are rounded to 15 minutes.

### Crews and dispatch

Crews start at a service centre (the centroid of the substations). Each crew
type only does its own kind of step: a tree-on-line fault needs a tree crew
to clear it before a line crew can make repairs. Whenever a crew is free, the
active strategy picks its next job from the faults whose next step matches
that crew. Travel time is straight-line distance x 1.4 (road winding) / speed.

| Strategy | Picks the fault that... |
|---|---|
| `nearest` | is closest to the crew |
| `largest-outage` | restores the most customers if fixed now (ties: most customers downstream, then nearest) |
| `critical-first` | restores the most critical-load priority now (hospital 3, water pump 2, shelter 1), then is on the path to the most, then restores most customers |
| `backbone-first` | is highest in the system (backbone, then lateral tap, then transformer span), then restores most customers |
| `weighted` | has the best score (below) |

The weighted score is "customer-equivalents restored per crew-hour":

```
eff(now, later) = now + 0.25 x (later - now)
value = eff(customers restorable now, customers downstream)
      + 100 x eff(critical priority restorable now, critical priority downstream)
score = value / (travel hours + remaining work hours)
```

Customers blocked by another upstream fault still count, at a quarter of
their value, so clearing the path to a large area is not ignored. All ties
break on fault id, so runs are deterministic. New strategies plug in through
a small registry (see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)).

## Metrics

All outages begin when the storm hits (t = 0). For each de-energized
transformer with *c* customers restored at time *t*:

| Metric | Formula | Unit |
|---|---|---|
| Customer-hours interrupted (CHI) | sum of *c* x *t* | customer-hours |
| SAIDI | CHI x 60 / total customers served | minutes |
| SAIFI | customers interrupted / total customers served | interruptions per customer |
| CAIDI | CHI x 60 / customers interrupted (= SAIDI / SAIFI) | minutes |
| ETR | time the last customer is restored (n/a if some never are) | hours |
| Restored within 24 h | customers restored by t = 24 / customers interrupted | % |
| Critical facility time | restoration time of each facility that lost power; avg and max | hours |
| Crew utilization | sum of crew travel + work hours / (number of crews x time of last completed work) | % |

Customers never restored (for example, when there are no tree crews but trees
are down) count as out until the horizon (default 336 h), and ETR is reported
as `n/a`. The indices follow the customer-based definitions in IEEE Std 1366,
applied to a single storm. Real utilities exclude Major Event Days from their
reported SAIDI/SAIFI, so these numbers describe the storm itself, not an
annual reliability score. In a compare, averages are means over seeds, and
"Wins" counts seeds where a strategy had the fewest customer-hours (ties all
count).

## Architecture

```
src/stormsim/
  grid.py       radial grid model, topology queries, seeded grid generator
  storm.py      storm types, severity, fault types, seeded damage model
  engine.py     event-driven simulation (heap), crews, travel, restoration state
  dispatch.py   Strategy interface, registry, built-in strategies
  metrics.py    SAIDI / SAIFI / CAIDI / CHI / ETR / utilization
  scenario.py   reproducible scenarios and multi-seed comparison
  report.py     plain-text tables
  cli.py        `stormsim` command
```

Data flows one way: `GridConfig + seed -> Grid`, `Grid + StormConfig + seed ->
StormDamage`, `Grid + faults + Strategy + crews -> SimulationResult ->
ReliabilityMetrics`. Details, including how to add a strategy, are in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Testing

```bash
python -m pytest
```

97 deterministic tests cover grid topology and upstream/downstream
dependency, seeded reproducibility, the storm model, every dispatch strategy
(including hand-worked cases where strategies must disagree), metric formulas
checked against hand calculations, edge cases (no damage, one fault, missing
crew types, no crews) and the CLI. CI runs the suite on Python 3.10-3.13.

## Limitations

StormSim v0.1 is deliberately simple. Known gaps, roughly in order of how much
they matter:

* **No switching or sectionalizing.** Real crews isolate damage and back-feed
  healthy sections through ties and switches long before repairs are done.
  Here, customers come back only when every fault on their path is repaired.
* **Perfect information.** Faults are known from t = 0 and strategies know the
  true repair durations. In reality damage is found by patrol and estimates
  are rough. The assessment step only partly stands in for this.
* **Greedy dispatch.** Each free crew picks its single best next job; there is
  no look-ahead, route planning or coordination between crews.
* **No crew rules.** No shift lengths, rest periods, safety holds, mutual-aid
  arrivals, material shortages or crew-size differences. Crews of a type are
  interchangeable and one crew works one fault step at a time.
* **Simple geography.** Straight-line distance times a road factor; no road
  network, closed roads or terrain.
* **Synthetic everything.** Grids, storms, damage rates and durations are
  illustrative. Substations are never damaged, and each span has at most one
  fault. Results show how strategies compare *inside the model*; they are not
  predictions for any real system.

## Roadmap

* Switching orders and feeder ties (isolate and back-feed before repairs)
* Damage discovery over time (patrol before dispatch) and uncertain repair estimates
* Crew shifts and rest rules, mutual-aid crews arriving mid-storm
* Look-ahead and optimisation-based dispatch to compare against the greedy strategies
* Load grid layouts and storm tracks from files (including public data such as NOAA storm tracks)
* Restoration curve charts and a map view of the grid and damage
* Single-service (drop) damage and customer-level outages

## License

MIT. Copyright (c) 2026 Jaydn Anderson. See [LICENSE](LICENSE).
