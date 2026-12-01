"""Native NFUA OS Polkit Authentication Dialog."""
from PyQt6.QtCore import QSize, Qt, QTimer
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
)

from nfua_common.qt import widgets as qwidgets
from nfua_common.qt import winstate as qws

from .. import classify, harden_memory, wipe_bytearray
from ..helper import HelperSession
from . import kbd, look, shield


class PolkitAuthDialog(QDialog):
    """Sleek adaptive Polkit prompt built on demand and cleanly destroyed after completion."""

    def __init__(self, lk, req, demo=False, on_done=None, parent=None):
        super().__init__(parent)
        self.lk = lk
        self.req = req
        self.demo = bool(demo)
        self._on_done = on_done
        self._finished = False
        self._submitting = False
        self._awaiting_pam_prompt = False
        self._destructive = classify.is_destructive(req.action_id, req.message, req.details)
        self._requester = classify.resolve_requester(req.details)
        self._identities = classify.resolve_identities(req.identities)
        if not self.demo:
            harden_memory()
        self._helper = HelperSession(self)
        self._helper.prompt_requested.connect(self._on_pam_prompt)
        self._helper.error_message.connect(self._on_pam_error)
        self._helper.info_message.connect(self._on_pam_info)
        self._helper.completed.connect(self._on_helper_completed)

        self.setObjectName("polkitDialog")
        self.setWindowTitle("Authentication Required")
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowCloseButtonHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        px = self.lk.px
        self.setMinimumWidth(px(420))
        self.setMaximumWidth(px(460))

        self._kbd = kbd.KbdWatcher(self)
        self._kbd.changed.connect(self._on_kbd_changed)

        self._build_ui()
        self._apply_kbd_state(*self._kbd.refresh(emit=False))

        esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        esc.activated.connect(self._on_cancel)

        self.adjustSize()
        qws.place_default(self, (px(420), self.sizeHint().height()))
        QTimer.singleShot(0, self.secret_input.setFocus)

    def _build_ui(self):
        px = self.lk.px
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 1. Colored Header Banner (Accent for standard, Amber for destructive/disk-write)
        self.banner = QFrame(self)
        self.banner.setObjectName("banner")
        self.banner.setProperty("destructive", "true" if self._destructive else "false")
        bl = QHBoxLayout(self.banner)
        bl.setContentsMargins(px(16), px(11), px(16), px(11))
        bl.setSpacing(px(12))

        self.shield_icon = shield.ShieldBannerIcon(px(34), destructive=self._destructive, parent=self.banner)
        bl.addWidget(self.shield_icon, 0, Qt.AlignmentFlag.AlignVCenter)

        btext = QVBoxLayout()
        btext.setContentsMargins(0, 0, 0, 0)
        btext.setSpacing(px(2))
        self.banner_title = QLabel(
            "Destructive Action — Confirm" if self._destructive else "Administrator Authorization",
            self.banner,
        )
        self.banner_title.setObjectName("bannerTitle")
        self.banner_sub = QLabel(
            "This operation modifies disks or critical system state"
            if self._destructive
            else "Authentication is needed to run a privileged action",
            self.banner,
        )
        self.banner_sub.setObjectName("bannerSub")
        self.banner_sub.setWordWrap(True)
        btext.addWidget(self.banner_title)
        btext.addWidget(self.banner_sub)
        bl.addLayout(btext, 1)
        root.addWidget(self.banner)

        # 2. Body
        body = QVBoxLayout()
        body.setContentsMargins(px(16), px(12), px(16), px(14))
        body.setSpacing(px(10))

        # Action / App / User Card
        self.card = QFrame(self)
        self.card.setObjectName("actionCard")
        self.card.setProperty("destructive", "true" if self._destructive else "false")
        cl = QVBoxLayout(self.card)
        cl.setContentsMargins(px(12), px(10), px(12), px(10))
        cl.setSpacing(px(6))

        app_name = classify.friendly_app_name(self.req.action_id, self.req.details)
        self.app_badge = QLabel(app_name.upper(), self.card)
        self.app_badge.setObjectName("appBadge")
        self.app_badge.setTextFormat(Qt.TextFormat.PlainText)
        cl.addWidget(self.app_badge)

        raw_msg = (self.req.message or "").strip()
        polkit_msg = str((self.req.details or {}).get("polkit.message") or "").strip()
        if polkit_msg and (not raw_msg or raw_msg.lower().startswith("authentication is required")):
            msg = polkit_msg
        else:
            msg = raw_msg or polkit_msg or "Authentication is required to perform this action."
        self.msg_label = QLabel(msg, self.card)
        self.msg_label.setObjectName("actionMessage")
        self.msg_label.setTextFormat(Qt.TextFormat.PlainText)
        self.msg_label.setWordWrap(True)
        cl.addWidget(self.msg_label)

        self.polkit_msg_label = None
        if polkit_msg and polkit_msg != msg:
            self.polkit_msg_label = QLabel(polkit_msg, self.card)
            self.polkit_msg_label.setObjectName("polkitMessage")
            self.polkit_msg_label.setTextFormat(Qt.TextFormat.PlainText)
            self.polkit_msg_label.setWordWrap(True)
            cl.addWidget(self.polkit_msg_label)

        req_exe = self._requester.get("exe", "")
        req_comm = self._requester.get("comm", "")
        req_pid = self._requester.get("pid")
        req_text = ""
        if req_exe and req_pid:
            req_text = "Requested by: %s (PID %d)" % (req_exe, req_pid)
        elif req_exe:
            req_text = "Requested by: %s" % req_exe
        elif req_comm and req_pid:
            req_text = "Requested by: %s (PID %d)" % (req_comm, req_pid)
        elif req_pid:
            req_text = "Requested by: PID %d" % req_pid
        self.requester_label = None
        if req_text:
            self.requester_label = QLabel(req_text, self.card)
            self.requester_label.setObjectName("requesterLabel")
            self.requester_label.setTextFormat(Qt.TextFormat.PlainText)
            self.requester_label.setWordWrap(True)
            cl.addWidget(self.requester_label)

        cmd_line = self._requester.get("command_line", "")
        self.command_label = None
        if cmd_line:
            self.command_label = QLabel("Command: %s" % cmd_line, self.card)
            self.command_label.setObjectName("commandLabel")
            self.command_label.setTextFormat(Qt.TextFormat.PlainText)
            self.command_label.setWordWrap(True)
            cl.addWidget(self.command_label)

        rule = QFrame(self.card)
        rule.setObjectName("cardRule")
        cl.addWidget(rule)

        # Identity row
        urow = QHBoxLayout()
        urow.setContentsMargins(0, px(2), 0, 0)
        urow.setSpacing(px(8))
        avatar_bg = look.C["banner_warn"] if self._destructive else look.C["accent_text_bg"]
        self.avatar = shield.UserAvatarWidget(px(24), bg=avatar_bg, fg="#ffffff", parent=self.card)
        urow.addWidget(self.avatar, 0, Qt.AlignmentFlag.AlignVCenter)

        ucol = QVBoxLayout()
        ucol.setContentsMargins(0, 0, 0, 0)
        ucol.setSpacing(px(1))
        self.user_caption = QLabel("Authenticating as", self.card)
        self.user_caption.setObjectName("dimLabel")
        ucol.addWidget(self.user_caption)

        if len(self._identities) > 1:
            self.identity_combo = QComboBox(self.card)
            self.identity_combo.setObjectName("identityCombo")
            for ident in self._identities:
                self.identity_combo.addItem(ident["display"], ident)
            self.identity_label = None
            ucol.addWidget(self.identity_combo)
        else:
            self.identity_combo = None
            self.identity_label = QLabel(self._identities[0]["display"], self.card)
            self.identity_label.setObjectName("userLabel")
            self.identity_label.setTextFormat(Qt.TextFormat.PlainText)
            ucol.addWidget(self.identity_label)
        urow.addLayout(ucol, 1)
        cl.addLayout(urow)

        # Expandable Details toggle + pane
        self.details_btn = QPushButton("Details \u25b8", self.card)
        self.details_btn.setObjectName("detailsToggle")
        self.details_btn.setCheckable(True)
        self.details_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.details_btn.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.details_btn.toggled.connect(self._toggle_details)
        cl.addWidget(self.details_btn)

        self.details_pane = QFrame(self.card)
        self.details_pane.setObjectName("detailsPane")
        dgrid = QGridLayout(self.details_pane)
        dgrid.setContentsMargins(px(10), px(8), px(10), px(8))
        dgrid.setHorizontalSpacing(px(10))
        dgrid.setVerticalSpacing(px(4))
        for r_idx, (dk, dv) in enumerate(classify.format_details(self.req.action_id, self.req.details, requester=self._requester)):
            kl = QLabel(dk + ":", self.details_pane)
            kl.setObjectName("detailKey")
            kl.setTextFormat(Qt.TextFormat.PlainText)
            vl = QLabel(dv, self.details_pane)
            vl.setObjectName("detailVal")
            vl.setTextFormat(Qt.TextFormat.PlainText)
            vl.setWordWrap(True)
            vl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            dgrid.addWidget(kl, r_idx, 0, Qt.AlignmentFlag.AlignTop)
            dgrid.addWidget(vl, r_idx, 1)
        dgrid.setColumnStretch(1, 1)
        self.details_pane.setVisible(False)
        cl.addWidget(self.details_pane)

        body.addWidget(self.card)

        # 3. Password & Live Status
        self.prompt_label = QLabel("Password:", self)
        self.prompt_label.setObjectName("promptLabel")
        self.prompt_label.setTextFormat(Qt.TextFormat.PlainText)
        body.addWidget(self.prompt_label)

        row_h = px(32)
        prow = QHBoxLayout()
        prow.setContentsMargins(0, 0, 0, 0)
        prow.setSpacing(px(6))

        self.secret_input = QLineEdit(self)
        self.secret_input.setObjectName("secretInput")
        self.secret_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.secret_input.setPlaceholderText("Enter password...")
        self.secret_input.setFixedHeight(row_h)
        self.secret_input.returnPressed.connect(self._on_approve)
        self.secret_input.textChanged.connect(self._on_input_edited)
        prow.addWidget(self.secret_input, 1)

        self.eye_btn = QToolButton(self)
        self.eye_btn.setObjectName("eyeBtn")
        self.eye_btn.setCheckable(True)
        self.eye_btn.setFixedSize(row_h, row_h)
        self.eye_btn.setIconSize(QSize(px(16), px(16)))
        self.eye_btn.setToolTip("Show or hide password")
        self.eye_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.eye_btn.toggled.connect(self._toggle_reveal)
        self._refresh_eye_icon()
        prow.addWidget(self.eye_btn)

        self.kbd_pill = QPushButton("EN", self)
        self.kbd_pill.setObjectName("kbdPill")
        self.kbd_pill.setFixedHeight(row_h)
        self.kbd_pill.setToolTip("Active keyboard layout (click to switch)")
        self.kbd_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.kbd_pill.clicked.connect(self._kbd.cycle_layout)
        prow.addWidget(self.kbd_pill)

        body.addLayout(prow)

        self.caps_warn = QLabel("Caps Lock is on", self)
        self.caps_warn.setObjectName("capsWarn")
        self.caps_warn.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.caps_warn.setVisible(False)
        body.addWidget(self.caps_warn)

        self.error_banner = QLabel("", self)
        self.error_banner.setObjectName("errorBanner")
        self.error_banner.setTextFormat(Qt.TextFormat.PlainText)
        self.error_banner.setWordWrap(True)
        self.error_banner.setVisible(False)
        body.addWidget(self.error_banner)

        self.info_banner = QLabel("", self)
        self.info_banner.setObjectName("infoBanner")
        self.info_banner.setTextFormat(Qt.TextFormat.PlainText)
        self.info_banner.setWordWrap(True)
        self.info_banner.setVisible(False)
        body.addWidget(self.info_banner)

        # 4. Footer Actions
        btn_h = px(30)
        foot = QHBoxLayout()
        foot.setContentsMargins(0, px(4), 0, 0)
        foot.setSpacing(px(8))
        foot.addStretch(1)

        self.cancel_btn = QPushButton("Cancel", self)
        self.cancel_btn.setObjectName("secondary")
        self.cancel_btn.setFixedHeight(btn_h)
        self.cancel_btn.clicked.connect(self._on_cancel)
        foot.addWidget(self.cancel_btn)

        self.approve_btn = QPushButton("Approve", self)
        self.approve_btn.setObjectName("primary")
        self.approve_btn.setFixedHeight(btn_h)
        self.approve_btn.setDefault(True)
        self.approve_btn.setAutoDefault(True)
        self.approve_btn.clicked.connect(self._on_approve)
        foot.addWidget(self.approve_btn)

        body.addLayout(foot)
        root.addLayout(body)

    def _selected_identity(self):
        if self.identity_combo is not None:
            return self.identity_combo.currentData() or self._identities[0]
        return self._identities[0]

    def _toggle_details(self, expanded):
        self.details_btn.setText("Details \u25be" if expanded else "Details \u25b8")
        self.details_pane.setVisible(bool(expanded))
        self.adjustSize()
        qws.keep_on_screen(self)

    def _toggle_reveal(self, revealed):
        self.secret_input.setEchoMode(
            QLineEdit.EchoMode.Normal if revealed else QLineEdit.EchoMode.Password
        )
        self._refresh_eye_icon()

    def _refresh_eye_icon(self):
        px = self.lk.px
        revealed = self.eye_btn.isChecked()
        dpr = self.devicePixelRatioF() or 1.0
        self.eye_btn.setIcon(shield.eye_icon(revealed, look.C["text"], size_px=px(16), dpr=dpr))
        self.eye_btn.setToolTip("Hide password" if revealed else "Show password")

    def _on_kbd_changed(self, layout_label, caps_on, can_cycle):
        self._apply_kbd_state(layout_label, caps_on, can_cycle)

    def _apply_kbd_state(self, layout_label, caps_on, can_cycle):
        self.kbd_pill.setText(layout_label or "EN")
        self.kbd_pill.setEnabled(True)
        self.kbd_pill.setToolTip(
            "Active keyboard layout (click to switch)"
            if can_cycle
            else "Active keyboard layout"
        )
        was_caps = self.caps_warn.isVisible()
        self.caps_warn.setVisible(bool(caps_on))
        if was_caps != bool(caps_on):
            self.adjustSize()
            qws.keep_on_screen(self)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_CapsLock:
            self._kbd.set_caps_fallback(not self._kbd.caps_on())
            self._kbd.refresh(emit=True)
        super().keyPressEvent(event)

    def _on_input_edited(self, _text):
        if self.error_banner.isVisible() and not self._submitting:
            self.error_banner.setVisible(False)
            self.adjustSize()

    def _set_busy(self, busy, info=""):
        self._submitting = bool(busy)
        self.secret_input.setEnabled(not busy)
        self.eye_btn.setEnabled(not busy)
        self.approve_btn.setEnabled(not busy)
        if self.identity_combo is not None:
            self.identity_combo.setEnabled(not busy)
        if info:
            self.info_banner.setText(info)
            self.info_banner.setVisible(True)
        elif not self._awaiting_pam_prompt:
            self.info_banner.setVisible(False)
        self.adjustSize()

    def _clear_secret_input(self):
        n = len(self.secret_input.text())
        if n > 0:
            self.secret_input.blockSignals(True)
            self.secret_input.setText("0" * n)
            self.secret_input.clear()
            self.secret_input.blockSignals(False)
        else:
            self.secret_input.clear()

    def _on_approve(self):
        if self._finished:
            return
        secret_text = self.secret_input.text()
        if self.demo:
            self.error_banner.setVisible(False)
            self.info_banner.setText("Preview mode: authorization dialog is ready (no system change).")
            self.info_banner.setVisible(True)
            self._clear_secret_input()
            del secret_text
            self.adjustSize()
            return
        secret_buf = bytearray(secret_text.encode("utf-8"))
        del secret_text
        self._clear_secret_input()
        if self._awaiting_pam_prompt:
            self._awaiting_pam_prompt = False
            self._set_busy(True, "Verifying response...")
            try:
                self._helper.submit_response(secret_buf)
            finally:
                wipe_bytearray(secret_buf)
                del secret_buf
            return
        if self._submitting:
            wipe_bytearray(secret_buf)
            del secret_buf
            return
        self.error_banner.setVisible(False)
        ident = self._selected_identity()
        self._set_busy(True, "Verifying credentials...")
        self._helper.start(ident["username"], self.req.cookie, initial_secret=secret_buf)
        del secret_buf

    def _on_pam_prompt(self, echo_on, prompt_text):
        if self._finished:
            return
        self._awaiting_pam_prompt = True
        self.prompt_label.setText(prompt_text)
        self.secret_input.setEchoMode(
            QLineEdit.EchoMode.Normal if echo_on else QLineEdit.EchoMode.Password
        )
        # Never flip the user's password-reveal toggle on for ECHO_ON prompts.
        self.eye_btn.setChecked(False)
        self._refresh_eye_icon()
        self._set_busy(False)
        self.eye_btn.setEnabled(not echo_on)
        self.secret_input.setFocus()

    def _on_pam_error(self, msg):
        if self._finished:
            return
        self.error_banner.setText(msg)
        self.error_banner.setVisible(True)
        self.adjustSize()

    def _on_pam_info(self, msg):
        if self._finished:
            return
        self.info_banner.setText(msg)
        self.info_banner.setVisible(True)
        self.adjustSize()

    def _on_helper_completed(self, ok, error_text):
        if self._finished:
            return
        self._awaiting_pam_prompt = False
        if ok:
            self._complete(True, "")
            return
        self._set_busy(False)
        self.prompt_label.setText("Password:")
        self.eye_btn.setChecked(False)
        self.eye_btn.setEnabled(True)
        self.secret_input.setEchoMode(QLineEdit.EchoMode.Password)
        self._refresh_eye_icon()
        self.error_banner.setText(error_text or "Incorrect password. Please try again.")
        self.error_banner.setVisible(True)
        self.adjustSize()
        qws.keep_on_screen(self)
        self.secret_input.setFocus()

    def _on_cancel(self):
        self._complete(False, "Authentication dialog was dismissed by the user")

    def external_cancel(self):
        """Called when CancelAuthentication arrives from PolicyKit daemon."""
        self._complete(False, "Authentication canceled by PolicyKit daemon", notify_parent=False)

    def _complete(self, ok, reason, notify_parent=True):
        if self._finished:
            return
        self._finished = True
        self._helper.cancel(emit=False)
        self._kbd.close()
        self._clear_secret_input()
        self.hide()
        if notify_parent and self._on_done is not None:
            self._on_done(self.req, bool(ok), reason)
        self.deleteLater()

    def closeEvent(self, event):
        if not self._finished:
            self._complete(False, "Authentication dialog closed by user")
        event.accept()

    def restyle_theme(self):
        """Refresh custom painted widgets after live Dark/Light or Accent change."""
        avatar_bg = look.C["banner_warn"] if self._destructive else look.C["accent_text_bg"]
        self.avatar.set_theme(self.lk.px(24), avatar_bg, "#ffffff")
        self._refresh_eye_icon()
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()
        self.banner.update()

    def show_raised(self):
        qwidgets.raise_window(self)
        self.secret_input.setFocus()
