"""What a buffer that follows its file does, driven a tick at a time.

The timer's tick is `_watch_disk`, so these call it directly: the poll is a second long in the app
and a test cannot wait for it without making the suite slow and flaky.
"""

from __future__ import annotations

import json
from pathlib import Path

from spoider.app import SpoiderApp
from spoider.drawers import NoticeBar
from spoider.model import MindMap, Node


def map_on_disk(path: Path, *names: str) -> MindMap:
    mm = MindMap(Node("root"))
    for name in names:
        mm.add_child(mm.root.id, name)
    mm.save(path)
    return mm


def another_instance(path: Path, change) -> None:
    """A second editor: it reads the file, changes it, writes it back."""
    mm = MindMap.load(path)
    change(mm)
    mm.save(path)


def hot_config(tmp_path: Path, **lines: str) -> Path:
    config = tmp_path / "spoider.conf"
    config.write_text("".join(f"{name} = {value}\n" for name, value in lines.items()))
    return config


def notice(app: SpoiderApp) -> str:
    band = app.query_one(NoticeBar).render()
    return band.plain if hasattr(band, "plain") else str(band)


async def test_a_clean_buffer_takes_the_file_as_another_instance_writes_it(tmp_path: Path):
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha", "beta")
    cell = mm.root.children[0].id
    app = SpoiderApp(path, demo=False, config_path=hot_config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        another_instance(path, lambda other: setattr(other.find(cell), "text", "from the file"))
        app._watch_disk()
        await pilot.pause()

        assert app.mm.find(cell).text == "from the file"
        assert app.dirty is False, "the buffer is in step with the file"
        assert "reloaded" in notice(app)


async def test_a_dirty_buffer_merges_and_the_file_takes_the_merge(tmp_path: Path):
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha", "beta")
    mine, theirs = (child.id for child in mm.root.children)
    app = SpoiderApp(path, demo=False, config_path=hot_config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        app.mm.find(mine).text = "from me"
        app.dirty = True

        another_instance(path, lambda other: setattr(other.find(theirs), "text", "from the file"))
        app._watch_disk()
        await pilot.pause()

        assert app.mm.find(mine).text == "from me", "our work stayed"
        assert app.mm.find(theirs).text == "from the file", "and the file's came in"
        assert app.dirty is False, "the merged document went back to the file"
        on_disk = MindMap.load(path)
        assert on_disk.find(mine).text == "from me"
        assert on_disk.find(theirs).text == "from the file"


async def test_a_cell_both_sides_changed_keeps_ours_and_says_so(tmp_path: Path):
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha")
    cell = mm.root.children[0].id
    app = SpoiderApp(path, demo=False, config_path=hot_config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(140, 30)) as pilot:
        await pilot.pause()
        # a dirty buffer whose write has not landed yet, which is the only window in which both
        # sides can have changed one cell
        app.mm.find(cell).text = "mine"
        app.dirty = True

        another_instance(path, lambda other: setattr(other.find(cell), "text", "theirs"))
        app._watch_disk()
        await pilot.pause()

        assert app.mm.find(cell).text == "mine"
        assert "kept yours" in notice(app)
        assert MindMap.load(path).find(cell).text == "mine", "and the file agrees afterwards"


async def test_the_cell_the_file_deleted_takes_the_cursor_up_to_its_parent(tmp_path: Path):
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha", "beta")
    branch = mm.add_child(mm.root.children[0].id, "inside")
    mm.save(path)
    app = SpoiderApp(path, demo=False, config_path=hot_config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        app.select(branch.id)

        def remove(other: MindMap) -> None:
            parent = other.parent(branch.id)
            parent.children.remove(other.find(branch.id))

        another_instance(path, remove)
        app._watch_disk()
        await pilot.pause()

        assert app.selected == mm.root.children[0].id, "the cursor climbed to the parent"


async def test_following_the_file_is_one_undo_step(tmp_path: Path):
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha", "beta")
    cell = mm.root.children[0].id
    app = SpoiderApp(path, demo=False, config_path=hot_config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        app.mm.find(cell).text = "mine"
        app._mark_dirty()

        another_instance(path, lambda other: setattr(other.find(mm.root.children[1].id), "text", "theirs"))
        app._watch_disk()
        await pilot.pause()
        assert app.mm.find(cell).text == "mine"

        app.action_undo()
        await pilot.pause()

        assert app.mm.find(cell).text == "mine"
        assert app.mm.find(mm.root.children[1].id).text == "beta", (
            "undo puts back the buffer as it stood before the file was followed"
        )


async def test_nothing_is_adopted_while_a_cell_is_being_typed_into(tmp_path: Path):
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha", "beta")
    cell = mm.root.children[0].id
    app = SpoiderApp(path, demo=False, config_path=hot_config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        app.select(cell)
        app.action_edit()
        await pilot.pause()
        assert app.editing

        another_instance(path, lambda other: setattr(other.find(cell), "text", "from the file"))
        app._watch_disk()
        await pilot.pause()

        assert app.mm.find(cell).preview == "alpha", "the caret keeps its own text"

        app.finish_edit(commit=True)
        await pilot.pause()
        app._watch_disk()
        await pilot.pause()
        assert app.mm.find(cell).text == "from the file", "and the change lands once the edit is over"


async def test_the_setting_can_be_turned_on_while_the_app_runs(tmp_path: Path):
    """The watch is always there, because a config can be edited and reloaded while the app runs: a
    timer created only for a setting that was on at the start would miss the change."""
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha")
    cell = mm.root.children[0].id
    config = tmp_path / "spoider.conf"
    config.write_text("hot_reload = false\n")
    app = SpoiderApp(path, demo=False, config_path=config)
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        assert app._watcher is not None, "the watch exists whatever the setting says"
        another_instance(path, lambda other: setattr(other.find(cell), "text", "from the file"))
        app._watch_disk()
        await pilot.pause()
        assert app.mm.find(cell).text == "alpha", "and does nothing while the setting is off"

        app.config.hot_reload = True
        app._watch_disk()
        await pilot.pause()
        assert app.mm.find(cell).text == "from the file", "turning it on is enough"


async def test_the_map_keeps_up_while_the_help_is_on_screen(tmp_path: Path):
    """Help draws its own rows and holds no text, so a reader reading it wants the map behind it to
    keep up. A prompt does hold text, and that is the line the watch draws."""
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha")
    cell = mm.root.children[0].id
    app = SpoiderApp(path, demo=False, config_path=hot_config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        await pilot.press("?")
        await pilot.pause()
        assert app.mode == "help"

        another_instance(path, lambda other: setattr(other.find(cell), "text", "from the file"))
        app._watch_disk()
        await pilot.pause()

        assert app.mm.find(cell).text == "from the file"


async def test_a_prompt_on_screen_holds_the_watch_off(tmp_path: Path):
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha")
    cell = mm.root.children[0].id
    app = SpoiderApp(path, demo=False, config_path=hot_config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+f")   # the search prompt
        await pilot.pause()
        assert app.mode == "search"

        another_instance(path, lambda other: setattr(other.find(cell), "text", "from the file"))
        app._watch_disk()
        await pilot.pause()

        assert app.mm.find(cell).text == "alpha", "the line in the prompt stays"

        await pilot.press("escape")
        await pilot.pause()
        app._watch_disk()
        await pilot.pause()
        assert app.mm.find(cell).text == "from the file", "and it lands once the prompt is gone"


async def test_following_the_file_turns_autosave_on(tmp_path: Path):
    """A buffer that takes the file's changes and keeps its own is the fork this prevents."""
    path = tmp_path / "map.spoider"
    map_on_disk(path, "alpha")
    app = SpoiderApp(path, demo=False, config_path=hot_config(tmp_path, hot_reload="true"))
    async with app.run_test():
        assert app.autosave


async def test_a_save_after_the_file_moved_merges_instead_of_asking(tmp_path: Path):
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha", "beta")
    cell = mm.root.children[1].id
    app = SpoiderApp(path, demo=False, config_path=hot_config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        app.mm.find(mm.root.children[0].id).text = "mine"
        app.dirty = True
        another_instance(path, lambda other: setattr(other.find(cell), "text", "theirs"))

        await pilot.press("ctrl+s")
        await pilot.pause()

        assert app.mode == "keys", "no question was asked"
        assert MindMap.load(path).find(cell).text == "theirs"
        assert json.loads(path.read_text())["version"] == 1


async def test_nothing_is_adopted_when_the_file_is_not_a_map(tmp_path: Path):
    path = tmp_path / "map.spoider"
    map_on_disk(path, "alpha")
    app = SpoiderApp(path, demo=False, config_path=hot_config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        path.write_text('{"root": ')
        app._watch_disk()
        await pilot.pause()

        assert [child.text for child in app.mm.root.children] == ["alpha"], "the buffer is untouched"


def test_the_watch_looks_four_times_a_second():
    """A look is a stat unless the timestamps moved, so the rate is about how quickly a change
    shows, not about how much work each look does."""
    from spoider.app import HOT_RELOAD_SECONDS

    assert HOT_RELOAD_SECONDS == 0.25


async def test_a_cell_made_in_the_map_is_in_the_file_at_once(tmp_path: Path):
    """A cell exists as soon as it is made. The panel always said so, because writing the stack back
    went through `_mark_dirty`; the map branch only redrew itself, so the new cell reached the file
    when the visit ended, or never when nothing was typed."""
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha")
    app = SpoiderApp(path, demo=False, config_path=hot_config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(110, 26)) as pilot:
        await pilot.pause()
        assert len(json.loads(path.read_text())["root"]["children"]) == 1

        app.select(mm.root.children[0].id)
        await pilot.press("enter")   # add sibling, opened for typing
        await pilot.pause()

        assert app.editing
        on_disk = json.loads(path.read_text())["root"]["children"]
        assert len(on_disk) == 2, "the new cell is in the file before a letter is typed"
        assert on_disk[1]["text"] == ""
