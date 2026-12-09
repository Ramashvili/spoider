# Where this port is deliberately not the old program

The corpus is the contract, and a difference here is a decision rather than a bug. Each entry says
what differs, what it costs, and why the new behaviour was chosen.

## Nothing, in geometry

All twenty-one corpus maps place every box on exactly the column and row the old implementation
places it, at every spacing and in every shape. That includes `joined`, a map whose text holds
`👨‍👩‍👧`: box widths are measured with a cluster-aware count in both programs, so a joined emoji is
two columns in both and the picture is identical.

## One width, where the old code had two

The old program measures a box's width with Rich's `cell_len`, which keeps a joined emoji together,
but measures a caret and a clip with its own `text_width`, which splits at the joiner: the same
family emoji is **2 columns** for the box and **6 columns** for the caret inside it. A caret placed
after such an emoji therefore sits four columns right of where the glyph ends.

This port has one count, used by boxes, carets, clipping and wrapping alike, so the caret agrees
with the box it is drawn in. Cost: nothing in the corpus changes, because no fixture's geometry
depends on the old caret arithmetic. The difference is visible only as a caret in a cell holding a
joined emoji, and it is the old behaviour that looks wrong.
