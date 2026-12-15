# pfsolve: GTOpen's postflop solver as a small JSON program (optional)

The EXPERT bot can solve the river live (`poker_engine/river_solver.py`; the treatment and its acceptance bars are
pre-registered in `docs/bots_expert/EXPECTED_RIVER.md`). It does that by talking to this program. **It is optional**:
without it (environment variable `POKER_PFSOLVE` unset, or not pointing at a file) EXPERT plays ADVANCED's river,
and nothing else in the app needs it. The river solve is also off by default (`POKER_EXPERT_RIVER=1`, or the bench
option `expert/river=1`, turns it on).

## Credit and licence
`pfsolve` links the `solver` crate of **GTOpen** (https://github.com/MatthewPDingle/GTOpen, Apache-2.0) and its
contributors; all solving is GTOpen's. This folder holds only a thin command-line wrapper around it,
also Apache-2.0. GTOpen is not vendored here: you check it out yourself. GTOpen had no NOTICE file at the commit
below.

## Build
Needs a Rust toolchain (built with Rust 1.100.1 stable) and a GTOpen checkout at commit
`3785ce5a18b1c297ad34aab61665f13f6755731b` (2026-12-12, release 1.42.0). `Cargo.toml` expects it at
`tools/pfsolve/gtopen/` (git-ignored); a checkout elsewhere can be linked there, or the `path` line edited.

```bash
cd tools/pfsolve
git clone https://github.com/MatthewPDingle/GTOpen gtopen
git -C gtopen config core.longpaths true          # Windows: the first checkout fails on long paths otherwise
git -C gtopen checkout 3785ce5a18b1c297ad34aab61665f13f6755731b
cp gtopen/Cargo.lock .                            # same dependency versions as GTOpen
cargo build --release -j 4
```

The binary is `target/release/pfsolve` (`pfsolve.exe` on Windows). The `gpu` feature builds GTOpen's CUDA path; the
bot does not use it.

## Use with the bot
```bash
export POKER_PFSOLVE=/path/to/pfsolve(.exe)       # turns the feature on (when EXPERT's river solve is on)
export POKER_PFSOLVE_THREADS=2                    # solver threads per solve (default 2)
export POKER_PFSOLVE_MAX_SECONDS=5                # per-solve time cap (default 5)
export POKER_PFSOLVE_TIMEOUT=15                   # hard timeout per request (default cap + 10)
export POKER_EXPERT_RIVER_RANGES=narrow           # ranges narrowed by the flop/turn actions (default chart;
                                                  # docs/bots_expert/EXPECTED_RANGE.md, poker_engine/river_ranges.py)
export POKER_RANGE_FLOOR=0.02                     # narrowing: smallest factor per contradicting action (default 0.02)
export POKER_EXPERT_6MAX=1                        # 6-max preflop charts, and the river solve in 6-max hands with two
                                                  # live players on the river (default off;
                                                  # docs/bots_expert/EXPECTED_MULTIWAY.md)
```
The solver is two-player only: a river with three or more live players is never sent to it (counted as
`river_multiway` in `expert_stats`, played by ADVANCED).
One `pfsolve serve` process runs per Python process; it is started on the first river decision and restarted after
a timeout, an error or a crash (that decision is played by ADVANCED and counted in `expert_stats`).

## Protocol
`pfsolve [--threads N] REQUEST.json [OUT.json]` solves one request; `pfsolve [--threads N] serve` reads one JSON
request per stdin line and writes one JSON reply per stdout line, keeping the last solve so that a request with only
a `query` reads another node of it without solving again. The request and reply formats are documented at the top
of `src/main.rs`. Board, ranges and the tree use GTOpen's own syntax (ranges: `AKs:0.5`, `AhKd:0.25`; tree: GTOpen's
`TreeConfig` with `PotPct` / `PrevMult` / `AllIn` sizes per player and street).
