"""Lazy ``QAbstractItemModel`` over a model's group/entity tree.

Groups (Nodes, Materials, ...) appear as soon as a model is set; their
entities materialise only when a group is first expanded, so a model with
hundreds of thousands of elements costs nothing until it is browsed.  That is
why the tree is a ``QTreeView`` + custom model rather than a ``QTreeWidget``
(``docs/gui_roadmap.md`` design rule 6).

Indices carry an **integer node id**, resolved through :attr:`_nodes` and read
back with ``QModelIndex.internalId()``.  They deliberately do *not* use
``internalPointer()``: PySide6 6.11 segfaults there for an index built from an
integer (it resolves the integer as an address), and hands back a
half-constructed instance for an arbitrary object.
"""

from typing import Any, Optional

from qtpy.QtCore import QAbstractItemModel, QModelIndex, Qt, Signal
from qtpy.QtWidgets import QWidget

from .model_index import TreeGroup, build_groups

# A module-level null index: the Qt-idiomatic default argument, without calling
# QModelIndex() in a signature (ruff B008).
_ROOT = QModelIndex()


#: Group keys that expose a visibility checkbox in the tree, mirrored from the
#: display toggles by the MainWindow.  Other groups are inspection-only.
_VISIBILITY_GROUP_KEYS = frozenset(
    {"nodes", "frame_elements", "area_elements", "links", "springs", "restraints"}
)


class ModelTreeModel(QAbstractItemModel):
    """Hierarchical, lazily-populated view of a ``SAPModelData`` / ``MeshModel``.

    Args:
        model: Optional model to populate from (``None`` gives an empty tree).
        parent: Optional Qt parent object.
    """

    #: Emitted when a user toggles a group's visibility checkbox:
    #: ``(group_key, checked)``.  :meth:`set_group_checked` does **not** emit it.
    visibilityToggled = Signal(str, bool)

    def __init__(self, model: Optional[Any] = None, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._groups: list = []
        self._group_ids: list = []
        self._children: dict = {}
        self._view_children: dict = {}
        self._nodes: dict = {}
        self._group_checked: dict[str, bool] = {}
        self._next_id = 0
        self.set_model(model)

    # ── Population ──────────────────────────────────────────────────

    def set_model(
        self,
        store: Optional[Any],
        views: Optional[list] = None,
        selections: Optional[dict] = None,
    ) -> None:
        """Rebuild the tree for *store*; ``None`` empties it.

        Args:
            store: A :class:`~fea_toolkit.io.model_store.ModelStore` supplying the
                model collections.
            views: Registered views, shown as the **DataViews** group (key
                ``"views"``) at the top.
            selections: Named selections, shown as a **Selections** group.
        """
        self.beginResetModel()
        self._groups = build_groups(store, views, selections=selections)
        self._group_ids = []
        self._children = {}
        self._view_children = {}
        self._nodes = {}
        self._next_id = 0
        for group in self._groups:
            self._nodes[self._next_id] = group
            self._group_ids.append(self._next_id)
            self._next_id += 1
        self.endResetModel()

    # ── QAbstractItemModel ──────────────────────────────────────────

    def columnCount(self, parent: QModelIndex = _ROOT) -> int:
        return 2

    def rowCount(self, parent: QModelIndex = _ROOT) -> int:
        if not parent.isValid():
            return len(self._groups)
        node = self._nodes.get(parent.internalId())
        if isinstance(node, TreeGroup):
            return len(self._children.get(node.key, ()))
        if isinstance(node, tuple) and len(node) == 2:
            # A top-level row (a bundle-parent view) reports its nested children.
            return len(self._view_children.get(parent.internalId(), ()))
        return 0

    def hasChildren(self, parent: QModelIndex = _ROOT) -> bool:
        """A group always reports children, so its expander appears before
        ``fetchMore`` has materialised any rows (``rowCount`` is 0 until then).

        A top-level *view* row reports children only when it is a bundle parent:
        its group declares ``child_items`` and they yield for this entity."""
        if not parent.isValid():
            return bool(self._groups)
        if parent.column() != 0:
            return False
        node = self._nodes.get(parent.internalId())
        if isinstance(node, TreeGroup):
            return True
        if isinstance(node, tuple) and len(node) == 2:
            group = self._group_for_row(node[0])
            if group is None or group.child_items is None:
                return False
            entity = self._entity_of(node)
            return entity is not None and bool(group.child_items(entity))
        return False

    def index(
        self,
        row: int,
        column: int,
        parent: QModelIndex = _ROOT,
    ) -> QModelIndex:
        if row < 0 or column < 0 or column >= self.columnCount():
            return _ROOT
        if not parent.isValid():
            if row >= len(self._groups):
                return _ROOT
            return self.createIndex(row, column, self._group_ids[row])
        node = self._nodes.get(parent.internalId())
        if isinstance(node, TreeGroup):
            rows = self._children.get(node.key, ())
            if row >= len(rows):
                return _ROOT
            return self.createIndex(row, column, rows[row][2])
        if isinstance(node, tuple) and len(node) == 2:
            rows = self._view_children.get(parent.internalId(), ())
            if row >= len(rows):
                return _ROOT
            return self.createIndex(row, column, rows[row][2])
        return _ROOT

    def parent(self, index: QModelIndex) -> QModelIndex:
        if not index.isValid():
            return _ROOT
        node = self._nodes.get(index.internalId())
        if not isinstance(node, tuple):
            return _ROOT  # a group sits at the root
        if len(node) == 3:
            # A nested view child: its parent is the parent-view row.
            group = self._group_for_row(node[0])
            if group is None:
                return _ROOT
            rows = self._children.get(group.key, ())
            if node[1] >= len(rows):
                return _ROOT
            return self.createIndex(node[1], 0, rows[node[1]][2])
        group_row = node[0]
        if not 0 <= group_row < len(self._groups):
            return _ROOT
        return self.createIndex(group_row, 0, self._group_ids[group_row])

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        node = self._nodes.get(index.internalId())

        if isinstance(node, TreeGroup):
            if role == Qt.ItemDataRole.DisplayRole:
                return node.label if index.column() == 0 else str(node.count)
            if role == Qt.ItemDataRole.ToolTipRole and index.column() == 0:
                return f"{node.label}: {node.count}"
            if (
                role == Qt.ItemDataRole.CheckStateRole
                and index.column() == 0
                and node.key in _VISIBILITY_GROUP_KEYS
            ):
                return (
                    Qt.CheckState.Checked
                    if self._group_checked.get(node.key, True)
                    else Qt.CheckState.Unchecked
                )
            return None

        if not isinstance(node, tuple):
            return None

        if len(node) == 3:
            group = self._group_for_row(node[0])
            if group is None:
                return None
            parent_rows = self._children.get(group.key, ())
            if node[1] >= len(parent_rows):
                return None
            rows = self._view_children.get(parent_rows[node[1]][2], ())
            if node[2] >= len(rows):
                return None
            label, entity, _node_id = rows[node[2]]
        else:
            group = self._group_for_row(node[0])
            if group is None:
                return None
            rows = self._children.get(group.key, ())
            if node[1] >= len(rows):
                return None
            label, entity, _node_id = rows[node[1]]

        if role == Qt.ItemDataRole.DisplayRole:
            return label if index.column() == 0 else ""
        if role == Qt.ItemDataRole.UserRole:
            return entity  # the inspector reads this
        return None

    def headerData(
        self,
        section: int,
        orientation: int,
        role: int = Qt.ItemDataRole.DisplayRole,
    ):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return ("Name", "Count")[section] if 0 <= section < 2 else None
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        node = self._nodes.get(index.internalId())
        if (
            isinstance(node, TreeGroup)
            and index.column() == 0
            and node.key in _VISIBILITY_GROUP_KEYS
        ):
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def setData(self, index: QModelIndex, value: Any, role: int = Qt.ItemDataRole.EditRole) -> bool:
        if role != Qt.ItemDataRole.CheckStateRole:
            return False
        node = self._nodes.get(index.internalId())
        if not (isinstance(node, TreeGroup) and node.key in _VISIBILITY_GROUP_KEYS):
            return False
        # The view hands back the raw QVariant integer (Qt stores the enum as an
        # int), so compare against both the enum and its integer value — a bare
        # ``value == Qt.CheckState.Checked`` is False for an int, which would make
        # checking a no-op while unchecking still worked.
        checked = value in (Qt.CheckState.Checked, Qt.CheckState.Checked.value)
        self._group_checked[node.key] = checked
        self.dataChanged.emit(index, index, [Qt.ItemDataRole.CheckStateRole])
        self.visibilityToggled.emit(node.key, checked)
        return True

    # ── Lazy loading ────────────────────────────────────────────────

    def canFetchMore(self, parent: QModelIndex) -> bool:
        if not parent.isValid():
            return False
        node = self._nodes.get(parent.internalId())
        if isinstance(node, TreeGroup):
            return node.key not in self._children
        if isinstance(node, tuple) and len(node) == 2:
            group = self._group_for_row(node[0])
            if group is None or group.child_items is None:
                return False
            if parent.internalId() in self._view_children:
                return False
            entity = self._entity_of(node)
            return entity is not None and bool(group.child_items(entity))
        return False

    def fetchMore(self, parent: QModelIndex) -> None:
        node = self._nodes.get(parent.internalId())
        if isinstance(node, TreeGroup):
            self._fetch_group(parent, node)
        elif isinstance(node, tuple) and len(node) == 2:
            self._fetch_view_children(parent, node)

    def _fetch_group(self, parent: QModelIndex, group: TreeGroup) -> None:
        if group.key in self._children:
            return
        group_row = self._groups.index(group)
        items = group.load_items()
        if not items:
            self._children[group.key] = []
            return
        rows = []
        for child_row, (label, entity) in enumerate(items):
            node_id = self._next_id
            self._nodes[node_id] = (group_row, child_row)
            self._next_id += 1
            rows.append((label, entity, node_id))
        self.beginInsertRows(parent, 0, len(rows) - 1)
        self._children[group.key] = rows
        self.endInsertRows()

    def _fetch_view_children(self, parent: QModelIndex, node: tuple) -> None:
        """Materialise a bundle-parent view's nested children under *parent*."""
        group = self._group_for_row(node[0])
        if group is None or group.child_items is None:
            return
        if parent.internalId() in self._view_children:
            return
        entity = self._entity_of(node)
        if entity is None:
            return
        items = group.child_items(entity)
        if not items:
            self._view_children[parent.internalId()] = []
            return
        rows = []
        for child_row, (label, child_entity) in enumerate(items):
            node_id = self._next_id
            self._nodes[node_id] = (node[0], node[1], child_row)
            self._next_id += 1
            rows.append((label, child_entity, node_id))
        self.beginInsertRows(parent, 0, len(rows) - 1)
        self._view_children[parent.internalId()] = rows
        self.endInsertRows()

    # ── Lookup ──────────────────────────────────────────────────────

    def index_for(self, group_key: str, label: str) -> Optional[QModelIndex]:
        """Row of the entity labelled *label* inside the group *group_key*.

        Materialises the group's rows if the user never expanded it -- the tree
        is lazy, and a viewport pick can name an entity nobody has browsed to.

        A group that declares nested children (the **DataViews** group, key
        ``"views"``, whose fan-out views bundle under their parent) is searched
        two levels deep, so a nested view is found the same way a top-level one
        is.

        Args:
            group_key: Group key, e.g. ``"frame_elements"``.
            label: The entity's SAP label, as the row displays it.

        Returns:
            The child index, or ``None`` when the group or label is unknown.
        """
        group_row = next(
            (row for row, group in enumerate(self._groups) if group.key == group_key),
            None,
        )
        if group_row is None:
            return None
        parent = self.index(group_row, 0)
        # ``fetchMore`` is itself a no-op once the group is loaded.
        self.fetchMore(parent)
        group = self._groups[group_row]
        for child_row, (child_label, _entity, node_id) in enumerate(
            self._children.get(group_key, ())
        ):
            if str(child_label) == str(label):
                return self.index(child_row, 0, parent)
            if group.child_items is None:
                continue
            child_index = self.index(child_row, 0, parent)
            self.fetchMore(child_index)
            for nested_row, (nested_label, _e, _id) in enumerate(
                self._view_children.get(node_id, ())
            ):
                if str(nested_label) == str(label):
                    return self.index(nested_row, 0, child_index)
        return None

    # ── Helpers ─────────────────────────────────────────────────────

    def _group_for_row(self, group_row: int) -> Optional[TreeGroup]:
        """The group at *group_row*, or ``None`` when out of range."""
        if 0 <= group_row < len(self._groups):
            return self._groups[group_row]
        return None

    def _entity_of(self, node: tuple) -> Optional[Any]:
        """The entity a top-level (2-tuple) node's row carries, or ``None``."""
        group = self._group_for_row(node[0])
        if group is None:
            return None
        rows = self._children.get(group.key, ())
        if node[1] >= len(rows):
            return None
        return rows[node[1]][1]

    def _is_group(self, index: QModelIndex) -> bool:
        return isinstance(self._nodes.get(index.internalId()), TreeGroup)

    def _group_of(self, index: QModelIndex) -> Optional[TreeGroup]:
        """The group an index belongs to, or ``None`` for an invalid index."""
        if not index.isValid():
            return None
        node = self._nodes.get(index.internalId())
        if isinstance(node, TreeGroup):
            return node
        if isinstance(node, tuple) and 0 <= node[0] < len(self._groups):
            return self._groups[node[0]]
        return None

    def set_group_checked(self, key: str, checked: bool) -> None:
        """Update a group's checkbox state without emitting :attr:`visibilityToggled`.

        The programmatic counterpart of a user clicking the checkbox: it stores
        the state and repaints the row, but does not signal a toggle — the caller
        (the display-toggle mirror) is already the source of the change.
        """
        self._group_checked[key] = bool(checked)
        row = next((r for r, group in enumerate(self._groups) if group.key == key), None)
        if row is not None:
            idx = self.index(row, 0)
            self.dataChanged.emit(idx, idx, [Qt.ItemDataRole.CheckStateRole])

    def group_checked(self, key: str) -> bool:
        """The checkbox state of group *key* (defaults to checked)."""
        return self._group_checked.get(key, True)
