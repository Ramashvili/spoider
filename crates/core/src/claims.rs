//! Who has which cell open, as a directory of small files beside the map.
//!
//! An instance names itself `host:pid:started` and keeps one file in the map's lock directory while
//! it has a cell open, with the cell's id written inside it. Nothing here touches the map: a lock is
//! a note about who is typing where, and the document is written only when the document changes.
//!
//! Liveness is asked of the machine that can answer it. On this host the pid and the moment that
//! process began are compared against the kernel's own record, which is exact and needs no clock at
//! all. For another host there is nothing to ask, so the file's time is refreshed every [`BEAT`]
//! and a stamp older than [`LEASE`] is nobody's. That time is written by whoever holds the
//! filesystem, so it is one clock for every reader of a shared map, and no instance's own clock can
//! lie about it.
//!
//! This is the reference implementation's module, ported function for function: the file names, the
//! sentences and the judgements are the same, because two programs writing locks must agree about
//! what one means or they will hand the same cell to two readers.

use std::collections::BTreeMap;
use std::io;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

/// How often a lock's time is refreshed, and how long one is trusted without it. Both exist for a
/// reader on another machine: on this host a pid answers at once, so the lease is only ever the
/// verdict for a claim the kernel cannot be asked about.
pub const BEAT: f64 = 15.0;
pub const LEASE: f64 = 3.0 * BEAT;

/// A pid whose process began this much later than the name says is a different process wearing the
/// same number. A recorded start is whole seconds, so a second or two of slack is ordinary; a pid
/// that came round again is minutes to days away. The comparison is one-sided on purpose: a name
/// that puts the start later than the kernel does is merely a name written loosely, and calling it
/// dead would hand a live editor's cell away.
pub const START_SLACK: f64 = 5.0;

/// The kernel's `USER_HZ`: `/proc` reports times in this unit whatever the machine's own tick rate
/// is, so a start time from `stat` is read with this and never with the clock.
const USER_HZ: f64 = 100.0;

/// The epoch seconds an instant stands for, which is what every judgement here compares.
#[must_use]
pub fn now() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|since| since.as_secs_f64())
        .unwrap_or(0.0)
}

/// The host this process is running on, as the kernel names it.
#[must_use]
pub fn hostname() -> String {
    std::fs::read_to_string("/proc/sys/kernel/hostname")
        .map(|name| name.trim().to_owned())
        .unwrap_or_default()
}

/// The host, the pid and the moment it began, as an instance names them, each possibly empty.
#[must_use]
pub fn parse(instance: &str) -> (&str, &str, &str) {
    let mut parts = instance.splitn(3, ':');
    (
        parts.next().unwrap_or_default(),
        parts.next().unwrap_or_default(),
        parts.next().unwrap_or_default(),
    )
}

/// Where a map's locks live: hidden, beside the file it names, one file per instance.
///
/// The real path is what decides, so an instance that opened the map through a link and one that
/// opened the file itself meet in the same directory: two names for one map would otherwise have
/// two sets of locks and neither would see the other.
#[must_use]
pub fn directory(path: &Path) -> PathBuf {
    let real = std::fs::canonicalize(path).unwrap_or_else(|_| path.to_path_buf());
    let name = real
        .file_name()
        .map(|name| name.to_string_lossy().into_owned())
        .unwrap_or_default();
    real.parent()
        .map(|parent| parent.join(format!(".{name}.locks")))
        .unwrap_or_else(|| PathBuf::from(format!(".{name}.locks")))
}

/// When a process began, from the kernel's own record, or `None` where there is none to read.
///
/// The stat line's second field is the command, in brackets and holding spaces of its own, so the
/// fields are counted from the last bracket. Field 22 is that process's start in ticks since boot
/// and `/proc/stat`'s `btime` is the epoch the boot began, which together give an instant no user
/// clock can move.
#[must_use]
pub fn began_at(pid: u32) -> Option<f64> {
    let line = std::fs::read_to_string(format!("/proc/{pid}/stat")).ok()?;
    let after = line.rsplit_once(')')?.1;
    let ticks: f64 = after.split_whitespace().nth(19)?.parse().ok()?;
    let stat = std::fs::read_to_string("/proc/stat").ok()?;
    for row in stat.lines() {
        if let Some(rest) = row.strip_prefix("btime ") {
            let boot: f64 = rest.split_whitespace().next()?.parse().ok()?;
            return Some(boot + ticks / USER_HZ);
        }
    }
    None
}

/// Whether a process exists at all, which is the question `kill(pid, 0)` answers without a signal.
fn alive(pid: u32) -> bool {
    match std::fs::metadata(format!("/proc/{pid}")) {
        Ok(_) => true,
        // `NotFound` is the one answer that means gone; anything else is a process this reader may
        // not look at, and a lock is not this reader's to take away on a guess.
        Err(error) => error.kind() != io::ErrorKind::NotFound,
    }
}

/// Whether this lock comes from a process on this machine that is no longer that process.
///
/// A lock from another machine is never dead here: only a reader on that host can ask, and guessing
/// would release a cell somebody is still typing into. A pid that a newer process has taken is the
/// reason the moment it began travels in the name: the pid alone would look alive.
#[must_use]
pub fn dead(by: &str) -> bool {
    let (host, pid_text, started) = parse(by);
    if host != hostname() {
        return false;
    }
    let Ok(pid) = pid_text.parse::<u32>() else {
        return false;
    };
    if !alive(pid) {
        return true;
    }
    let Some(began) = began_at(pid) else {
        return false;
    };
    let Ok(started) = started.parse::<f64>() else {
        return false;
    };
    began - started > START_SLACK
}

/// Whether a lock's time is further than the lease from now, in either direction.
///
/// Both directions matter: a stamp in the future is a timer running ahead of this reader, and
/// treating it as fresh would let one crashed editor hold a cell for as long as its clock is off.
#[must_use]
pub fn stale(stamp: f64, now: f64) -> bool {
    (now - stamp).abs() > LEASE
}

/// Whether a lock is nobody's, judged by whoever can actually answer for it.
///
/// On this host the kernel answers exactly, so a pid that is still running is a live editor even if
/// its event loop has not run for a minute, which is what a suspended process looks like; the lease
/// would otherwise take a cell away from somebody who is coming back. On another host there is
/// nobody to ask, so the file's own time is the whole verdict.
#[must_use]
pub fn expired(instance: &str, stamp: f64, now: f64) -> bool {
    if parse(instance).0 == hostname() {
        return dead(instance);
    }
    stale(stamp, now)
}

/// Instance -> cell, for every lock still held, removing the expired ones as they are found.
///
/// The sweep belongs to reading on purpose: a file left by a crash is the only thing that would make
/// this directory grow, and a reader is already looking at the directory.
#[must_use]
pub fn held(path: &Path, now: f64) -> BTreeMap<String, String> {
    let mut found = BTreeMap::new();
    let mut swept = false;
    for (entry, stamp, cell) in entries(path, now) {
        let name = entry
            .file_name()
            .map(|name| name.to_string_lossy().into_owned())
            .unwrap_or_default();
        if expired(&name, stamp, now) {
            // a directory this reader may look into but not write in: the lock stays, which is the
            // safe way round, and nothing here is worth taking the editor down for
            if std::fs::remove_file(&entry).is_ok() {
                swept = true;
            }
            continue;
        }
        if !cell.is_empty() {
            found.insert(name, cell);
        }
    }
    if swept {
        tidy(path);
    }
    found
}

/// Cell -> instance, for every cell a live instance other than `mine` has open.
#[must_use]
pub fn holders(path: &Path, mine: Option<&str>, now: f64) -> BTreeMap<String, String> {
    let mut flipped = BTreeMap::new();
    for (instance, cell) in held(path, now) {
        if Some(instance.as_str()) != mine {
            flipped.insert(cell, instance);
        }
    }
    flipped
}

/// Every lock file in the directory, with its time and what it says, and no half-written ones.
fn entries(path: &Path, now: f64) -> Vec<(PathBuf, f64, String)> {
    let Ok(listing) = std::fs::read_dir(directory(path)) else {
        return Vec::new();
    };
    let mut found = Vec::new();
    for entry in listing.flatten() {
        let name = entry.file_name().to_string_lossy().into_owned();
        let Ok(meta) = entry.metadata() else { continue };
        let stamp = meta
            .modified()
            .ok()
            .and_then(|when| when.duration_since(UNIX_EPOCH).ok())
            .map(|since| since.as_secs_f64())
            .unwrap_or(0.0);
        if name.starts_with('.') {
            // a write on its way in, under its temporary name; one that has sat there longer than a
            // lease is the leavings of a crash in the middle of the write
            if now - stamp > LEASE {
                let _ = std::fs::remove_file(entry.path());
            }
            continue;
        }
        let Ok(text) = std::fs::read_to_string(entry.path()) else {
            continue;
        };
        found.push((entry.path(), stamp, text.trim().to_owned()));
    }
    found
}

/// Take the directory away when the sweep left nothing in it. A peer still in there says no.
fn tidy(path: &Path) {
    let _ = std::fs::remove_dir(directory(path));
}

/// Say that this instance has this cell open, creating the directory when it is not there.
///
/// The write lands under a name of its own and is renamed into place, so a reader looking at the
/// same moment sees the old lock or the new one and never half of either.
pub fn write(path: &Path, instance: &str, cell: &str) -> io::Result<()> {
    let where_ = directory(path);
    std::fs::create_dir_all(&where_)?;
    let temporary = where_.join(format!(".{instance}.{}.tmp", std::process::id()));
    std::fs::write(&temporary, format!("{cell}\n"))?;
    std::fs::rename(&temporary, where_.join(instance))
}

/// Refresh this instance's lock: its time, or the whole file when it has gone missing.
pub fn beat(path: &Path, instance: &str, cell: &str) -> io::Result<()> {
    let entry = directory(path).join(instance);
    match std::fs::File::options().write(true).open(&entry) {
        Ok(file) => file.set_modified(SystemTime::now()),
        Err(_) => write(path, instance, cell),
    }
}

/// Take this instance's lock out, and the directory with it when it was the last one.
pub fn release(path: &Path, instance: &str) {
    let where_ = directory(path);
    let _ = std::fs::remove_file(where_.join(instance));
    let _ = std::fs::remove_dir(where_);
}

/// Remove every expired lock and say how many went, which a map's first reader does.
#[must_use]
pub fn sweep(path: &Path, now: f64) -> usize {
    let before: Vec<String> = entries(path, now)
        .into_iter()
        .filter_map(|(entry, _, _)| {
            entry
                .file_name()
                .map(|name| name.to_string_lossy().into_owned())
        })
        .filter(|name| !name.starts_with('.'))
        .collect();
    let _ = held(path, now);
    let after: Vec<String> = entries(path, now)
        .into_iter()
        .filter_map(|(entry, _, _)| {
            entry
                .file_name()
                .map(|name| name.to_string_lossy().into_owned())
        })
        .filter(|name| !name.starts_with('.'))
        .collect();
    before.iter().filter(|name| !after.contains(name)).count()
}
