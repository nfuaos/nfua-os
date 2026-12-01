"""Pure-Python binary split-pane tree model (testable without a display)."""


class SplitNode:
    """Leaf (pane_id) or Split (orientation='horizontal'|'vertical', first, second)."""

    def __init__(self, pane_id=None, orientation=None, first=None, second=None):
        self.pane_id = pane_id
        self.orientation = orientation
        self.first = first
        self.second = second

    @property
    def is_leaf(self):
        return self.pane_id is not None

    def leaves(self):
        if self.is_leaf:
            return [self.pane_id]
        return self.first.leaves() + self.second.leaves()

    def contains(self, pane_id):
        if self.is_leaf:
            return self.pane_id == pane_id
        return self.first.contains(pane_id) or self.second.contains(pane_id)

    def split_pane(self, target_id, new_id, orientation):
        """Split TARGET_ID into (TARGET_ID, NEW_ID) with ORIENTATION ('horizontal'|'vertical')."""
        if orientation not in ("horizontal", "vertical"):
            raise ValueError("orientation must be 'horizontal' or 'vertical'")
        if self.is_leaf:
            if self.pane_id != target_id:
                return False
            self.first = SplitNode(pane_id=self.pane_id)
            self.second = SplitNode(pane_id=new_id)
            self.pane_id = None
            self.orientation = orientation
            return True
        return (self.first.split_pane(target_id, new_id, orientation)
                or self.second.split_pane(target_id, new_id, orientation))

    def remove_pane(self, target_id):
        """Remove TARGET_ID and collapse its parent split. Returns (removed, new_focus_id)."""
        if self.is_leaf:
            return (self.pane_id == target_id, None)
        if self.first.is_leaf and self.first.pane_id == target_id:
            sib = self.second
            self._adopt(sib)
            return (True, self.leaves()[0])
        if self.second.is_leaf and self.second.pane_id == target_id:
            sib = self.first
            self._adopt(sib)
            return (True, self.leaves()[-1])
        ok, focus = self.first.remove_pane(target_id)
        if ok:
            return (True, focus)
        return self.second.remove_pane(target_id)

    def _adopt(self, other):
        self.pane_id = other.pane_id
        self.orientation = other.orientation
        self.first = other.first
        self.second = other.second

    def next_pane(self, current_id, delta=1):
        """Cycle focus across leaves in order."""
        ids = self.leaves()
        if not ids:
            return None
        if current_id not in ids:
            return ids[0]
        return ids[(ids.index(current_id) + delta) % len(ids)]
