> ### ⚡ [Try the Live App → darkangel7077.github.io/stormsim](https://darkangel7077.github.io/stormsim/)
> Runs entirely in your browser - nothing to install. A **simulated planning & training
> tool**: the town, storm and damage are synthetic, and the field math is for training
> and reference only.

[![CI](https://github.com/DarkAngel7077/stormsim/actions/workflows/ci.yml/badge.svg)](https://github.com/DarkAngel7077/stormsim/actions/workflows/ci.yml)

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

Since v0.2 it also ships **`stormsim fieldcalc`**, a small calculator for
line-crew field math (sag and tension, voltage drop, fault current,
transformer sizing, sling tension, minimum approach distance) that shows the
formula with your numbers plugged in. See [fieldcalc](#fieldcalc-line-crew-field-math).

Since v0.3 there is also **`stormsim web`**, a simple browser page for people
who would rather not use a terminal: pick a storm, set the crews, click one
button, and read the answer in plain English. See [The web page](#the-web-page-stormsim-web).

> **All grid and storm data is SYNTHETIC / SIMULATED.** No real utility
> network, outage record or storm is used. Results show how dispatch
> strategies compare *inside this model*; they are not a claim about how
> accurately StormSim reproduces any real utility's restoration.

> **Disclaimer.** StormSim is a simplified planning and learning model. The
> grids and storms are synthetic, and the durations, damage rates and travel
> speeds are illustrative values, not utility standards. It does not model
> switching, safety procedures or real-world crew rules, and it must not be
> used to make operational or safety decisions. See [Limitations](#limitations).
> `fieldcalc` is educational only and must never replace stamped engineering
> calculations, utility standards or the current OSHA/NESC tables in the field.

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

Requires Python 3.10+ and git. No runtime dependencies beyond the standard
library, so setup takes well under two minutes (a fresh clone, venv, install
and first `compare` took about 7 seconds on a typical Linux box).

```bash
git clone https://github.com/DarkAngel7077/stormsim
cd stormsim
python -m venv .venv
source .venv/bin/activate             # Windows: .venv\Scripts\activate
pip install -e .

stormsim compare --seeds 1-5          # every strategy, 5 synthetic storms, averaged
stormsim run                          # one storm, weighted strategy
stormsim strategies                   # list strategies
stormsim fieldcalc list               # field-math calculators (educational)
stormsim web                          # simple browser page at http://127.0.0.1:8789
```

`stormsim web` needs no extra installs: it uses only Python's built-in web
server and works fully offline. Everything it shows is simulated or for
training only.

To run the tests, install the pinned dev dependencies:

```bash
pip install -r requirements-dev.txt   # pytest==9.2.0, same pin as the [dev] extra
python -m pytest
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

All output below is real, produced by the commands shown (StormSim 0.3.0), on
synthetic grids and simulated storms.

### Head-to-head comparison

`stormsim compare --seeds 1-5 --storm wind --severity severe`
(also saved in [docs/sample-benchmark.txt](docs/sample-benchmark.txt)):

```text
StormSim 0.3.0  |  compare  |  severe wind storm  |  seeds 1-5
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
StormSim 0.3.0  |  compare  |  severe wind storm  |  seeds 1-5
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
StormSim 0.3.0  |  strategy: weighted  |  seed 2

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

## fieldcalc: line-crew field math

> **SAFETY NOTICE.** `stormsim fieldcalc` is an **educational / reference
> tool only**. Its results are textbook approximations. They must **not**
> replace stamped engineering calculations, your utility's construction and
> work-practice standards, manufacturer ratings, or the current OSHA
> (29 CFR 1910.269, 1926 Subpart V) and NESC tables in the field. Never use it
> for live-line, clearance, rigging or protection decisions. The same notice
> is printed at the top of every text output and included under
> `"disclaimer"` in every `--json` output.

| Command | Calculates | Formula |
|---|---|---|
| `sag` | level-span sag from tension (`--tension`) or tension from sag (`--sag`); ft, lb, lb/ft | D = wS²/(8H), L = S + 8D²/(3S) |
| `voltage-drop` | single- or three-phase drop (`--phases 1\|3`), R and X in ohm/1000 ft | VD = k·I·(R cos θ + X sin θ)·L/1000, k = 2 or √3 |
| `fault-current` | bolted fault current at a transformer secondary (infinite-bus upper bound) | I_sc = I_FL / (Z%/100) |
| `transformer` | required kVA, next standard size, full-load amps | kVA = kW·DF/pf·(1 + growth) |
| `sling` | sling leg tension and load vs WLL; rejects < 30°, warns < 45° | T = (W/n)/sin θ |
| `mad` | minimum approach distance, educational snapshot of OSHA 1910.269 Table R-6 (= 1926.960 Table V-5), 0.05-72.5 kV | table lookup |

Every result carries the formula with your numbers substituted, a reference,
the inputs, secondary values and warnings, and every subcommand takes
`--json`. Invalid input exits with status 2 and a one-line message. The
Python API is the same: `from stormsim.fieldcalc import sag_from_tension`.
Design rules are in [DESIGN.md](DESIGN.md#7-fieldcalc-line-crew-field-math).

The output below is real, captured from StormSim 0.3.0.

`stormsim fieldcalc sag --span 300 --weight 0.5 --tension 1000`:

```text
!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!
! SAFETY NOTICE: stormsim.fieldcalc is an EDUCATIONAL / REFERENCE tool only.   !
! Its results are textbook approximations. They must NOT replace stamped       !
! engineering calculations, your utility's construction and work-practice      !
! standards, manufacturer ratings, or the current OSHA (29 CFR 1910.269, 1926  !
! Subpart V) and NESC tables in the field. Never use it to make live-line,     !
! clearance, rigging or protection decisions. A qualified person must verify   !
! every number against the governing documents.                                !
!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!

Mid-span sag (parabolic)
========================
Result: 5.625 ft

Formula:
  D = w*S^2/(8*H) = 0.5*300^2/(8*1000) = 5.625 ft
  L = S + 8*D^2/(3*S) = 300 + 8*5.625^2/(3*300) = 300.281 ft

Inputs:
  span_ft           300
  weight_lb_per_ft  0.5
  tension_lb        1000

Also:
  sag_ft                 5.625
  horizontal_tension_lb  1000
  conductor_length_ft    300.281
  slack_ft               0.2812
  sag_to_span_ratio      0.01875
  support_tension_lb     1002.81

Reference: Parabolic approximation of the catenary for a level span: D =
           wS^2/(8H), L = S + 8D^2/(3S), T_support ~ H + wD. See e.g.
           Southwire Overhead Conductor Manual (sag-tension chapter) or any
           transmission/distribution line design text. Level span, single
           loading condition; not a substitute for manufacturer sag-tension
           charts.
```

`stormsim fieldcalc sling --load 4000 --angle 45 --wll 2500`:

```text
!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!
! SAFETY NOTICE: stormsim.fieldcalc is an EDUCATIONAL / REFERENCE tool only.   !
! Its results are textbook approximations. They must NOT replace stamped       !
! engineering calculations, your utility's construction and work-practice      !
! standards, manufacturer ratings, or the current OSHA (29 CFR 1910.269, 1926  !
! Subpart V) and NESC tables in the field. Never use it to make live-line,     !
! clearance, rigging or protection decisions. A qualified person must verify   !
! every number against the governing documents.                                !
!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!

Sling leg tension
=================
Result: 2828.4 lb

Formula:
  angle factor = 1/sin(theta) = 1/sin(45 deg) = 1/0.7071 = 1.4142
  T_leg = (W/n)/sin(theta) = (4000/2)*1.4142 = 2828.4 lb
  load factor = T_leg/WLL = 2828.4/2500 = 1.1314

Inputs:
  load_lb    4000
  angle_deg  45
  legs       2
  wll_lb     2500

Also:
  angle_factor                 1.4142
  load_per_leg_vertical_lb     2000
  horizontal_force_per_leg_lb  2000
  wll_lb                       2500
  load_factor                  1.1314
  percent_of_wll               113.14
  within_rated_capacity        False

Warnings:
  ! OVER CAPACITY: each leg sees 113% of its rated working load limit. Do not
    make this lift as rigged.

Reference: Sling angle (load angle) factor 1/sin(theta), theta measured from
           horizontal; tension per leg = (W/n)/sin(theta) (statics of a
           symmetric bridle; see any rigging handbook or ASME B30.9, Slings).
           OSHA 29 CFR 1910.184 and 1926.251 require slings to be used within
           their marked rated capacity for the hitch and angle. Equal load
           sharing assumed; always use the rated capacity on the sling tag for
           the actual hitch and angle.
```

`stormsim fieldcalc voltage-drop --phases 1 --current 100 --length 250 --r 0.2 --x 0.05 --pf 0.8 --voltage 240 --json`:

```json
{
  "disclaimer": "SAFETY NOTICE: stormsim.fieldcalc is an EDUCATIONAL / REFERENCE tool only. Its results are textbook approximations. They must NOT replace stamped engineering calculations, your utility's construction and work-practice standards, manufacturer ratings, or the current OSHA (29 CFR 1910.269, 1926 Subpart V) and NESC tables in the field. Never use it to make live-line, clearance, rigging or protection decisions. A qualified person must verify every number against the governing documents.",
  "version": "0.3.0",
  "result": {
    "name": "Voltage drop (single-phase)",
    "value": 9.5,
    "units": "V",
    "formula": "VD = 2*I*(R*cos(theta) + X*sin(theta))*L/1000\n   = 2*100*(0.2*0.8 + 0.05*0.6)*250/1000 = 9.5 V\n%VD = VD/V*100 = 9.5/240*100 = 3.958 %",
    "reference": "Effective-impedance voltage-drop approximation, VD = k*I*(R cos(theta) + X sin(theta))*L/1000 with R, X in ohm/1000 ft and k = 2 (single-phase) or sqrt(3) (three-phase); see NFPA 70 (NEC) Chapter 9 Table 9 notes. 3% / 5% guidance: informational notes under NEC 210.19 and 215.2 (numbering varies by edition; recommendations, not requirements). Check the NEC edition and utility standards that apply to you.",
    "inputs": {
      "current_a": 100.0,
      "length_ft": 250.0,
      "r_ohm_per_kft": 0.2,
      "x_ohm_per_kft": 0.05,
      "power_factor": 0.8,
      "nominal_v": 240.0,
      "phases": 1
    },
    "extra": {
      "percent_drop": 3.958,
      "voltage_at_load_v": 230.5,
      "effective_z_ohm_per_kft": 0.19,
      "within_3_percent": false,
      "within_5_percent": true
    },
    "warnings": [
      "Voltage drop is 3.96%, above the 3% guidance for a single branch circuit or feeder in the NEC informational notes."
    ]
  }
}
```

`stormsim fieldcalc mad --kv 12.47` (educational only, never for field use):

```text
!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!
! SAFETY NOTICE: stormsim.fieldcalc is an EDUCATIONAL / REFERENCE tool only.   !
! Its results are textbook approximations. They must NOT replace stamped       !
! engineering calculations, your utility's construction and work-practice      !
! standards, manufacturer ratings, or the current OSHA (29 CFR 1910.269, 1926  !
! Subpart V) and NESC tables in the field. Never use it to make live-line,     !
! clearance, rigging or protection decisions. A qualified person must verify   !
! every number against the governing documents.                                !
!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!

Minimum approach distance (EDUCATIONAL SNAPSHOT)
================================================
Result: 2.24 ft qualified phase-to-phase; 10 ft unqualified

Formula:
  table lookup (not a formula): 12.47 kV phase-to-phase -> tier '5.1 to 15.0 kV'
  qualified, phase-to-phase exposure: 2.24 ft (0.68 m)
  qualified, phase-to-ground exposure: 2.14 ft (0.65 m)
  unqualified persons: 12.47/sqrt(3) = 7.2 kV to ground <= 50 kV -> 10 ft

Inputs:
  voltage_kv  12.47

Also:
  tier                          5.1 to 15.0 kV
  qualified_phase_to_phase_ft   2.24
  qualified_phase_to_phase_m    0.68
  qualified_phase_to_ground_ft  2.14
  qualified_phase_to_ground_m   0.65
  qualified_rule                minimum approach distance
  unqualified_ft                10
  voltage_to_ground_kv          7.2
  snapshot                      values checked against the eCFR text of 29 CFR 1910.269 and 1926.960 as of 2026-12-01

Warnings:
  ! NEVER USE THIS FOR LIVE FIELD DECISIONS. Educational snapshot only -
    verify against the current OSHA 1910.269 / 1926 Subpart V tables, NESC
    Rule 431 and your utility's work rules before any work near energized
    parts.
  ! Table R-6 footnotes: distances apply only at elevations of 900 m (3,000
    ft) or less (above that, multiply by the Table R-5 altitude correction
    factor); for single-phase systems in the two lowest tiers (up to 0.750
    kV), use voltage-to-ground.

Reference: 29 CFR 1910.269(l)(3) and Table R-6, 'Alternative Minimum Approach
           Distances for Voltages of 72.5 kV and Less' (permitted by footnote
           1 to Table R-3; identical to 29 CFR 1926.960 Table V-5), nominal
           phase-to-phase voltage, elevation <= 900 m (3,000 ft); values
           checked against the eCFR text of 29 CFR 1910.269 and 1926.960 as of
           2026-12-01. Unqualified-person distance: 29 CFR 1910.333(c)(3)(i)
           (10 ft for <= 50 kV to ground). EDUCATIONAL SNAPSHOT - verify
           against the current OSHA/NESC tables and your utility's standards;
           regulations may have been amended since this snapshot.
```

Invalid input, `stormsim fieldcalc sling --load 1000 --angle 25`:

```text
stormsim fieldcalc: error: sling angle 25 degrees is below the 30-degree minimum from horizontal; re-rig with longer slings or a spreader bar
exit status: 2
```

## The web page (`stormsim web`)

```bash
stormsim web                    # opens http://127.0.0.1:8789 in your browser
stormsim web --port 8800        # use a different port
stormsim web --no-browser       # don't open a browser (e.g. over SSH)
stormsim web --host 0.0.0.0     # let other computers on your network open it
```

It prints `StormSim is running at http://127.0.0.1:8789 - press Ctrl+C to
stop`. Press Ctrl+C in that window to stop it. If the port is busy it says so
and suggests another one. A browser only opens automatically when there is
a screen to open it on, so it is safe to run over SSH or on a headless box.

The page is made for people who don't want a terminal or a busy dashboard,
and it is styled like a utility storm room rather than an office app: a
full-width header photo of a line crew setting a pole, safety-yellow and
black hazard stripes, steel-gray panels, heavy uppercase labels, chunky
truck-tablet buttons (48 px and up) and large, high-contrast text that is
easy to read on a phone in a truck or on a desk monitor.

* **Storm Dispatch Board** (opens first): three one-click storms (Light Wind
  Callout, Major Windstorm, Heavy Ice Storm), Service Area Size, and big
  - / + buttons for Line Crews, Tree Crews and Troublemen / Assessors. A
  Major Windstorm comparison runs as soon as the page opens. Results name
  the **Best Overall for Customers**, **Fastest for Critical Sites**
  (hospitals, water plants, shelters) and **Fastest Total Cleanup** plans in
  plain English, then show a bar chart of average customer wait and a table
  of all five crew plans in hours and days, with a short note under every
  column heading.
* **Field Math & Safety**: a hazard-amber "For training and reference only -
  never use for live field decisions" banner, then big buttons for Wire Sag,
  Voltage Drop, Fault Current, Transformer Size, Sling & Rigging Load and
  Safe Approach Distance, filled in with example values so "Calculate" works
  straight away. Each answer appears in a dark "Answer Readout" panel with
  large amber digits, followed by the formula with the numbers used, any
  warnings and the source.

The three background photos are public-domain FEMA pictures of real
restoration crews (credits in
[`src/stormsim/static/ATTRIBUTION.md`](src/stormsim/static/ATTRIBUTION.md),
also served at `/static/ATTRIBUTION.md`). They ship inside the package and
are served by StormSim itself from a fixed list of file names, so the page
still loads nothing from the internet. Text always sits on a solid panel or
a dark overlay, never straight on a photo; if an image fails to load the
page falls back to plain steel gray.

The page talks to a small JSON API (the same engine and calculators as the
CLI) that you can also call directly:

```bash
curl http://127.0.0.1:8789/api/health
curl "http://127.0.0.1:8789/api/compare?preset=heavy-ice&size=small&line_crews=6"
curl -X POST -H 'Content-Type: application/json' \
     -d '{"span": 300, "weight": 0.5, "tension": 1000}' http://127.0.0.1:8789/api/fieldcalc/sag
```

The town and storms are simulated and the calculators are educational, the
same as everywhere else in StormSim.

### Live app (GitHub Pages) and the in-browser engine

The same page is published as a static site at
**<https://darkangel7077.github.io/stormsim/>** (GitHub Pages, built from the
`docs/` folder on `main`). It uses only relative URLs (`./static/...`,
`api/...`), so one `index.html` works both at `/` under `stormsim web` and at
`/stormsim/` on Pages. On load it makes one quick request to `api/health`:

* if a StormSim server answers `{"status": "ok"}`, the page uses the Python
  API exactly as above, and a small badge says **Connected to local StormSim
  server**;
* otherwise (GitHub Pages has no API) it quietly switches to
  [`static/engine.js`](src/stormsim/static/engine.js), a zero-dependency
  JavaScript port of the same engine, strategies, metrics and calculators,
  and the badge says **Running in your browser (simulated)**.

`engine.js` re-implements Python's seeded random number generator, so it
builds the same synthetic towns and storms as Python for the same seed; the
tests check its answers against the Python API (allowing for last-bit
floating-point differences between browsers and CPython). It is still the
same simulated model - not a claim about any real utility system.

`docs/` holds byte-identical copies of the page files. After changing
anything in `src/stormsim/static/`, refresh and check them with:

```bash
python scripts/sync_docs.py          # copy src/stormsim/static/* into docs/
python scripts/sync_docs.py --check  # exit 1 if docs/ is missing or out of date
```

## How it works

A fuller plain-English design write-up is in [DESIGN.md](DESIGN.md).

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
| small | 1 | 2 | 14-60 | 91-423 |
| medium | 2 | 6 | 175-287 | 1,219-1,845 |
| large | 4 | 16 | 721-870 | 4,509-5,724 |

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
  web.py        `stormsim web`: stdlib HTTP server + JSON API for the page
  static/       index.html, the self-contained browser page (no CDN), and
                engine.js, its in-browser engine for the static site
docs/           GitHub Pages copy of static/ (scripts/sync_docs.py) + docs
  fieldcalc/    educational field math: sag, voltage drop, fault current,
                transformer sizing, sling tension, MAD lookup (+ its CLI)
```

Data flows one way: `GridConfig + seed -> Grid`, `Grid + StormConfig + seed ->
StormDamage`, `Grid + faults + Strategy + crews -> SimulationResult ->
ReliabilityMetrics`. Details, including how to add a strategy, are in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md); the model itself is explained
in [DESIGN.md](DESIGN.md).

## Testing

```bash
pip install -r requirements-dev.txt
python -m pytest
```

530 deterministic tests. 114 cover the simulator: grid topology and
upstream/downstream dependency, seeded reproducibility, the storm model,
every dispatch strategy (including hand-worked cases where strategies must
disagree), SAIDI/SAIFI/CAIDI checked against hand calculations (including a partial
outage worked through the engine), edge cases (no damage, one fault,
missing crew types, no crews, NaN/infinite inputs) and the CLI, including a
check that the sample benchmark above still matches live output. 273 cover
`fieldcalc`: every formula against hand-worked numbers (the arithmetic is in
the test comments), the MAD table pinned row by row to the official OSHA
Table R-6 values, every limit at its boundary, invalid input (zero,
negative, NaN, infinity, wrong types) and each CLI subcommand in text and
`--json` form. 112 cover `stormsim web`: a real server on a spare port
checks the page, every API endpoint, the three photos and their attribution
(and that any other `/static/` path, including `../` and encoded tricks,
gets a 404), that comparison results match the engine exactly, and that bad input (NaN, infinity, negative, too large,
not a number, broken JSON, oversized requests, unknown paths) gets a
plain-English error instead of a crash. 31 cover the static site: `docs/`
matches `src/stormsim/static/` byte for byte, the page uses relative paths
only, and - when `node` or `gjs` is installed (skipped otherwise, e.g. on CI)
- `engine.js` gives the same field-math answers, error messages and crew-plan
comparisons as the Python API. CI runs the suite on Python 3.10-3.13 with the pinned
`requirements-dev.txt`, then smoke-tests both CLIs.

## Limitations

StormSim v0.3 is deliberately simple. Known gaps, roughly in order of how much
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

Done:

* ~~Line-crew field math toolkit (`stormsim fieldcalc`): sag/tension, voltage
  drop, fault current, transformer sizing, sling tension, educational MAD
  lookup~~ (v0.2.0)
* ~~Simple browser interface for non-technical users (`stormsim web`)~~ (v0.3.0)

Next:

* Switching orders and feeder ties (isolate and back-feed before repairs)
* Damage discovery over time (patrol before dispatch) and uncertain repair estimates
* Crew shifts and rest rules, mutual-aid crews arriving mid-storm
* Look-ahead and optimisation-based dispatch to compare against the greedy strategies
* Load grid layouts and storm tracks from files (including public data such as NOAA storm tracks)
* Restoration curve charts and a map view of the grid and damage
* Single-service (drop) damage and customer-level outages

## How I used AI

I'm Jaydn Anderson, a graduate of the Northwest Lineman College lineworker
program (2022) with a Class A CDL. I design StormSim's domain requirements
myself: what the grid looks like, how outages propagate, which fault types
and crew steps exist, which restoration strategies are worth comparing, and
which field formulas belong in `fieldcalc` and how they must behave (show the
work, cite a source, refuse unsafe inputs, carry the safety notice).

Most of the code, tests and documentation were drafted by AI coding
assistants (mainly T3 Code with Claude) from those requirements. I review
every module before it goes in, check the field math against the formulas
from my training and reference material, and run and read the tests myself.
AI-drafted code is reviewed, not blindly trusted: anything that doesn't match
what I know from the field or the reference material gets changed or cut.

Review catches things a first draft misses. One example: an independent,
AI-assisted audit found that two phase-to-phase values in the `mad` table
(the 36.1-46.0 kV and 46.1-72.5 kV tiers) did not match OSHA Table R-6, and
that two citations pointed at the wrong tables. They were corrected against
the official eCFR text, and a test now pins every row of the table to the
published values. Mistakes that remain are mine, which is one more reason the
disclaimers above matter.

## License

MIT. Copyright (c) 2026 Jaydn Anderson. See [LICENSE](LICENSE).
