# spoider development

## README

### write about hot_reload in README

## fix bugs

### when wide glyphs are covered by another item (cross, widget, off the edge), the rest of the layout does not account for their width. Some line become off by that width difference.

### ❓ app opened from desktop launcher automatically saves files directly to home folder without saying it

- ❓ some minimal file manager-like function for those who launch it as an app from desktop launcher
- ❓ or just have the full path prefilled in save prompt
- ❌ or make it spawn systems file browser
  - does not fit a TUI app

## add features

### implement export options into UI

### export as characters

- rich
- ascii

### ability to have links in cell

- to files and even websites
- syntax same as in markdown
- this would open a new instance
  - ideally on kitty tab, or a new termianl window, or whatever else is needed
  - I do not want to make tabs in spoider when that function can be done by kitty or window manager

### make a way to import from other common mindmap formats

### ❓ allow to pipe svgs into other linux commands

- why not
- now it is mandatory to give a --output

### ❓ a different cell content types

- text (like now)
- table
  - similar to spreadsheet tables but simple
- ❓ mermaid graphs

## improve UI

## security

### 📌 do a brief audit and sanity checks after major changes

## performance

## behavior improvements

## to test

## tangential

# Cut stack

- ✅ say .desktop and xdg gets created
- ✅ config
  - write into config which version of spoider created it
    - this would be useful if later there is a migration of configs after update
- ✅ some vertical lines connecting cells draw over cell's text, while in pyramid or bush, when spacing is -3, -4, or -5
- ✅ cell that is taller than cousins may cover their connecting lines due to smart stacking. Lines shall be respected and never drawn over by another cell. This happens in pyramid and bush
- ⚠️ make prompt with path pre-fill the whole path always
- ✅ make marks render in the middle of the cell height. Whole cell content should get offset together, not only first line like it is now
- ✅ remove layout name item from top right corner of the screen
- ✅ copy cell text with alt+6 should notify that cell text waas copied and where
- ✅ notification relocate down
  - do not start with capital letters
- ✅ cell editor
  - ✅ unify code of prompt field inside the app. ^O and similar fields should have basic navigation and fuctions like text editor - that which we already made for cells. Example: ctrl+left jump a word to the left; home and end keys etc.
  - ✅ consider characters like , . / \ ' " ` : ; ? ! # and other special ones when jumping words with ctrl+left etc.
    - ✅ all these are also considered when deleting with alt+backspace
  - ✅ make undo in cells revert the whole words sequence of character deletions instead of returning each character one by one - like other text editors
  - ✅ make justify respect paragraphs
    - \n \n
      - many new lines will shrink into two \n
- ✅ set_mark prompt and save prompt does not allow paste from clipboard
- ✅ infinite notifications overwritten
- ⌛ check if some code that handles rendering is not doing wild calculations that would eat cpu unnecesarily - for example when pane moves and is re-rendered
  - textual rerenders things, but improvemments were made
- ✅ try rewriting all rendering from scratch and better
- ❌ try it with caret as a standalone widget to see if we get improved performance
  - having screen redrawn by line ended up being the best solution
- ✅ lifo view does not render beyond edge when lifo stack page reaches maxximum width
  - allow shifting of view - same as main pane
- ✅ footer needs to be at the bottom of the screen when we are in ?help
- ✅ allow for navigation in lifo with pgdown, pgup etc. like we have with the main pane
- ✅ also allow for navigation with arrows which is possitional, like we have on main pane, and not strictly hierarchical
  - difference is that items the do not have a main node, however the logic is similar
- ✅ cell streches by one when opened
- ✅ change: esc in cell ought to save it like enter, because if user wants to revert, he can ctrl+z
- ✅ redo should be in the footer
  - after undo
- ✅ copy text should be in footer
  - give info about what happened via a notification (green): Cell text copied
  - 💡 this creates problem when pasting on top of a cell will want to paste from stack, not coppied text - logical, but maybe unintuitive - but it is okay.
- ✅ when selecting multiple sibligs, selection should be totaly reversed, except the one on which cursor lays now - that one has only walls reversed like it is now. In that case we can get rid of the underline.
- ✅ make default redo a ctrl+r
- ✅ invalid combination of keys for chord should anounce config error
  - such as e+r; r+alt, ctrl+alt+r
- ✅ shift select should work in prompts
  - this shows in footer as hint
- ✅ redo should work in prompts like undo does
- ✅ show editor modes in debug. This reffers to places where user's cursor can be
  - cell edit
  - in prompt
  - in stack
  - main pane
  - help page
  - whichever other mode there is
- ✅ regarding ctrl+f find:
  - ✅ when find is not desired anymore, esc key should cancel it, thus highlighted items unhighlight
  - ✅ after find prompt is confirmed with enter, find counter stays until we escape from this mode. Find counter is highligted always (yellow color - same as cut stack when we are in it)
  - ✅ for that duration find alt+b Previous and alt+f Next apears in the footer
- ✅ footer could be 2 lines tall, if items do not fit on one line
  - those two line stay equaly long, and do dnot reach over the bottom right special items of the footer (debug, config, help)
- ❌ minimalistic file manager for opening files
  - this is bloat
- ❌ binds stop working when caps lock is on
  - we keep this. it is like vim. Turn you caps off dude
  - ❌ caps lock should be ignored when user is not writing
- ✅ shift+w binds do not work. shift+alt+w still does
- ✅ allow shift+arrow to sellect also cousins
- ✅ add third level headings for markdown exports
- ✅ during mermaid export, lets ignore newlines in cells, unless there are two or more in succession - in that case turn successive new lines into two new lines
- ✅ CLI
  - --version
  - ability to stdout an exported map instead of -o
- ✅ when a cell is longer than the entire width of pane, the cursor is not followed by the view
  - it is more broken in lifo
  - less broken in main pane
- ✅ after undo in lifo stack view, focus returns on first (top) cell
  - it should stay on (or near) the one which was undone
  - ✅ undo and redo and delete should also behave reasonably
- ✅ when I open a cell and click enter again to save it, it couts as an action for undo, even though nothing has changed in the cell.
  - An action that leaves the thing identical should not count as a step for undo/redo
- ✅ whole map undo history should respect MAX_UNDO
- ✅ view of lifo stack is one line too low. Top cell always gets clipped when lifo opens
- ❌ test conversion of svg to pdf with rsvg-convert
  - it is bad
- ✅ make it so that when in `cut stac - find' mode firs esc leaves find and second leaves cut stack view
- ✅ have total cell count highlighted yellow (like stack count is) when we are on the main pane
  - keep it up even if we are in find mode -> find will then be a third item on the top bar
  - make it say "$number cells" - it is not total (lifo not included)
- ✅ --palette coloured can be misspelled as colored (american)
  - make both work (american is left as a silent alias)
- ✅ when saving file make it so that we check if the file has been altered in the meantime (since we saved last time or since it was opened). If yes, say it and demand additional confirmation before file gets overwritten. This will work line nano editor does it.
  - also check the same when autosave tries to do it
    - in that case there should be anouncement that the autosave failed: file has been altered by another instance; then we demand that user saves it manually before closing app
- ✅ when undo puts cell into stack, cursor follows it but stack is closed. That makes the cursor disapear from the POV if the user and creates a situation where he is stuck. The bug seems to ocure only sometimes. Perhaps only when undo is done twice in a row - not sure.
  - desired state: whe undo or redo puts something in the stack, we do not want to follow it. It cases when we want to follow it, the lifo stack must open
- ✅ Keep history of each cell edit saved after we leave the cell
  - we would have to keep track of how that relates to the global history and ditch it, if we undo from the overview
  - the logic of this needs to be thought through. This is how I imagine it:
    - each cell's history is kept in memory even after we leave the cell
    - undoing a cell change from the global history reverts all coresponting steps from the cell's history. That can be a big chunk. Redo does the same in the oposite direction
    - so the result will be the global undo makes larger steps, while the cell's individual undo goes by smaller steps
- ✅ make a protocol for making reproducible *-pyc.pyz archive which will the be signed by me manually
- ❌ chage mindmap data format to YAML or something better, to improve readablility and maybe reduce file size. JSON seems bad for both.
  - no need, it works just fine
- ✅ improve undo algorithm - keeping whole maps as a backup for each step is bad
  - ✅ either compress
    - we chose this for simplicity history of a big map with 200 changes takes about 1MB
  - ❌ or implement diff hunks
    - 💡 hunks by key ID
      - better
      - still a possibility
      - this would be more efficient but requires new code
    - ❌ hunks by line
      - "Doable, but it is a second representation of the document that must never drift."
      - worse in some cases
- ❌ serve a textual-web version for testing
  - seems too complicated
  - run on server with textual-serve
  - or ship whole app into browser which would need to be compiled with textual-wasm
- ✅ when I select multiple cells with cousins among them (not only siblings), program crashes. Fix bug
- ✅ correct esc and enter items in footer bar in cell edit mode
- ✅ rename `debug` widget to `info`
- ✅ fix: info widget not updating after save
- ✅ highlight cell better when in it
  - current state: cell which we are editing will get its leftmost cell wall reversed
    - not the most beautiful
  - ❓ the problem is that sometimes it is not obvious that we are inside a cell because the caret, which is small, is the only indicator - easily missed
    - 💡 maybe solved with blinking cursor?
- ✅ make a better icon for installed spoider app
- ✅ allow up to 80 width of lifo stack when termianl is narrow
- ✅ improve algo for drawing cells
- ✅ add vertical layout
  - rule: children are always bellow and a little to the right from their parent
  - this will end up looking like a output of `tree` command
- ❌ show a little bit of LIFO stack even when we are not in it
  - only when there is enough space on the screen
  - maximum characters = about 30
  - gray color only
  - option to turn that off in conf
- ✅ editing cells in stack no longer resizes cell. Fix it
- ✅ resolve dependabot's pull requestd to allow new version of textual
  - we go up to 8.2.4, but not higher as dependabot wanted - ansi-themes changed which would require rewriting a little bit
    - no consequences
  - we stay bellow textual 8.2.4, all is noted
- ✅ fix situation where user is left on a pane without cursor
- ✅ anounce that there is nothing to paste when inside a cell when that is the case
- ✅ add config migration after changes to config rules
- ✅ better --install-desktop prompts
- ✅ fix bug where .conf is not crated
- ✅ split action keys into 2 main sections. Input mode and Command mode
  - remove vim section from conf. Too much clutter
- ✅ add hot reload option. Editor monitors the file and reloads changes on the fly.
  - It implies autosave.
  - two editor instances will stay synchronised
    - each can claim a cell and that becomes locked untill editing is finished
  - this is potentially useful if I want to allow clanker to write into my file while I have it opened
- ✅ check if we are rendering svgs in such a way, that text of some lines gets centered on the cell - it should not. There seems do be a discrepancy. We want the text aligned to the left of a cell - fill the rest with empty spaces if necessary. Glyph grid shall reflect the original
  - this is only aparent in some svg viewers
  - the issue was cause by viewers aligning blocks of texts weirdly. Some were dropping multiple spaces in a row.
  - fixed by type setting each character to exact location at the cost of larger file size - about 1.55x
    - otherwise check that coresponds to the table in README. Check for general consistency across our documents and places in the app.
      - the README can have some groups of actions abstracted, such as `Shift+arrows` to sellect multiple cells
- ✅ help page displays badly on a narrow terminal window
  - each item must have its own line
  - make the keys in there colored exactly like the keys in footer
  - secondary and subsequent binds will be show in brackets `()` - the brackest themselves will not have a color
    - for example: `  ?  (F1)     open this help`
  - change S- to Sh- for shift binds throughout the application
  - explain there at the paragraph before that '^' stands for Ctrl and that 'M-' means meta, which is Alt or Cmd depending on your keyboard. 'Sh-' is shift
    - is it true that some terminal may struggle with shoft chords or 3-key chords? Or other weird chords? we shoul put short mention of it, if YES
  - bound key in the left column must never disapear. It must have enough space to show all keys bount to that action
  - action description must wrap into a block. If that block would become narrower than 25 characters, then we can make it continue on the edge of the view, with the ability to scroll the view to the right
  - change this `cancel: leave the cell without the change` to `cancel: discard current cell edit and leave the cell`
  - change placement of info in the help table: it should be together with confing and help. It is not arangement
- ❌ Recomendation: specifying font embeds it in svg. Else there is a risk that it will not be drawn nicely
  - ❌ maybe make it so that user must specify font? because not specifying makes it look ugly
  - ❌ in README and as a Warning when font not specified with a command
  - ✅ we now ship a DejaVu-mono with the app. Missing --font will select DejaVu as default
- ❌ allow to export svg with transparent background
  - bloat. Rare usecase can go delete background manually
- ✅ bring back mouse support
  - autoscroll
    - true/false
  - panning
  - selecting
  - double clilck
  - text select
  - dragging
  - tabs
  - scrollbar
  - buttons
- ✅ make info widget take into account new items and make it show sub-states (find, multi-select)
- ✅ make better gray cross when scrolling with middle mouse
  - make middle character full gray
