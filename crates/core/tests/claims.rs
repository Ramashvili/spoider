//! Who holds a cell: the directory beside the map, and the ghosts a crash leaves in it.
//!
//! The reference implementation's own tests, one for one: the same names, the same judgements about
//! a dead pid and a lease run out, and the same tidying. They are the oracle for this module, so a
//! case the old program answers has an answer here that must match it.

use std::path::{Path, PathBuf};
use std::process::Command;

use spoider_core::claims;

/// A directory of its own for each test, removed when the test ends.
struct Scratch(PathBuf);

impl Scratch {
    fn new(name: &str) -> Self {
        let mut path = std::env::temp_dir();
        path.push(format!(
            "spoider-claims-{}-{name}-{:?}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|since| since.as_nanos())
                .unwrap_or(0)
        ));
        std::fs::create_dir_all(&path).expect("a scratch directory");
        Self(path)
    }

    fn map(&self) -> PathBuf {
        let path = self.0.join("map.spoider");
        std::fs::write(&path, "{\"root\": {}}\n").expect("a map");
        path
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

fn mine() -> String {
    format!(
        "{}:{}:{}",
        claims::hostname(),
        std::process::id(),
        claims::began_at(std::process::id()).unwrap_or(0.0) as i64
    )
}

fn a_dead_pid() -> u32 {
    let mut child = Command::new("true").spawn().expect("a process");
    child.wait().expect("it ends");
    child.id()
}

fn set_time(path: &Path, stamp: f64) {
    let when = std::time::UNIX_EPOCH + std::time::Duration::from_secs_f64(stamp);
    std::fs::File::options()
        .write(true)
        .open(path)
        .expect("the entry")
        .set_modified(when)
        .expect("a time to set");
}

fn mtime(path: &Path) -> f64 {
    std::fs::metadata(path)
        .expect("the entry")
        .modified()
        .expect("a time")
        .duration_since(std::time::UNIX_EPOCH)
        .expect("an epoch")
        .as_secs_f64()
}

#[test]
fn a_claim_names_its_host_its_pid_and_when_it_began() {
    let myself = mine();
    let (host, pid, started) = claims::parse(&myself);
    assert_eq!(host, claims::hostname());
    assert!(pid.parse::<u32>().is_ok(), "a pid: {pid}");
    assert!(started.parse::<i64>().is_ok(), "a moment: {started}");
}

#[test]
fn a_lock_from_another_machine_is_never_dead() {
    // Only a reader on that host can ask, and guessing would release a cell somebody is typing in.
    assert!(!claims::dead("elsewhere.example:1:0"));
}

#[test]
fn a_lock_from_this_process_is_alive() {
    assert!(!claims::dead(&mine()));
}

#[test]
fn a_lock_without_a_pid_is_left_alone() {
    assert!(!claims::dead("here-only"));
}

#[test]
fn a_pid_a_newer_process_has_taken_is_not_ours() {
    // The pid alone would look alive, which is why the moment it began travels in the name.
    let reused = format!("{}:{}:1", claims::hostname(), std::process::id());
    assert!(
        claims::dead(&reused),
        "this pid began long after second one"
    );
}

#[test]
fn the_directory_sits_beside_the_map_and_is_hidden() {
    let scratch = Scratch::new("directory");
    let map = scratch.map();
    let where_ = claims::directory(&map);
    assert_eq!(where_.parent(), map.parent());
    assert_eq!(
        where_.file_name().map(|name| name.to_string_lossy()),
        Some(format!(".{}.locks", map.file_name().unwrap().to_string_lossy()).into())
    );
}

#[test]
fn writing_a_lock_puts_the_cell_in_a_file_of_its_own() {
    let scratch = Scratch::new("write");
    let map = scratch.map();
    let before = std::fs::read_to_string(&map).unwrap();
    claims::write(&map, &mine(), "000000000004").expect("a lock");

    let text = std::fs::read_to_string(claims::directory(&map).join(mine())).unwrap();
    assert_eq!(text.trim(), "000000000004");
    assert_eq!(
        claims::held(&map, claims::now()).get(&mine()),
        Some(&"000000000004".to_owned())
    );
    assert_eq!(
        std::fs::read_to_string(&map).unwrap(),
        before,
        "the map itself is not touched"
    );
}

#[test]
fn holder_flips_the_reading_and_leaves_out_mine() {
    let scratch = Scratch::new("holders");
    let map = scratch.map();
    claims::write(&map, &mine(), "000000000001").unwrap();
    claims::write(&map, "elsewhere.example:1:0", "000000000002").unwrap();

    let held = claims::holders(&map, Some(&mine()), claims::now());
    assert_eq!(held.len(), 1);
    assert_eq!(
        held.get("000000000002").map(String::as_str),
        Some("elsewhere.example:1:0")
    );
}

#[test]
fn a_lock_whose_process_is_gone_is_taken_out_as_it_is_read() {
    let scratch = Scratch::new("dead");
    let map = scratch.map();
    let gone = format!("{}:{}:1", claims::hostname(), a_dead_pid());
    claims::write(&map, &gone, "000000000002").unwrap();
    claims::write(&map, &mine(), "000000000001").unwrap();

    let held = claims::held(&map, claims::now());
    assert_eq!(held.len(), 1);
    assert!(held.contains_key(&mine()));
    assert!(!claims::directory(&map).join(&gone).exists());
}

#[test]
fn a_lock_from_another_machine_lives_out_its_lease() {
    // The time is the reader's clock as much as the writer's, so the lease is the whole verdict.
    let scratch = Scratch::new("lease");
    let map = scratch.map();
    let elsewhere = "elsewhere.example:1:0";
    claims::write(&map, elsewhere, "000000000002").unwrap();
    let entry = claims::directory(&map).join(elsewhere);

    let now = claims::now();
    assert_eq!(
        claims::held(&map, now).get(elsewhere).map(String::as_str),
        Some("000000000002")
    );

    set_time(&entry, now - claims::LEASE - 1.0);
    assert!(claims::held(&map, now).is_empty());
    assert!(!entry.exists(), "and it is cleared away, not just ignored");
}

#[test]
fn a_beat_moves_the_time_without_rewriting_the_file() {
    let scratch = Scratch::new("beat");
    let map = scratch.map();
    claims::write(&map, &mine(), "000000000003").unwrap();
    let entry = claims::directory(&map).join(mine());
    let old = claims::now() - claims::LEASE - 1.0;
    set_time(&entry, old);

    claims::beat(&map, &mine(), "000000000003").expect("a beat");

    assert!(mtime(&entry) > old + claims::LEASE);
    assert_eq!(
        std::fs::read_to_string(&entry).unwrap().trim(),
        "000000000003"
    );
}

#[test]
fn a_beat_puts_the_file_back_when_it_has_gone() {
    let scratch = Scratch::new("beat-back");
    let map = scratch.map();
    claims::write(&map, &mine(), "000000000003").unwrap();
    std::fs::remove_file(claims::directory(&map).join(mine())).unwrap();

    claims::beat(&map, &mine(), "000000000003").expect("a beat");

    assert_eq!(
        claims::held(&map, claims::now())
            .get(&mine())
            .map(String::as_str),
        Some("000000000003")
    );
}

#[test]
fn release_takes_the_last_lock_and_the_directory_with_it() {
    let scratch = Scratch::new("release");
    let map = scratch.map();
    claims::write(&map, &mine(), "000000000005").unwrap();

    claims::release(&map, &mine());

    assert!(!claims::directory(&map).exists());
    assert!(claims::held(&map, claims::now()).is_empty());
}

#[test]
fn release_leaves_the_directory_when_a_peer_is_still_in_it() {
    let scratch = Scratch::new("release-peer");
    let map = scratch.map();
    claims::write(&map, &mine(), "000000000005").unwrap();
    claims::write(&map, "elsewhere.example:1:0", "000000000006").unwrap();

    claims::release(&map, &mine());

    let held = claims::held(&map, claims::now());
    assert_eq!(held.len(), 1);
    assert_eq!(
        held.get("elsewhere.example:1:0").map(String::as_str),
        Some("000000000006")
    );
}

#[test]
fn a_sweep_says_how_many_locks_it_cleared() {
    let scratch = Scratch::new("sweep");
    let map = scratch.map();
    claims::write(&map, &mine(), "000000000005").unwrap();
    claims::write(
        &map,
        &format!("{}:{}:1", claims::hostname(), a_dead_pid()),
        "000000000006",
    )
    .unwrap();

    assert_eq!(claims::sweep(&map, claims::now()), 1);
    assert_eq!(claims::sweep(&map, claims::now()), 0);
}

#[test]
fn a_map_with_no_lock_directory_reads_as_nobody_holding_anything() {
    let scratch = Scratch::new("empty");
    let map = scratch.map();
    assert!(claims::held(&map, claims::now()).is_empty());
    assert!(claims::holders(&map, None, claims::now()).is_empty());
    assert_eq!(claims::sweep(&map, claims::now()), 0);
}

#[test]
fn a_link_and_the_file_it_names_share_their_locks() {
    // Two names for one map are one map: a lock written through the link is read at the file.
    let scratch = Scratch::new("link");
    let map = scratch.map();
    let link = scratch.0.join("shortcut.spoider");
    std::os::unix::fs::symlink(&map, &link).expect("a link");

    claims::write(&link, &mine(), "000000000007").unwrap();

    assert_eq!(
        claims::held(&map, claims::now())
            .get(&mine())
            .map(String::as_str),
        Some("000000000007")
    );
    assert!(!scratch.0.join(".shortcut.spoider.locks").exists());
}

#[test]
fn a_lock_on_this_machine_is_judged_by_its_process_and_nothing_else() {
    // A suspended editor is still an editor: its event loop stops, its process does not.
    let scratch = Scratch::new("suspended");
    let map = scratch.map();
    claims::write(&map, &mine(), "000000000008").unwrap();
    let entry = claims::directory(&map).join(mine());
    set_time(&entry, claims::now() - claims::LEASE - 60.0);

    assert_eq!(
        claims::held(&map, claims::now())
            .get(&mine())
            .map(String::as_str),
        Some("000000000008"),
        "the pid is running, so the cell is theirs"
    );
    assert!(entry.exists());
}

#[test]
fn a_lock_from_another_machine_whose_time_runs_ahead_is_nobody_s() {
    // The time can be ahead of this reader too, and a stamp from the future never goes quiet.
    let scratch = Scratch::new("ahead");
    let map = scratch.map();
    let elsewhere = "elsewhere.example:1:0";
    claims::write(&map, elsewhere, "000000000009").unwrap();
    let entry = claims::directory(&map).join(elsewhere);
    set_time(&entry, claims::now() + claims::LEASE + 60.0);

    assert!(claims::held(&map, claims::now()).is_empty());
    assert!(!entry.exists());
}

#[test]
fn a_sweep_that_clears_the_last_lock_takes_the_directory_too() {
    let scratch = Scratch::new("sweep-last");
    let map = scratch.map();
    claims::write(
        &map,
        &format!("{}:{}:1", claims::hostname(), a_dead_pid()),
        "000000000011",
    )
    .unwrap();

    assert_eq!(claims::sweep(&map, claims::now()), 1);
    assert!(!claims::directory(&map).exists());
}

#[test]
fn leavings_of_an_interrupted_write_are_cleared_once_they_are_old() {
    // A write cleans up after itself, but a process killed mid-write cannot.
    let scratch = Scratch::new("leavings");
    let map = scratch.map();
    claims::write(&map, &mine(), "000000000012").unwrap();
    let leavings = claims::directory(&map).join(format!(".{}.abcd1234.tmp", mine()));
    std::fs::write(&leavings, "half a cell id").unwrap();
    set_time(&leavings, claims::now() - claims::LEASE - 5.0);

    let _ = claims::held(&map, claims::now());

    assert!(!leavings.exists());
}
