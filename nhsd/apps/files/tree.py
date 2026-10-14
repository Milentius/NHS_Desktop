"""The navigation tree (§11 P4: Tree navigation, populated by hand).

Textual 8.2.8 `Tree` has **no lazy-node API** — `set_loading()` is a spinner, and there is no
`add_children`/`Node.lazy` (§8 says so explicitly, and §0's P4 addendum records what was measured).
Its own `DirectoryTree` gets around this by queueing a load per expansion, but it also `stat()`s every
entry *on the event loop* while deciding whether a child may expand, and it lists a directory without a
cap. Neither is acceptable for a 100,000-entry folder on the machine this desktop runs on, so this tree
is built on plain `Tree` and does the population itself:

* one bounded `FileService.list_directory` per node, **in a worker thread** (§8);
* only that node's children, only when the user expands it;
* directories only — the table beside it already lists everything else, and a tree of files is a second
  way to run out of rows.

Two 8.2.8 traps are handled here rather than discovered later:

* `Tree.process_label` runs a `str` label through `Text.from_markup`, so a file named `[b]notes` would
  be displayed as `notes` — the name on screen would simply be the wrong name. Labels are therefore
  built as `Text` and never re-parsed (§9: a filename is data);
* a load that finishes after the user has navigated away must not touch the DOM. Every worker carries
  the *generation* it started in and drops its result when that no longer matches.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Optional, Union

from rich.text import Text
from textual.widgets import Tree

from nhsd.services.files import EntryKind, FileService
from nhsd.util.i18n import _
from nhsd.util.text import safe_name

EMPTY_LABEL = _("(no sub-folders)")


class PathTree(Tree[Path]):
    """A directory tree that reads the disk only where the user has asked to look."""

    def __init__(
        self,
        service: FileService,
        path: Union[Path, str],
        *,
        include_hidden: bool = False,
        id: Optional[str] = "files-tree",
    ) -> None:
        start = Path(str(path))
        super().__init__(safe_name(start.name) or "/", data=start, id=id)
        self._service = service
        self.include_hidden = include_hidden
        #: Bumped by `set_root`: a worker whose generation is stale has lost its audience (§8).
        self.generation = 0
        self.loads = 0
        self.nodes = 0
        self._loading: set[int] = set()
        self._loaded: set[int] = set()
        self._torn_down = False

    def on_mount(self) -> None:
        # The root's own children are the first thing worth seeing; every other node waits for a key.
        self._start_load(self.root)

    def on_unmount(self) -> None:
        """Same trap as the view: `is_mounted` can still be True while the tree is being torn down.

        A directory read that lands after that must not add nodes to a tree nobody is looking at (§8).
        """
        self._torn_down = True

    def _can_write(self) -> bool:
        return self.is_mounted and not self._torn_down

    # -- public surface ------------------------------------------------------------

    @property
    def path(self) -> Path:
        return Path(str(self.root.data or "."))

    def set_root(self, path: Union[Path, str], *, include_hidden: Optional[bool] = None) -> None:
        """Re-root the tree at `path`, abandoning whatever was loaded before."""
        resolved = Path(str(path))
        if include_hidden is not None:
            self.include_hidden = include_hidden
        self.generation += 1
        self._loading.clear()
        self._loaded.clear()
        self.reset(self._root_label(resolved), data=resolved)
        self._start_load(self.root)

    def reload(self) -> None:
        """Re-read the nodes that are already open (§11 P4: refresh by keyboard)."""
        open_nodes = [node for node in self.walk_children() if node.is_expanded and node.data]
        self._loaded.difference_update({id(node) for node in open_nodes})
        for node in open_nodes or [self.root]:
            self._start_load(node)

    # -- labels ---------------------------------------------------------------------

    def process_label(self, label: Union[str, Text]) -> Text:
        """Treat every label as literal text. Never `Text.from_markup` (§9)."""
        text = label if isinstance(label, Text) else Text(safe_name(str(label)))
        return text.split()[0]

    def _root_label(self, path: Path) -> Text:
        return Text(self._service.display_path(path))

    # -- loading ---------------------------------------------------------------------

    def _start_load(self, node) -> None:
        if node.data is None or id(node) in self._loading or id(node) in self._loaded:
            return
        self._loading.add(id(node))
        self.run_worker(self._load(node, self.generation), group="files-tree")

    async def _load(self, node, generation: int) -> None:
        path = node.data
        assert path is not None
        listing = await asyncio.to_thread(
            self._service.list_directory, path, include_hidden=self.include_hidden
        )
        self._loading.discard(id(node))
        if generation != self.generation or not self._can_write():
            return  # §8: the answer arrived for a tree that has already moved on
        self._populate(node, path, listing.entries)

    def _populate(self, node, path: Path, entries) -> None:
        node.remove_children()
        directories = [entry for entry in entries if entry.kind is EntryKind.DIRECTORY]
        for entry in directories:
            node.add(safe_name(entry.name), data=path / entry.name, allow_expand=True)
        if not directories:
            node.add_leaf(EMPTY_LABEL, data=None)
        self._loaded.add(id(node))
        self.loads += 1
        self.nodes += len(directories)

    # -- 8.2.8 message plumbing --------------------------------------------------------

    def on_tree_node_expanded(self, event) -> None:
        """The only place a subdirectory is ever read (§11 P4: expand == load, nothing else)."""
        self._start_load(event.node)
