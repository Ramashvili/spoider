//! Print every codepoint's terminal width, one per line, so another implementation can be
//! compared against it. Hand-run, never shipped.

use unicode_width::UnicodeWidthChar;

fn main() {
    let mut out = String::with_capacity(8 * 0x11_0000);
    for code in 0..=0x10_FFFF_u32 {
        let Some(ch) = char::from_u32(code) else {
            continue;
        };
        let width = ch.width().unwrap_or(0);
        out.push_str(&format!("{code} {width}\n"));
    }
    print!("{out}");
}
