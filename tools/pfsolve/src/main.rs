//! pfsolve: solve one heads-up postflop spot with GTOpen's `solver` crate and
//! report the strategy at one node, as JSON. Links only the solver crate (no
//! server, no share/upload code path).
//!
//! usage:
//!   pfsolve [--threads N] REQUEST.json [OUT.json]   one request, one response
//!   pfsolve [--threads N] serve                     one JSON request per stdin line,
//!                                                   one JSON response per stdout line;
//!                                                   a request with only "query" reuses the
//!                                                   last solved spot (no re-solve)
//!
//! request:
//! {
//!   "spot":  {"board": "Ks7h2d", "range_oop": "...", "range_ip": "...",
//!             "tree": <GTOpen TreeConfig: starting_pot, effective_stack, oop/ip [flop,turn,river]
//!                      {bet, raise, donk} with {"PotPct": 33} | {"PrevMult": 2.5} | "AllIn", ...>},
//!   "solve": {"max_iterations": 1000, "target_exploit_pct": 0.5, "check_every": 10,
//!             "max_seconds": 0 (= no limit), "storage": "i16"|"f32", "algo": "dcfr", "gpu": false},
//!   "query": {"path": [{"type": "action", "index": 0}, {"type": "card", "card": "4c"}, ...],
//!             "hero": "AhKd", "all_hands": false, "ranges": false}
//! }
//! Exploitability = GTOpen's own measure: mean of both players' best-response gains, in chips
//! and as % of the starting pot (`Solver::exploitability`, best_response.rs).
use std::{
    io::{BufRead, Write},
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc,
    },
    time::Instant,
};

use serde_json::{json, Value};
use solver::{cards::parse_cards, Algorithm, PathStep, RunOptions, Solver, Spot, SpotConfig, Storage};

#[cfg(windows)]
fn peak_rss_mb() -> Option<f64> {
    #[repr(C)]
    struct Pmc {
        cb: u32,
        page_fault_count: u32,
        peak_working_set_size: usize,
        working_set_size: usize,
        quota_peak_paged_pool_usage: usize,
        quota_paged_pool_usage: usize,
        quota_peak_non_paged_pool_usage: usize,
        quota_non_paged_pool_usage: usize,
        pagefile_usage: usize,
        peak_pagefile_usage: usize,
    }
    extern "system" {
        fn GetCurrentProcess() -> isize;
        fn K32GetProcessMemoryInfo(h: isize, p: *mut Pmc, cb: u32) -> i32;
    }
    let mut pmc: Pmc = unsafe { std::mem::zeroed() };
    pmc.cb = std::mem::size_of::<Pmc>() as u32;
    // SAFETY: pmc is a correctly sized, writable PROCESS_MEMORY_COUNTERS.
    let ok = unsafe { K32GetProcessMemoryInfo(GetCurrentProcess(), &mut pmc, pmc.cb) };
    if ok == 0 {
        None
    } else {
        Some(pmc.peak_working_set_size as f64 / (1024.0 * 1024.0))
    }
}

#[cfg(not(windows))]
fn peak_rss_mb() -> Option<f64> {
    None
}

struct Held {
    solver: Solver,
}

fn err(msg: impl Into<String>) -> Value {
    json!({"ok": false, "error": msg.into()})
}

fn solve(req: &Value, held: &mut Option<Held>) -> Result<Value, String> {
    let t_total = Instant::now();
    let mut out = json!({"ok": true});
    if let Some(spot_v) = req.get("spot") {
        let sopt = req.get("solve").cloned().unwrap_or(json!({}));
        let max_iterations = sopt.get("max_iterations").and_then(Value::as_u64).unwrap_or(1000) as u32;
        let target = sopt.get("target_exploit_pct").and_then(Value::as_f64).unwrap_or(0.5);
        let check_every = sopt.get("check_every").and_then(Value::as_u64).unwrap_or(10) as u32;
        let max_seconds = sopt.get("max_seconds").and_then(Value::as_f64).unwrap_or(0.0);
        let use_gpu = sopt.get("gpu").and_then(Value::as_bool).unwrap_or(false);
        let storage = match sopt.get("storage").and_then(Value::as_str).unwrap_or("i16") {
            "f32" => Storage::F32,
            "i16" => Storage::Compressed,
            o => return Err(format!("storage {o:?}: use i16 or f32")),
        };
        let storage = if use_gpu { Storage::F32 } else { storage };
        let algo = Algorithm::parse(sopt.get("algo").and_then(Value::as_str).unwrap_or("dcfr"))?;

        let config: SpotConfig =
            serde_json::from_value(spot_v.clone()).map_err(|e| format!("spot: {e}"))?;
        let t0 = Instant::now();
        let spot = Spot::new(config)?;
        if sopt.get("dry_run").and_then(Value::as_bool).unwrap_or(false) {
            // size the spot without allocating the solver arenas
            out["tree"] = json!({
                "nodes": spot.tree.nodes.len(),
                "action_nodes": spot.num_action_nodes(),
                "hands": [spot.hands[0].len(), spot.hands[1].len()],
                "arena_mb_i16": spot.arena_bytes_for(Storage::Compressed) as f64 / 1e6,
                "arena_mb_f32": spot.arena_bytes_for(Storage::F32) as f64 / 1e6,
                "tree_mb": spot.tree.bytes() as f64 / 1e6,
            });
            out["timing"] = json!({"build_s": t0.elapsed().as_secs_f64()});
            out["peak_rss_mb"] = json!(peak_rss_mb());
            return Ok(out);
        }
        let mut s = Solver::with_storage(Arc::new(spot), storage);
        s.algo = algo;
        let build_s = t0.elapsed().as_secs_f64();
        out["tree"] = json!({
            "nodes": s.spot.tree.nodes.len(),
            "action_nodes": s.spot.num_action_nodes(),
            "hands": [s.spot.hands[0].len(), s.spot.hands[1].len()],
            "arena_mb": s.arena_bytes() as f64 / 1e6,
            "storage": format!("{storage:?}"),
            "algo": format!("{:?}", s.algo),
            "isomorphism": s.use_isomorphism,
            "starting_pot": s.spot.tree.config.starting_pot,
        });
        let opts = RunOptions {
            max_iterations,
            target_exploit_pct: target,
            check_every,
        };
        let t1 = Instant::now();
        let (trace, last, stopped_by) = if use_gpu {
            run_gpu(&mut s, &opts, max_seconds)?
        } else {
            let stop = AtomicBool::new(false);
            let mut trace: Vec<Value> = Vec::new();
            let mut timed_out = false;
            let last = s.run(&opts, &stop, |p| {
                trace.push(json!([p.iteration, p.exploit_pct_pot, p.elapsed_secs]));
                if max_seconds > 0.0 && p.elapsed_secs >= max_seconds {
                    timed_out = true;
                    stop.store(true, Ordering::Relaxed);
                }
            });
            let by = if last.exploit_pct_pot <= target {
                "target"
            } else if timed_out {
                "max_seconds"
            } else {
                "max_iterations"
            };
            (trace, (last.iteration, last.exploit_chips, last.exploit_pct_pot), by)
        };
        let solve_s = t1.elapsed().as_secs_f64();
        out["solve"] = json!({
            "iterations": last.0,
            "exploit_chips": last.1,
            "exploit_pct_pot": last.2,
            "target_exploit_pct": target,
            "stopped_by": stopped_by,
            "gpu": use_gpu,
            "trace_iter_pct_secs": trace,
        });
        out["timing"] = json!({"build_s": build_s, "solve_s": solve_s});
        *held = Some(Held { solver: s });
    }
    if let Some(q) = req.get("query") {
        let h = held.as_ref().ok_or("query without a solved spot")?;
        let t2 = Instant::now();
        out["node"] = query(&h.solver, q)?;
        let qs = t2.elapsed().as_secs_f64();
        if out.get("timing").is_none() {
            out["timing"] = json!({});
        }
        out["timing"]["query_s"] = json!(qs);
    }
    if out.get("timing").is_none() {
        out["timing"] = json!({});
    }
    out["timing"]["total_s"] = json!(t_total.elapsed().as_secs_f64());
    out["peak_rss_mb"] = json!(peak_rss_mb());
    Ok(out)
}

#[cfg(feature = "gpu")]
fn run_gpu(
    s: &mut Solver,
    opts: &RunOptions,
    max_seconds: f64,
) -> Result<(Vec<Value>, (u32, f64, f64), &'static str), String> {
    let pot = s.spot.tree.config.starting_pot;
    let start = Instant::now();
    // Same rule as GTOpen's solve-cli with SOLVER_GPU_MAX_CARDS_PER_GROUP=auto: the upstream resident
    // layout if it fits the budget (free VRAM - 1 GB, at most 88% of the card), else the resident layout
    // with terminal cfvs in scratch, else the fewest turn groups that fit.
    let budget = match solver::gpu::vram_info_mb() {
        Some((free, total)) => free.saturating_sub(1024).min(total * 88 / 100) * 1_000_000,
        None => u64::MAX,
    };
    let (mut gpu, layout) = match solver::gpu::GpuSolver::new_with_budget(s, budget) {
        Ok(g) => (g, "resident (upstream)".to_string()),
        Err(_) => {
            let o = solver::gpu::HuGpuOptions {
                budget_bytes: Some(budget),
                terminal_scratch: Some(true),
                full_arenas: None,
                max_cards_per_group: None,
            };
            let g = solver::gpu::GpuSolver::with_options(s, &o)?;
            let d = g.describe();
            (g, d)
        }
    };
    let init_s = start.elapsed().as_secs_f64();
    let mut trace = vec![
        json!(["gpu_init_s", init_s]),
        json!(["gpu_budget_mb", budget as f64 / 1e6]),
        json!(["gpu_layout", layout]),
    ];
    loop {
        gpu.iterate()?;
        let check = gpu.iteration % opts.check_every.max(1) == 0 || gpu.iteration >= opts.max_iterations;
        if check {
            gpu.synchronize()?;
            let e = gpu.exploitability(s)?;
            let pct = e / pot * 100.0;
            let el = start.elapsed().as_secs_f64();
            trace.push(json!([gpu.iteration, pct, el]));
            let by = if pct <= opts.target_exploit_pct {
                Some("target")
            } else if gpu.iteration >= opts.max_iterations {
                Some("max_iterations")
            } else if max_seconds > 0.0 && el >= max_seconds {
                Some("max_seconds")
            } else {
                None
            };
            if let Some(by) = by {
                gpu.sync_to_cpu(s)?;
                return Ok((trace, (gpu.iteration, e, pct), by));
            }
        }
    }
}

#[cfg(not(feature = "gpu"))]
fn run_gpu(
    _s: &mut Solver,
    _opts: &RunOptions,
    _max_seconds: f64,
) -> Result<(Vec<Value>, (u32, f64, f64), &'static str), String> {
    Err("gpu requested but this binary was built without --features gpu".into())
}

/// Strategy-only query: walk the path (reach products) and read the average strategy at the node.
/// No EV / equity traversals (GTOpen's node_view does those for every hand, which on a flop root
/// costs seconds).
fn query_fast(s: &Solver, path: &[PathStep], q: &Value) -> Result<Value, String> {
    use solver::tree::{Action, KIND_ACTION, KIND_CHANCE, KIND_TERM_FOLD, KIND_TERM_SHOWDOWN};
    let spot = &*s.spot;
    let walk = s.walk_path(path)?;
    let node = &spot.tree.nodes[walk.node_idx as usize];
    let mut board: Vec<String> = spot.board.iter().map(|&c| solver::cards::card_to_string(c)).collect();
    for i in 0..walk.dealt.len as usize {
        board.push(solver::cards::card_to_string(walk.dealt.cards[i]));
    }
    let pot = node.put[0] + node.put[1];
    let node_type = match node.kind {
        KIND_ACTION => "action",
        KIND_CHANCE => "chance",
        KIND_TERM_FOLD => "terminal_fold",
        KIND_TERM_SHOWDOWN => "terminal_showdown",
        _ => "?",
    };
    let mut out = json!({"node_type": node_type, "street": node.street, "board": board, "pot": pot, "put": node.put,
                         "query_mode": "strategy_only"});
    if node.kind == KIND_ACTION {
        let p = node.player as usize;
        let na = node.num_children as usize;
        let actions: Vec<Value> = (0..na)
            .map(|a| {
                let action = spot.tree.actions[node.actions_start as usize + a];
                let child = &spot.tree.nodes[spot.tree.children[node.children_start as usize + a] as usize];
                let all_in = action.is_aggressive()
                    && (spot.tree.config.effective_stack - (child.put[p] - spot.tree.config.starting_pot / 2.0)).abs() < 1e-6;
                let (kind, amount) = match action {
                    Action::Fold => ("fold", 0.0),
                    Action::Check => ("check", 0.0),
                    Action::Call(x) => ("call", x),
                    Action::Bet(x) => ("bet", x),
                    Action::Raise(x) => ("raise", x),
                };
                json!({"label": action.label(pot, all_in), "kind": kind, "amount": amount, "all_in": all_in})
            })
            .collect();
        let nh = spot.hands[p].len();
        let sigma = s.average_strategy(walk.node_idx, node);
        let mut agg = vec![0f64; na];
        let tot: f64 = walk.reach[p].iter().map(|&r| r as f64).sum();
        for i in 0..nh {
            for a in 0..na {
                agg[a] += walk.reach[p][i] as f64 * sigma[a * nh + i] as f64;
            }
        }
        if tot > 0.0 {
            agg.iter_mut().for_each(|x| *x /= tot);
        }
        out["player"] = json!(p);
        out["actions"] = json!(actions);
        out["range_action_freqs"] = json!(agg);
        if let Some(hero) = q.get("hero").and_then(Value::as_str) {
            let cards = parse_cards(hero)?;
            if cards.len() != 2 {
                return Err(format!("hero {hero:?}: need two cards"));
            }
            let idx = spot.hands[p].iter().position(|h| {
                (h.c1 == cards[0] && h.c2 == cards[1]) || (h.c1 == cards[1] && h.c2 == cards[0])
            });
            out["hero"] = match idx {
                Some(i) => json!({"combo": hero, "strategy": (0..na).map(|a| sigma[a * nh + i]).collect::<Vec<_>>(),
                                  "reach": walk.reach[p][i], "range_weight": spot.hands[p][i].weight}),
                None => json!({"combo": hero, "error": "hero combo not in the acting player's range at this node (not in range, or blocked by the board)"}),
            };
        }
    } else {
        out["player"] = Value::Null;
        out["actions"] = json!([]);
    }
    if q.get("ranges").and_then(Value::as_bool).unwrap_or(false) {
        let mut r = Vec::new();
        for p in 0..2 {
            let mx = walk.reach[p].iter().cloned().fold(0f32, f32::max);
            let toks: Vec<String> = spot.hands[p]
                .iter()
                .zip(walk.reach[p].iter())
                .filter(|(_, &x)| mx > 0.0 && x / mx >= 1e-4)
                .map(|(h, &x)| format!("{}:{:.4}", solver::cards::combo_to_string(h.c1, h.c2), x / mx))
                .collect();
            r.push(toks.join(","));
        }
        out["ranges"] = json!({"oop": r[0], "ip": r[1]});
    }
    Ok(out)
}

fn query(s: &Solver, q: &Value) -> Result<Value, String> {
    let path: Vec<PathStep> = match q.get("path") {
        Some(p) => serde_json::from_value(p.clone()).map_err(|e| format!("path: {e}"))?,
        None => Vec::new(),
    };
    if !q.get("evs").and_then(Value::as_bool).unwrap_or(false) {
        return query_fast(s, &path, q);
    }
    let v = s.node_view(&path)?;
    let mut node = json!({
        "node_type": v.node_type,
        "street": v.street,
        "board": v.board,
        "pot": v.pot,
        "put": v.put,
        "player": v.player,
        "actions": v.actions.iter().map(|a| json!({"label": a.label, "kind": a.kind, "amount": a.amount})).collect::<Vec<_>>(),
        "available_cards": v.available_cards,
    });
    if let Some(p) = v.player {
        let p = p as usize;
        let hands = &v.players[p].hands;
        let na = v.actions.len();
        // range-level action frequencies (reach-weighted)
        let mut agg = vec![0f64; na];
        let mut tot = 0f64;
        for h in hands {
            if let Some(st) = &h.strategy {
                for a in 0..na {
                    agg[a] += h.reach as f64 * st[a] as f64;
                }
                tot += h.reach as f64;
            }
        }
        if tot > 0.0 {
            for x in agg.iter_mut() {
                *x /= tot;
            }
        }
        node["range_action_freqs"] = json!(agg);
        if let Some(hero) = q.get("hero").and_then(Value::as_str) {
            let cards = parse_cards(hero)?;
            if cards.len() != 2 {
                return Err(format!("hero {hero:?}: need two cards"));
            }
            let found = hands.iter().find(|h| {
                (h.c1 == cards[0] && h.c2 == cards[1]) || (h.c1 == cards[1] && h.c2 == cards[0])
            });
            node["hero"] = match found {
                Some(h) => json!({"combo": h.combo, "strategy": h.strategy, "evs": h.evs, "reach": h.reach, "eq": h.eq}),
                None => json!({"combo": hero, "error": "hero combo not in the acting player's range at this node (not in range, or blocked by the board)"}),
            };
        }
        if q.get("all_hands").and_then(Value::as_bool).unwrap_or(false) {
            node["hands"] = json!(hands
                .iter()
                .map(|h| json!({"combo": h.combo, "reach": h.reach, "strategy": h.strategy}))
                .collect::<Vec<_>>());
        }
    }
    if q.get("ranges").and_then(Value::as_bool).unwrap_or(false) {
        // Both players' reach at this node as GTOpen range strings (weights scaled so the max is 1),
        // ready to feed into the next street's solve.
        let mut r = Vec::new();
        for p in 0..2 {
            let hs = &v.players[p].hands;
            let mx = hs.iter().map(|h| h.reach).fold(0f32, f32::max);
            let toks: Vec<String> = hs
                .iter()
                .filter(|h| mx > 0.0 && h.reach / mx >= 1e-4)
                .map(|h| format!("{}:{:.4}", h.combo, h.reach / mx))
                .collect();
            r.push(toks.join(","));
        }
        node["ranges"] = json!({"oop": r[0], "ip": r[1]});
    }
    Ok(node)
}

fn main() {
    let mut args: Vec<String> = std::env::args().skip(1).collect();
    if args.len() >= 2 && args[0] == "--threads" {
        let n: usize = args[1].parse().expect("--threads N");
        rayon::ThreadPoolBuilder::new().num_threads(n).build_global().expect("thread pool");
        args.drain(0..2);
    }
    if args.is_empty() {
        eprintln!("usage: pfsolve [--threads N] REQUEST.json [OUT.json] | pfsolve [--threads N] serve");
        std::process::exit(1);
    }
    let threads = rayon::current_num_threads();
    let mut held: Option<Held> = None;
    if args[0] == "serve" {
        let stdin = std::io::stdin();
        let mut stdout = std::io::stdout();
        for line in stdin.lock().lines() {
            let line = match line {
                Ok(l) => l,
                Err(_) => break,
            };
            if line.trim().is_empty() {
                continue;
            }
            let mut resp = match serde_json::from_str::<Value>(&line) {
                Ok(req) => solve(&req, &mut held).unwrap_or_else(err),
                Err(e) => err(format!("bad JSON: {e}")),
            };
            resp["threads"] = json!(threads);
            writeln!(stdout, "{}", resp).ok();
            stdout.flush().ok();
        }
        return;
    }
    let text = std::fs::read_to_string(&args[0]).unwrap_or_else(|e| {
        eprintln!("cannot read {}: {e}", args[0]);
        std::process::exit(1)
    });
    let req: Value = serde_json::from_str(&text).unwrap_or_else(|e| {
        eprintln!("bad JSON: {e}");
        std::process::exit(1)
    });
    let mut resp = solve(&req, &mut held).unwrap_or_else(err);
    resp["threads"] = json!(threads);
    let s = serde_json::to_string_pretty(&resp).unwrap();
    match args.get(1) {
        Some(p) => std::fs::write(p, s).expect("write output"),
        None => println!("{s}"),
    }
    if resp["ok"] != json!(true) {
        std::process::exit(2);
    }
}
