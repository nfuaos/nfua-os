"""A colour editor: hue, saturation, lightness, opacity sliders, a hex field, a swatch and the
eyedropper button. `changed(hex, final)` fires while a slider moves (final False) and once at the
end (final True); `set_colour` changes the shown colour without firing."""
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QGridLayout, QLabel, QLineEdit, QPushButton, QSlider, QWidget

from ..scene import COLOUR


class ColourEditor(QWidget):
    changed = pyqtSignal(str, bool)
    eyedrop = pyqtSignal()

    def __init__(self, parent=None, alpha=False):
        super().__init__(parent)
        self._quiet = True
        self.value = "#000000"
        g = QGridLayout(self)
        g.setContentsMargins(0, 0, 0, 0)
        self.swatch = QLabel()
        self.swatch.setFixedSize(44, 44)
        self.swatch.setObjectName("swatch")
        self.hex = QLineEdit()
        self.hex.setMaxLength(7)
        self.hex.setPlaceholderText("#rrggbb")
        self.hex.editingFinished.connect(self._hex_done)
        self.pick = QPushButton("Eye&dropper")
        self.pick.setToolTip("Then click anywhere in the picture of the desktop to take its colour")
        self.pick.clicked.connect(self.eyedrop.emit)
        g.addWidget(self.swatch, 0, 0, 2, 1)
        g.addWidget(self.hex, 0, 1)
        g.addWidget(self.pick, 1, 1)
        self.sliders = {}
        for row, (key, label, hi) in enumerate((("h", "Hue", 359), ("s", "Saturation", 100),
                                                ("l", "Lightness", 100), ("a", "Opacity", 100)), start=2):
            sl = QSlider(Qt.Orientation.Horizontal)
            sl.setRange(0, hi)
            sl.setObjectName("slider-" + key)
            sl.valueChanged.connect(lambda _v: self._slid(False))
            sl.sliderReleased.connect(lambda: self._slid(True))
            g.addWidget(QLabel(label), row, 0)
            g.addWidget(sl, row, 1)
            self.sliders[key] = sl
        self.sliders["a"].setValue(100)
        self.sliders["a"].setEnabled(alpha)
        if not alpha:
            self.sliders["a"].setToolTip("No setting takes an opacity yet (requested from the apps)")
        self.set_colour("#000000")

    def set_colour(self, hexv):
        c = QColor(hexv)
        if not c.isValid():
            return
        self._quiet = True
        h, s, lt, _a = c.getHsl()
        self.sliders["h"].setValue(max(0, h))
        self.sliders["s"].setValue(round(s * 100 / 255))
        self.sliders["l"].setValue(round(lt * 100 / 255))
        self.value = c.name()
        self.hex.setText(self.value)
        self._swatch()
        self._quiet = False

    def _swatch(self):
        self.swatch.setStyleSheet("background:%s; border:1px solid #808080;" % self.value)

    def from_sliders(self):
        c = QColor.fromHsl(self.sliders["h"].value(), round(self.sliders["s"].value() * 255 / 100),
                           round(self.sliders["l"].value() * 255 / 100))
        return c.name()

    def _slid(self, final):
        if self._quiet:
            return
        v = self.from_sliders()
        if v == self.value and not final:
            return
        self.value = v
        self._quiet = True
        self.hex.setText(v)
        self._quiet = False
        self._swatch()
        self.changed.emit(v, final or not any(s.isSliderDown() for s in self.sliders.values()))

    def _hex_done(self):
        t = self.hex.text().strip()
        if not t.startswith("#"):
            t = "#" + t
        if not COLOUR.match(t):
            self.hex.setText(self.value)
            return
        if t.lower() == self.value:
            return
        self.set_colour(t)
        self.changed.emit(self.value, True)


class OptionalColour(QWidget):
    """A colour that may also be "the look's own" (None): a check box over a ColourEditor.
    `changed(value, final)` gives "#rrggbb" or None; `set_value(v, shown)` shows V (None: the box
    ticked and SHOWN, the look's colour, greyed in the editor) without firing."""
    changed = pyqtSignal(object, bool)
    eyedrop = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        from PyQt6.QtWidgets import QCheckBox, QVBoxLayout
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.own = QCheckBox("The look's own colour")
        self.own.setObjectName("own")
        self.own.setToolTip("Ticked: the dark / light look decides (nothing of yours is stored)")
        self.editor = ColourEditor()
        v.addWidget(self.own)
        v.addWidget(self.editor)
        self.own.toggled.connect(self._own)
        self.editor.changed.connect(lambda val, final: self.changed.emit(val, final))
        self.editor.eyedrop.connect(self.eyedrop.emit)

    @property
    def value(self):
        return None if self.own.isChecked() else self.editor.value

    def set_value(self, v, shown):
        self.own.blockSignals(True)
        self.own.setChecked(v is None)
        self.own.blockSignals(False)
        self.editor.set_colour(shown if v is None else v)
        self.editor.setEnabled(v is not None)

    def set_colour(self, v):
        """An eyedropper result: a colour of the user's own from now on."""
        self.own.blockSignals(True)
        self.own.setChecked(False)
        self.own.blockSignals(False)
        self.editor.setEnabled(True)
        self.editor.set_colour(v)

    def _own(self, on):
        self.editor.setEnabled(not on)
        self.changed.emit(None if on else self.editor.value, True)
