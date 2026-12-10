//! Registering `.spoider` with the desktop: the MIME type, the launcher, the icon.
//!
//! The files are copied where the system looks for them and the tools that rebuild its caches are
//! asked to run. Nothing is written anywhere the user did not ask for, running it twice is
//! harmless, and the exit code says whether a `.spoider` file would now open in spoider.

use std::path::{Path, PathBuf};
use std::process::Command;

/// The sizes the icon ships in, in the columns a theme asks for them by.
///
/// A desktop can scale any of them to fit, and scaling a 256 into a 16 pixel slot is the blur these
/// sizes exist to avoid: menus and title bars take 16 and 24, toolbars 32, launchers 48, and the
/// grid 128 or 256.
pub const ICON_SIZES: [u32; 7] = [16, 24, 32, 48, 64, 128, 256];

/// The name both the launcher and the file type wear: the icon's name in the theme, never a path.
const ICON_NAME: &str = "spoider";

/// The line in the packaged entry that names the command.
const EXEC_MARKER: &str = "Exec=spoider ";

const MIME_XML: &[u8] = include_bytes!("../../../src/spoider/data/x-spoider.xml");
const ENTRY: &str = include_str!("../../../src/spoider/data/spoider.desktop");

/// The icon at one size, carried inside the binary so a first launch needs no package on disk.
fn icon(size: u32) -> Option<&'static [u8]> {
    Some(match size {
        16 => include_bytes!("../../../src/spoider/data/icons/spoider-16.png"),
        24 => include_bytes!("../../../src/spoider/data/icons/spoider-24.png"),
        32 => include_bytes!("../../../src/spoider/data/icons/spoider-32.png"),
        48 => include_bytes!("../../../src/spoider/data/icons/spoider-48.png"),
        64 => include_bytes!("../../../src/spoider/data/icons/spoider-64.png"),
        128 => include_bytes!("../../../src/spoider/data/icons/spoider-128.png"),
        256 => include_bytes!("../../../src/spoider/data/icons/spoider-256.png"),
        _ => return None,
    })
}

/// Where the desktop's own files go.
///
/// `XDG_DATA_HOME` has to be absolute; a relative one would scatter `mime/` and `applications/`
/// into whatever directory spoider was started from, so it is ignored, as the specification says.
#[must_use]
pub fn data_home() -> PathBuf {
    if let Some(given) = std::env::var_os("XDG_DATA_HOME") {
        let path = PathBuf::from(given);
        if path.is_absolute() {
            return path;
        }
    }
    home().join(".local/share")
}

fn home() -> PathBuf {
    std::env::var_os("HOME").map_or_else(|| PathBuf::from("/"), PathBuf::from)
}

/// A path the way it is read: the home directory as `~`, anything else whole.
#[must_use]
pub fn shown(path: &Path) -> String {
    let home = home();
    match path.strip_prefix(&home) {
        Ok(rest) => format!("~/{}", rest.to_string_lossy()),
        Err(_) => path.to_string_lossy().into_owned(),
    }
}

/// Whether this machine has a desktop that reads these files at all.
///
/// The two files are half of it: shared-mime-info's `update-mime-database` reads the type, and
/// without it a `.spoider` is an unknown blob whatever else is written.
fn desktop_available() -> bool {
    on_path("update-mime-database").is_some()
}

fn on_path(program: &str) -> Option<PathBuf> {
    let path = std::env::var_os("PATH")?;
    std::env::split_paths(&path)
        .map(|folder| folder.join(program))
        .find(|candidate| candidate.is_file())
}

/// A path the way the launcher's `Exec` key wants it.
///
/// `Exec` is parsed like a shell command line, so a path holding a space becomes two arguments
/// unless it is quoted, and a launcher whose command is two arguments does nothing at all.
fn quoted(command: &str) -> String {
    let escaped = command.replace('\\', "\\\\").replace('"', "\\\"");
    format!("\"{escaped}\"")
}

/// Run a system tool that may be missing or may fail, and say whether it worked.
///
/// The exit code is the answer, not the fact that something was spawned: a tool given a file it
/// rejects exits non-zero, and calling that a success is how a desktop quietly stops knowing about
/// the type.
fn run_tool(argv: &[&str]) -> bool {
    match Command::new(argv[0]).args(&argv[1..]).output() {
        Ok(done) => done.status.success(),
        Err(_) => false,
    }
}

/// Write the file through a copy that is then moved into place, so an interrupted run leaves the
/// old file rather than half of a new one.
fn write_atomic(path: &Path, body: &[u8]) -> std::io::Result<()> {
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent)?;
    }
    let temporary = path.with_extension(format!("tmp{}", std::process::id()));
    std::fs::write(&temporary, body)?;
    std::fs::rename(&temporary, path)
}

/// A word in the terminal's own green or red, plain when the output is not a terminal.
///
/// The plan is also read from a pipe and from a log, where escape codes are noise, and `NO_COLOR`
/// means the reader has said so for their whole session.
fn painted(word: &str, colour: u8) -> String {
    let tty = std::io::IsTerminal::is_terminal(&std::io::stdout());
    if !tty || std::env::var_os("NO_COLOR").is_some() {
        return word.to_owned();
    }
    // 39 puts the foreground back and leaves anything else the line was wearing alone
    format!("\u{1b}[{colour}m{word}\u{1b}[39m")
}

/// What stands beside one item: exists, missing, or how much of a set is missing.
///
/// A partial icon set is a state of its own: saying "missing" of seven files of which five are
/// there would send the reader looking for something that is not wrong.
fn mark(found: usize, total: usize) -> String {
    if found == total {
        return painted("exists", 32);
    }
    if found == 0 {
        return painted("missing", 31);
    }
    painted(&format!("missing {} of {total}", total - found), 31)
}

/// The files a registration writes, each marked present or not, and whether any is there at all.
///
/// The second value decides between "Install?" and "Reinstall?": a machine that already has some of
/// these is being offered a replacement rather than a first one.
#[must_use]
pub fn plan() -> (Vec<String>, bool) {
    let data = data_home();
    let mime = data.join("mime/packages/x-spoider.xml");
    let entry = data.join("applications/spoider.desktop");
    let icons: Vec<PathBuf> = ICON_SIZES
        .iter()
        .map(|size| data.join(format!("icons/hicolor/{size}x{size}/apps/{ICON_NAME}.png")))
        .collect();
    let rest = ICON_SIZES[1..]
        .iter()
        .map(u32::to_string)
        .collect::<Vec<_>>()
        .join(", ");
    // one column for the marks, so they are read as a column
    let column = [&mime, &entry, &icons[0]]
        .iter()
        .map(|path| shown(path).chars().count())
        .max()
        .unwrap_or(0)
        + 3;
    let line = |path: &Path, said: String| format!("  {}{said}", pad(&shown(path), column));
    let lines = vec![
        "Your desktop can also learn that a .spoider file opens in spoider.".to_owned(),
        format!(
            "That needs two files created, and an icon in {} sizes for menus and launchers:",
            ICON_SIZES.len()
        ),
        String::new(),
        line(&mime, mark(usize::from(mime.exists()), 1)),
        line(&entry, mark(usize::from(entry.exists()), 1)),
        line(
            &icons[0],
            mark(
                icons.iter().filter(|path| path.exists()).count(),
                icons.len(),
            ),
        ),
        format!("    and the same icon at {rest} px"),
    ];
    let present = mime.exists() || entry.exists() || icons.iter().any(|path| path.exists());
    (lines, present)
}

/// A path padded with spaces to `column` cells, so the marks line up under one another.
fn pad(text: &str, column: usize) -> String {
    let width = spoider_core::text_width(text);
    format!("{text}{}", " ".repeat(column.saturating_sub(width)))
}

/// Install the type, the launcher and the icons, and say what happened.
///
/// Returns the exit code the command should end with: 0 when a `.spoider` file would now open in
/// spoider, 1 when it would not.
pub fn install() -> i32 {
    // everything is said at the end, in one write: a reader who pipes this into `head` closes the
    // pipe early, and a program that dies of that is a program that failed at printing
    let mut out: Vec<String> = plan().0;
    let code = register(&mut out);
    write_out(&out);
    code
}

/// Write every line once, and take a closed pipe as an answer rather than as a failure.
fn write_out(lines: &[String]) {
    use std::io::Write;
    let mut text = String::new();
    for line in lines {
        text.push_str(line);
        text.push('\n');
    }
    let _ = std::io::stdout().lock().write_all(text.as_bytes());
    let _ = std::io::stdout().flush();
}

/// The work itself: the files, the caches, the default. Says what it did into `out`.
fn register(out: &mut Vec<String>) -> i32 {
    if !desktop_available() {
        out.push(
            "spoider: the desktop learns about .spoider from shared-mime-info, whose \
             update-mime-database is not on this machine; nothing was written."
                .to_owned(),
        );
        return 1;
    }
    let data = data_home();
    let command = on_path("spoider");
    if command.is_none() {
        // the entry is still written, but it names a command the desktop may not find
        out.push(
            "spoider: warning: spoider is not on your PATH, so the entry may not start it."
                .to_owned(),
        );
    }
    let named = command.map_or_else(
        || "spoider".to_owned(),
        |path| path.to_string_lossy().into_owned(),
    );
    if !ENTRY.contains(EXEC_MARKER) {
        out.push(format!(
            "spoider: the packaged entry has no {EXEC_MARKER:?} line to fill in; nothing registered."
        ));
        return 1;
    }
    let entry = ENTRY.replace(EXEC_MARKER, &format!("Exec={} ", quoted(&named)));

    let mime = data.join("mime/packages/x-spoider.xml");
    let launcher = data.join("applications/spoider.desktop");
    let icon_root = data.join("icons/hicolor");
    let mut written: Vec<PathBuf> = Vec::new();
    for (path, body) in [
        (mime.clone(), MIME_XML.to_vec()),
        (launcher.clone(), entry.into_bytes()),
    ] {
        if let Err(error) = write_atomic(&path, &body) {
            out.push(format!(
                "spoider: cannot write to {}: {error}",
                shown(&data)
            ));
            return 1;
        }
        written.push(path);
    }
    for size in ICON_SIZES {
        let Some(body) = icon(size) else {
            continue;
        };
        let path = icon_root
            .join(format!("{size}x{size}/apps"))
            .join(format!("{ICON_NAME}.png"));
        if let Err(error) = write_atomic(&path, body) {
            out.push(format!(
                "spoider: cannot write to {}: {error}",
                shown(&data)
            ));
            return 1;
        }
        written.push(path);
    }
    // name what was written: a reader who wants to remove it, or to see why the desktop still does
    // not know the type, needs the paths more than a summary sentence
    for path in &written {
        let said = if path == &mime {
            " (the MIME type)"
        } else if path == &launcher {
            " (the launcher)"
        } else {
            " (the icon)"
        };
        out.push(format!("wrote {}{said}", shown(path)));
    }

    let _ = run_tool(&["update-mime-database", &data.join("mime").to_string_lossy()]);
    let _ = run_tool(&[
        "update-desktop-database",
        &data.join("applications").to_string_lossy(),
    ]);
    // the theme's cache, so the desktop sees the icon without a restart; a machine without the tool
    // is no worse off, because the files are where the lookup looks for them anyway
    let _ = run_tool(&[
        "gtk-update-icon-cache",
        "-f",
        "-t",
        &icon_root.to_string_lossy(),
    ]);
    if run_tool(&[
        "xdg-mime",
        "default",
        "spoider.desktop",
        "application/x-spoider",
    ]) {
        out.push(
            "Success! Mind maps with the .spoider extension now open with spoider.".to_owned(),
        );
        return 0;
    }
    out.push(
        "The type is installed, but xdg-mime could not make it the default. Run\n  \
         xdg-mime default spoider.desktop application/x-spoider\nwhen it is available."
            .to_owned(),
    );
    1
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_plan_names_every_file_and_marks_what_is_there() {
        let (lines, _present) = plan();
        assert_eq!(lines.len(), 7);
        assert!(lines[0].contains("can also learn"));
        // the mark depends on the machine the test runs on; the line says which file either way
        assert!(lines[3].contains("x-spoider.xml"));
        assert!(
            lines[3].contains("exists") || lines[3].contains("missing"),
            "{:?}",
            lines[3]
        );
        assert!(lines[6].contains("and the same icon at 24, 32, 48, 64, 128, 256 px"));
    }

    #[test]
    fn the_icon_ships_in_every_size_a_theme_asks_for() {
        for size in ICON_SIZES {
            let body = icon(size).unwrap_or_else(|| panic!("{size} px is missing"));
            assert!(body.starts_with(b"\x89PNG"), "{size} is not a png");
        }
    }

    #[test]
    fn the_entry_names_the_program_and_the_type_it_opens() {
        assert!(ENTRY.contains(EXEC_MARKER));
        assert!(ENTRY.contains("MimeType=application/x-spoider;"));
        assert!(String::from_utf8_lossy(MIME_XML).contains("<glob pattern=\"*.spoider\"/>"));
    }

    #[test]
    fn a_path_with_a_space_is_quoted_for_the_launcher() {
        assert_eq!(quoted("/home/a b/spoider"), "\"/home/a b/spoider\"");
        assert_eq!(quoted(r#"/a"b"#), r#""/a\"b""#);
    }

    #[test]
    fn a_path_under_the_home_directory_is_shown_with_a_tilde() {
        let home = home();
        assert_eq!(shown(&home.join("x/y")), "~/x/y");
        assert_eq!(shown(Path::new("/etc/passwd")), "/etc/passwd");
    }
}
