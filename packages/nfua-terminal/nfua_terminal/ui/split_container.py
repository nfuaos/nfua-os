"""GTK3 Gtk.Paned split-pane container backed by `nfua_terminal.split_model.SplitNode`."""
import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

from nfua_terminal.split_model import SplitNode  # noqa: E402


class SplitTabContainer(Gtk.Box):
    """Holds one tab's tree of TerminalPanes inside nested Gtk.Paned widgets."""

    def __init__(self, initial_pane):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.panes = {initial_pane.pane_id: initial_pane}
        self.tree = SplitNode(pane_id=initial_pane.pane_id)
        self.active_pane_id = initial_pane.pane_id
        self._root_widget = None
        self._rebuild_widgets()

    def active_pane(self):
        return self.panes.get(self.active_pane_id) or (next(iter(self.panes.values()), None))

    def all_panes(self):
        return [self.panes[pid] for pid in self.tree.leaves() if pid in self.panes]

    def set_active_pane(self, pane):
        if pane and pane.pane_id in self.panes:
            self.active_pane_id = pane.pane_id

    def split_pane(self, target_pane, new_pane, orientation):
        self.panes[new_pane.pane_id] = new_pane
        ok = self.tree.split_pane(target_pane.pane_id, new_pane.pane_id, orientation)
        if not ok:
            del self.panes[new_pane.pane_id]
            return False
        self.active_pane_id = new_pane.pane_id
        self._rebuild_widgets()
        new_pane.vte.grab_focus()
        return True

    def close_pane(self, pane_id):
        """Remove PANE_ID; returns True if closed, or False if it was the last pane in the tab."""
        if len(self.panes) <= 1:
            return False
        ok, new_focus = self.tree.remove_pane(pane_id)
        if not ok:
            return False
        removed = self.panes.pop(pane_id, None)
        if removed is not None and removed.get_parent() is not None:
            removed.get_parent().remove(removed)
        self.active_pane_id = new_focus or self.tree.leaves()[0]
        self._rebuild_widgets()
        ap = self.active_pane()
        if ap:
            ap.vte.grab_focus()
        return True

    def focus_cycle(self, delta=1):
        nxt = self.tree.next_pane(self.active_pane_id, delta=delta)
        if nxt and nxt in self.panes:
            self.active_pane_id = nxt
            self.panes[nxt].vte.grab_focus()

    def _detach_panes(self):
        for p in self.panes.values():
            parent = p.get_parent()
            if parent is not None:
                parent.remove(p)
        if self._root_widget is not None:
            self.remove(self._root_widget)
            self._root_widget = None

    def _build_node(self, node):
        if node.is_leaf:
            return self.panes[node.pane_id]
        gtk_ori = (
            Gtk.Orientation.HORIZONTAL
            if node.orientation == "horizontal"
            else Gtk.Orientation.VERTICAL
        )
        paned = Gtk.Paned(orientation=gtk_ori)
        paned.set_wide_handle(False)
        paned.pack1(self._build_node(node.first), True, False)
        paned.pack2(self._build_node(node.second), True, False)
        return paned

    def _rebuild_widgets(self):
        self._detach_panes()
        self._root_widget = self._build_node(self.tree)
        self.pack_start(self._root_widget, True, True, 0)
        self.show_all()
