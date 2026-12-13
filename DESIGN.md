# StormSim design

This document explains, in plain English, how StormSim works and why it is
built the way it is. It describes the code as it is in v0.3.0. For usage see
the [README](README.md); for module layout and how to extend the code see
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

> **Everything StormSim simulates is synthetic.** The grids, storms, damage
> rates, repair durations and travel speeds are illustrative planning values
> chosen to have a realistic *shape*. They are not taken from any utility and
> the results are not predictions for any real system. `stormsim.fieldcalc`
> is a separate, educational calculator and is not a substitute for
> engineering, utility standards or OSHA/NESC tables (see
> [section 7](#7-fieldcalc-line-crew-field-math)).

Contents

1. [The synthetic distribution grid](#1-the-synthetic-distribution-grid)
2. [Outage propagation: upstream and downstream](#2-outage-propagation-upstream-and-downstream)
3. [Seeded storm damage (wind and ice)](#3-seeded-storm-damage-wind-and-ice)
4. [Crews, travel and repair timing](#4-crews-travel-and-repair-timing)
5. [Dispatch strategies and their trade-offs](#5-dispatch-strategies-and-their-trade-offs)
6. [Reliability metrics](#6-reliability-metrics)
7. [fieldcalc: line-crew field math](#7-fieldcalc-line-crew-field-math)
8. [Cross-cutting design rules](#8-cross-cutting-design-rules)
9. [The web page (`stormsim web`)](#9-the-web-page-stormsim-web)

---

## 1. The synthetic distribution grid

Code: `src/stormsim/grid.py`.

A real overhead distribution system is mostly **radial**: power flows from a
substation out along a feeder, and every customer has exactly one path back
to the source. StormSim models exactly that and nothing more: the grid is a
*forest* of trees, one tree per substation.

| Node kind | Represents | Customers |
|---|---|---|
| `substation` | the source (root of a tree); never damaged | 0 |
| `backbone` | one section of a feeder's three-phase main line (trunk) | 0 |
| `lateral` | a fused tap where a single-phase lateral leaves the trunk | 0 |
| `transformer` | a pole-mounted distribution transformer | 1-12 |

**Spans are identified by the node below them.** Every non-substation node
has exactly one parent, and the wire (plus the device protecting it) between
a node and its parent is identified by the node itself. "A fault at node X"
therefore means "the span or device feeding X is broken".

### How a grid is generated

`generate_grid(config, seed)` builds the network from a `GridConfig`:

1. **Substations** are placed on a ring of radius `area_km / 4` around the
   centre of the territory with a small random jitter (a single-substation
   grid puts it at the centre).
2. **Feeders** leave each substation at evenly spaced headings (with a random
   starting angle). Each feeder is a chain of backbone sections; the number
   of sections is drawn from `backbone_sections` (default 6-10), each about
   `section_length_km` (0.8 km x 0.8-1.2) long, wandering by up to
   +/-0.25 rad per section.
3. **Laterals**: after each backbone section, with probability
   `lateral_probability` (0.75), one or two (`max_laterals_per_section`)
   fused laterals tap off to alternating sides.
4. **Transformers** sit in a chain along each lateral (2-6 per lateral,
   about 0.15 km apart), each serving 1-12 customers.
5. **Critical facilities** (hospitals, water pumps, shelters) are attached
   to randomly sampled transformers. Their priority for critical-aware
   dispatch is hospital 3, water pump 2, shelter 1.

Ids are readable paths: `S1-F2-B3-L1-T4` is transformer 4 on lateral 1 off
backbone section 3 of feeder 2 at substation 1. Presets `small`, `medium`
(default) and `large` set the knobs; `--substations` and `--feeders`
override them.

### Why a tree, and how it is stored

`Grid` validates the structure when it is built (unique ids, known parents,
only substations may be parentless, no cycles) and stores a depth-first
preorder of the nodes. In preorder every subtree is one contiguous slice, so
"everything downstream of X" is a slice lookup and "is A downstream of B?" is
two integer comparisons. Node order is fixed at construction, so every
traversal, and therefore every result, is deterministic.

## 2. Outage propagation: upstream and downstream

Code: `Grid.energized_nodes`, `RestorationState` in `src/stormsim/engine.py`.

The rule is the one every lineworker learns: **a customer has power only if
every span between their transformer and the substation is intact.**

* **Downstream effect.** A fault at X de-energizes X and its whole subtree.
  `energized_nodes(faulted)` is a single walk from each substation that does
  not descend into faulted nodes; everything it does not reach is dark.
* **Upstream dependency.** Repairing a fault restores nobody while another
  fault *above* it is still open. Those customers come back at the moment the
  *last* fault on their path is repaired. `restorable_nodes(fault)` returns
  the nodes that would come back if this fault alone were fixed now, and is
  empty if any ancestor is still faulted.
* **Nested faults.** When a fault is repaired, only the part of its subtree
  that is not cut off by a further-downstream fault is re-energized.

Strategies see two numbers for each fault: `restorable_customers` (back on
if fixed now) and `blocked_customers` (everyone downstream, all of whom are
dark while it stays open). The difference between them is what makes
"fix the big lateral first" a trap when the backbone above it is also down.

Not modelled (see README *Limitations*): switching, sectionalizing and
back-feeding through feeder ties. Customers come back only through repairs.

## 3. Seeded storm damage (wind and ice)

Code: `src/stormsim/storm.py`.

A storm is a **straight track** across the territory. Its centre line passes
near the middle of the grid (offset by up to +/-25 % of the grid's extent)
at a random heading. For every non-substation node:

```
distance  = perpendicular distance from the node to the track (km)
intensity = 0.35 + 0.65 * exp(-(distance / track_width)^2)      track_width = 6 km
p(damage) = base_rate[kind] * exposure[storm, kind] * severity * intensity   (capped at 0.95)
```

| | backbone | lateral | transformer |
|---|---|---|---|
| base rate (severity 1, on the track) | 0.06 | 0.09 | 0.035 |
| exposure, wind | 1.0 | 1.0 | 1.0 |
| exposure, ice | 0.8 | 1.2 | 1.1 |

Severity is a multiplier: `light` 0.5, `moderate` 1.0, `severe` 2.0,
`extreme` 3.5, or any number >= 0. Even far from the track a node keeps 35 %
of the on-track intensity, so damage is concentrated but not confined to the
path.

Each damaged node gets **exactly one fault**, whose type is drawn from
weights that depend on the node kind and storm type. Ice shifts the mix
toward downed spans and trees; wind toward broken poles and backbone faults.
A blown fuse is located at the tap; every other fault is placed at the
midpoint of the span between the node and its parent (this is where crews
drive to).

| Fault type | Work steps, in order (hours, uniform range) |
|---|---|
| `backbone_fault` | assessment 0.5-1.5, then line 2-5 |
| `blown_fuse` | line 0.5-1.5 (patrol and re-fuse) |
| `downed_span` | line 2-4 |
| `broken_pole` | assessment 0.5-1, then line 4-8 |
| `tree_on_line` | tree 1-3, then line 1-3 |

Ice storms multiply line-crew step durations by 1.25 and truck speed by 0.7.
Every duration is rounded to the nearest 15 minutes (minimum 15 minutes).

**Reproducibility.** The grid and the storm use separate `random.Random`
streams seeded with strings (`"stormsim-grid:<seed>"`,
`"stormsim-storm:<seed>"`). String seeds are hashed by the standard library
independently of `PYTHONHASHSEED`, so the same seed gives the same grid,
damage and results on any machine, and changing storm settings never
changes the grid.

## 4. Crews, travel and repair timing

Code: `src/stormsim/engine.py`.

There are three crew types and each does only its own kind of work step:

| Crew | Does | Default count |
|---|---|---|
| assessment | damage assessment (backbone faults, broken poles) | 2 |
| tree | clearing trees before line work | 2 |
| line | all electrical repair, re-fusing and rebuilding | 4 |

A fault's steps must be done in order, so a tree-on-line fault needs a tree
crew before any line crew can take it. A crew works one step of one fault at
a time; once a crew is assigned, the fault is reserved so no other crew takes
it.

**Travel.** All crews start at a service centre at the centroid of the
substations and stay wherever their last job was.

```
travel hours = straight-line km * road_factor / (speed_kmh * storm_speed_factor)
             = km * 1.4 / (40 * 1.0)      wind, defaults
             = km * 1.4 / (40 * 0.7)      ice
```

**The event loop.** The storm hits at t = 0 and all faults exist from the
start. Events (a crew finishing a step) live in a binary heap keyed on
`(finish time, sequence number)`:

1. At t = 0 every idle crew is offered the open, unreserved faults whose
   next step matches its type; the strategy picks one. Finish time =
   now + travel + step duration.
2. Pop the earliest finish time and apply **all** events at that instant:
   free the crew, advance the fault to its next step and, if that was the
   last step, mark it repaired and re-energize whatever now has a clear path.
3. Re-dispatch every idle crew, then repeat until the heap is empty.

Faults still open at the end need a crew type that does not exist (for
example, trees down and zero tree crews). They are reported as
`unworkable_faults` and their customers count as out until the analysis
horizon.

## 5. Dispatch strategies and their trade-offs

Code: `src/stormsim/dispatch.py`. Every strategy answers one question,
repeatedly: *this crew is free; which of these faults should it go to?* All
built-in strategies rank candidates by a tuple and break any remaining tie on
fault id, so runs are deterministic. Dispatch is greedy: there is no
look-ahead or coordination between crews.

| Strategy | Picks the fault that... (rank, in order) | Strengths | Weaknesses |
|---|---|---|---|
| `weighted` (default) | maximises value / (travel h + remaining work h), see below | balances customers, critical loads, distance and job length; best average customer-hours in the README benchmarks | the weights (100 per critical-priority point, 0.25 for blocked customers) are judgement calls |
| `backbone-first` | is highest in the system (backbone, then lateral tap, then transformer span), then restores most customers now, then most downstream, then nearest | mirrors the classic "substation, main line, taps, services" rule; clears paths so later repairs restore people immediately | will drive across the territory for a small backbone job; ignores critical loads |
| `largest-outage` | restores the most customers now, then has most customers downstream, then nearest | puts big blocks of customers back quickly | ignores distance and job length; small but quick jobs wait |
| `critical-first` | restores the most critical-facility priority now, then has most priority downstream, then restores most customers, then nearest | hospitals, water and shelters back fastest | everyone else waits longer; a policy choice the simulator puts a number on |
| `nearest` | is closest to the crew | least windshield time; often the earliest finish of the last job | worst for customers: ignores how many people each job restores |

The weighted score, with `now` = restorable if fixed now and `later` =
everything downstream:

```
eff(now, later) = now + 0.25 * (later - now)
value = eff(customers_now, customers_later) + 100 * eff(critical_now, critical_later)
score = value / (travel_hours + remaining_work_hours)
```

Blocked customers still count at a quarter of their value, so a job that
clears the path to a large area is not ignored even though it restores
nobody by itself. Putting travel in the denominator means a far-away job must
restore proportionally more to win.

The same grid, damage and crews are used for every strategy in a `compare`,
so differences come from dispatch decisions alone. New strategies plug in
through a small registry (see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)).

## 6. Reliability metrics

Code: `src/stormsim/metrics.py`. The indices follow the customer-based
definitions in IEEE Std 1366, applied to **one storm** rather than a year of
history (utilities normally exclude Major Event Days from reported indices,
so these numbers describe the storm itself, not an annual score).

All outages start at t = 0. For each interruption of `c` customers restored
at time `t` hours (or never restored, counted to the horizon, default 336 h):

| Metric | Formula | Unit |
|---|---|---|
| CHI, customer-hours interrupted | sum of c x t | customer-hours |
| SAIDI | CHI x 60 / total customers served | minutes |
| SAIFI | customers interrupted / total customers served | interruptions per customer |
| CAIDI | CHI x 60 / customers interrupted (= SAIDI / SAIFI) | minutes |
| ETR | time the last customer is restored; n/a if any never are | hours |
| Restored within 24 h | customers back by t = 24 / customers interrupted | % |
| Critical facility time | restoration time of each facility that lost power; mean and max | hours |
| Crew utilization | sum of crew travel + work hours / (crews x time last work finished) | % |

Because all damage happens at t = 0, SAIFI is the same for every strategy on
a given storm: dispatch order changes how long customers are out, not
whether they lose power. `metrics.py` knows nothing about grids or crews; it
turns `Interruption(customers, start, end)` records into indices, which keeps
the formulas easy to test by hand.

## 7. fieldcalc: line-crew field math

Code: `src/stormsim/fieldcalc/`. CLI: `stormsim fieldcalc ...`.

`fieldcalc` is a small, standard-library calculator for the textbook formulas
a line crew or apprentice works with. It is independent of the simulator.

> **Safety notice (the `DISCLAIMER` constant).** fieldcalc is an
> educational/reference tool only. It must not replace stamped engineering
> calculations, utility standards, manufacturer ratings or the current
> OSHA/NESC tables in the field, and it must never be used for live-line,
> clearance, rigging or protection decisions.

| Module | Calculation | Formula |
|---|---|---|
| `sag.py` | level-span sag / tension (ft, lb, lb/ft) | D = wS²/(8H), H = wS²/(8D), L = S + 8D²/(3S) |
| `voltage_drop.py` | 1- and 3-phase voltage drop (R, X in ohm/1000 ft) | VD = k·I·(R cos θ + X sin θ)·L/1000, k = 2 or √3 |
| `fault.py` | bolted secondary fault current | I_FL = kVA·1000/(√3·V) or kVA·1000/V; I_sc = I_FL/(Z%/100) |
| `transformer.py` | kVA sizing and full-load amps | kVA = kW·DF/pf·(1 + growth), next standard size |
| `rigging.py` | sling leg tension | T = (W/n)/sin θ, θ from horizontal; load factor = T/WLL |
| `mad.py` | minimum approach distance | lookup in an educational snapshot of OSHA 1910.269 Table R-6 (= 1926.960 Table V-5), 0.05-72.5 kV |

### Design rules

1. **Structured results, never bare numbers.** Every calculation returns a
   frozen `CalcResult` with `name`, `value`, `units`, `formula`,
   `reference`, `inputs`, `extra` and `warnings`, plus `to_dict()` (JSON)
   and `to_text()`. A result can be read, logged or diffed without guessing
   what a number means.
2. **Show the work.** `formula` contains the formula *with the actual
   numbers substituted*, e.g. `D = w*S^2/(8*H) = 0.5*300^2/(8*1000) = 5.625 ft`,
   so anyone can check the arithmetic against their own training material.
3. **Cite the source and state the assumptions.** `reference` names where
   the formula or table comes from and its limits. Assumptions that change
   the meaning of the answer are repeated as warnings (for example, the
   fault-current result is an upper bound because it assumes an infinite
   source).
4. **Fail loudly on bad input.** Zero or negative values where they make no
   sense, NaN, infinity, booleans and non-numeric types raise
   `FieldCalcError` (a `ValueError`) with a message that names the
   parameter. The CLI turns that into exit code 2 and a one-line message on
   stderr, never a traceback.
5. **Hard limits are errors; soft limits are warnings.** Sling angles below
   30 degrees from horizontal or above 90 are rejected; below 45 degrees
   gets a warning. Sag/span above 5 % warns that the parabola is drifting
   from the catenary (and reports the exact catenary sag). Voltage drop
   above 3 % / 5 % warns with the NEC informational-note context.
   Voltages outside the MAD table raise instead of guessing.
6. **Honest about uncertainty.** The MAD table is Table R-6, "Alternative
   Minimum Approach Distances for Voltages of 72.5 kV and Less", which
   footnote 1 to Table R-3 allows in place of the R-3 equations. The tiers
   above 72.5 kV (Table R-7) depend on a transient overvoltage analysis and
   are deliberately left out. The table is labelled an educational snapshot
   with the date it was checked against the eCFR, a test pins every row to
   the published values, and every MAD result carries a "never use for live
   field decisions" warning plus Table R-6's two footnotes (elevation
   <= 900 m / 3,000 ft, and voltage-to-ground for single-phase systems in
   the lowest tiers).
7. **The disclaimer travels with the output.** It is in the package
   docstring, at the top of every `stormsim fieldcalc` text output, and under
   a `"disclaimer"` key in every `--json` output.
8. **Hand-checked tests.** Every formula is tested against numbers worked
   by hand (the arithmetic is written in the test comments), plus boundary
   cases for every limit.

## 8. Cross-cutting design rules

* **Standard library only at runtime.** A heap, a seeded RNG, a tree and
  some arithmetic are enough. No dependencies makes StormSim easy to install
  and audit.
* **Deterministic by construction.** Seeded string RNG streams, fixed
  iteration order and id tie-breaks mean the same inputs always produce the
  same output, which is what makes strategy comparisons fair and tests exact.
* **One-way data flow.** `GridConfig + seed -> Grid`, `Grid + StormConfig +
  seed -> StormDamage`, `Grid + faults + Strategy + crews -> SimulationResult
  -> ReliabilityMetrics`. Each stage can be tested on its own.
* **Simple, explicit model over hidden realism.** Every simplification
  (no switching, perfect information, greedy dispatch, straight-line travel,
  one fault per span) is listed in the README *Limitations* so results are
  read as comparisons *inside the model*, not forecasts.

## 9. The web page (`stormsim web`)

`stormsim web` serves one page and a small JSON API from
`src/stormsim/web.py`, for people who are not comfortable with a terminal.

**Server.** `http.server.ThreadingHTTPServer` from the standard library, so
there is nothing extra to install. It listens on `127.0.0.1:8789` by default
(this computer only). The page is `src/stormsim/static/index.html`, shipped
as package data; its CSS and JavaScript are inline and it loads nothing
from the internet, so it works offline. At start-up the calculator
definitions, presets and limits are injected into the page as JSON, so the
form fields and the server's validation come from one table (`TOOLS`).

**Endpoints.**

| Endpoint | Does |
|---|---|
| `GET /` | the page |
| `GET /static/<name>` | only `hero-linecrew.jpg`, `bg-powerlines.jpg`, `calc-lineman.jpg` (`image/jpeg`, cached for a day) and `ATTRIBUTION.md` (`text/plain`); anything else is a 404 |
| `GET /api/health` | `{"status": "ok", "version": ...}` |
| `GET` or `POST /api/compare` | `preset`, `size`, `line_crews`, `tree_crews`, `assessment_crews`, `seeds` -> the five plans plus best overall (lowest SAIDI), fastest for critical sites, fastest total cleanup |
| `GET` or `POST /api/fieldcalc/<tool>` | `sag`, `voltage-drop`, `fault-current`, `transformer`, `sling`, `mad` -> answer, units, formula with numbers, warnings, reference, disclaimer |

**No new math.** `/api/compare` calls `scenario.compare` and
`/api/fieldcalc/*` calls the `stormsim.fieldcalc` functions; the web layer
only checks input, picks the three highlights and turns hours into words.
"Fastest for Critical Sites" (hospitals, water plants, shelters) ranks plans by the time until every
critical site that lost power is back (`critical_max_hours`), which is the
number shown in the table.

**Keeping requests quick and safe.** Crews are capped (line 1-20, tree
0-15, assessors 0-10) and so are practice storms (1-5, at most 3 for a
large town). At most two comparisons run at once, and repeated identical
requests are cached. Request bodies over 16 KB are refused. Bad input
(missing, not a number, NaN, infinity, negative, out of range, unknown
calculator, broken JSON) gets HTTP 400 with `{"error": "<plain English>"}`;
anything unexpected gets a generic 500 message, never a traceback. Nothing
is served from disk by path: `/static/` looks the raw name up in a fixed
four-entry whitelist and reads it with `importlib.resources` (so it works
from an installed wheel), so `../`, `%2e%2e`, backslashes and absolute
paths can't reach anything else, responses carry `nosniff`, a strict
Content-Security-Policy (the inline script is allowed by its hash) and
`frame-ancestors 'none'`, and the page writes all data with `textContent`,
never as HTML.

**Designed for non-technical users.**

* One plain sentence at the top, two big tabs, and the most likely action
  (a Major Windstorm comparison) runs on page load, so there is an answer
  before anyone has to make a choice.
* Everyday words instead of jargon: plan names like "Main Lines First
  (Backbone)", column headings like "Average Wait per Customer (SAIDI)" with
  a short note under each heading (visible on phones, not hover-only), and
  times in hours or days.
* A rugged utility storm-room look instead of a clinical one: steel and
  charcoal (#1A2129, #2A343E), hard-hat amber (#D97706, #F59E0B), safety
  orange (#C2410C) for the main action buttons, light work cards with thick
  amber left bars, CSS hazard stripes, heavy uppercase labels from system
  fonts (no web fonts) and three public-domain FEMA line-crew photos. The
  page backdrop photo is a fixed, darkened pseudo-element layer (not
  `background-attachment: fixed`, which iOS ignores), and every piece of
  text sits on a solid card or a dark scrim, never directly on a photo.
* High-contrast colors (WCAG AA or better), 18-19 px text, buttons at least 48 px tall,
  visible focus outlines, real labels, ARIA roles for tabs and radio groups,
  keyboard arrow-key support, and a layout that works on a phone.
* Calculators come filled in with realistic examples, units sit next to
  every box, and errors appear in plain words next to the box, not as pop-ups.
* If the server can't be reached the page says so and offers a "Try again"
  button.
* Every result is labelled simulated or for training only, matching the
  rest of StormSim.
