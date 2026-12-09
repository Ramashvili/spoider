# Where this port is deliberately not the old program

The corpus is the contract, and a difference here is a decision rather than a bug. Each entry says
what differs, what it costs, and why the new behaviour was chosen.

## A joined emoji is one glyph

`👨👩👧` (three people, two zero-width joiners) is **six columns** in the Python implementation and
**two** here.

The old `clusters()` groups a character with the ones after it only when that character is
zero-width, and a joiner is not always read that way, so the sequence splits into three glyphs of
two columns each and the box around a cell wearing it is four columns wider than the mark it holds.
The new rule lets a joiner adopt what follows it: one cluster, one glyph, two columns.

Cost: one cell in `tests/corpus/maps/marks.spoider` lays out four columns narrower, and the
geometry golden for that fixture is expected to differ there. Nothing else in the corpus changes:
1,529 distinct cell texts and the other nine marks measure identically.
