//! Time the layout of one map, in microseconds: the gate is a thousand cells in under a millisecond.
//!
//!   cargo run --release --example bench_layout -- tests/corpus/maps/large.spoider [runs]

use std::time::Instant;

use spoider_core::{Document, compute};

fn main() {
    let mut args = std::env::args().skip(1);
    let path = args.next().expect("a map to lay out");
    let runs: usize = args
        .next()
        .map_or(200, |value| value.parse().expect("a number of runs"));
    let document = Document::load(&path).expect("the map loads");
    let cells = document.count();

    let mut times = Vec::with_capacity(runs);
    for _ in 0..runs {
        let start = Instant::now();
        let layout = compute(&document.root, document.spacing, document.layout);
        std::hint::black_box(&layout);
        times.push(start.elapsed().as_secs_f64() * 1000.0);
    }
    times.sort_by(f64::total_cmp);
    let median = times[times.len() / 2];
    let worst = times[times.len() - 1];
    println!("{cells} cells: median {median:.3} ms, worst {worst:.3} ms over {runs} runs");
}
