"""Application palette and stylesheet for Guestroom's appearance settings."""

from pathlib import Path
from string import Template

from .qt import QtCore as C, QtDBus as D, QtGui as G


COLORS = {
    "light": {
        "window": "#f3f6f7", "surface": "#ffffff", "text": "#183b36",
        "muted": "#526762", "brand": "#146756", "border": "#c8d9d4",
        "alternate": "#f6faf9", "header": "#e8f0ee", "hover": "#e8f3ef",
        "selected": "#ccece3", "selected_text": "#103c32",
        "primary": "#155f51", "primary_text": "#ffffff", "primary_hover": "#1c7664",
        "disabled": "#e4ebe9", "disabled_text": "#596d65", "focus": "#13826d",
    },
    "dark": {
        "window": "#171d20", "surface": "#20282b", "text": "#e1eeeb",
        "muted": "#aec1bb", "brand": "#85d6bf", "border": "#455752",
        "alternate": "#252f32", "header": "#2b3839", "hover": "#304441",
        "selected": "#365b52", "selected_text": "#f1fffa",
        "primary": "#8ad9c3", "primary_text": "#12342b", "primary_hover": "#a3ead6",
        "disabled": "#293235", "disabled_text": "#a1b0aa", "focus": "#86d6bf",
    },
}

PALETTE_ROLES = {
    "Window": "window", "WindowText": "text", "Base": "surface",
    "AlternateBase": "alternate", "Text": "text", "Button": "surface",
    "ButtonText": "text", "Highlight": "selected", "HighlightedText": "selected_text",
    "PlaceholderText": "muted", "ToolTipBase": "surface", "ToolTipText": "text",
    "Link": "brand", "LinkVisited": "brand",
}

PORTAL_SERVICE = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
PORTAL_SETTINGS = "org.freedesktop.portal.Settings"
APPEARANCE_NAMESPACE = "org.freedesktop.appearance"
COLOR_SCHEME = "color-scheme"
PORTAL_SCHEMES = {1: C.Qt.ColorScheme.Dark, 2: C.Qt.ColorScheme.Light}


class Appearance(C.QObject):
    changed = C.pyqtSignal()

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.settings = C.QSettings("Guestroom", "Guestroom")
        self.mode = self.settings.value("appearance", "system", type=str)
        if self.mode not in ("system", "light", "dark"):
            self.mode = "system"
        self.hints = app.styleHints()
        self.platform_dark = app.palette().color(G.QPalette.ColorRole.Window).lightness() < 128
        self.portal_scheme = C.Qt.ColorScheme.Unknown
        self.stylesheet = Template(Path(__file__).with_name("guestroom.qss").read_text(encoding="utf-8"))
        self.hints.colorSchemeChanged.connect(self.system_changed)
        self.apply()

        bus = D.QDBusConnection.sessionBus()
        bus.connect(PORTAL_SERVICE, PORTAL_PATH, PORTAL_SETTINGS, "SettingChanged", self.portal_changed)
        request = D.QDBusMessage.createMethodCall(PORTAL_SERVICE, PORTAL_PATH, PORTAL_SETTINGS, "Read")
        request.setArguments([APPEARANCE_NAMESPACE, COLOR_SCHEME])
        reading = D.QDBusPendingCallWatcher(bus.asyncCall(request, 2000), self)
        reading.finished.connect(self.portal_read)

    def portal_read(self, reading):
        reply = D.QDBusPendingReply(reading).reply()
        reading.deleteLater()
        if reply.type() == D.QDBusMessage.MessageType.ReplyMessage and reply.arguments():
            self.portal_changed(APPEARANCE_NAMESPACE, COLOR_SCHEME, reply.arguments()[0])

    @C.pyqtSlot(str, str, D.QDBusVariant)
    def portal_changed(self, namespace, key, value):
        if namespace != APPEARANCE_NAMESPACE or key != COLOR_SCHEME:
            return
        # Some portal versions wrap the user's preference in two variants.
        while isinstance(value, D.QDBusVariant):
            value = value.variant()
        if type(value) is not int:
            value = 0
        scheme = PORTAL_SCHEMES.get(value, C.Qt.ColorScheme.Unknown)
        if scheme != self.portal_scheme:
            self.portal_scheme = scheme
            if self.mode == "system":
                self.apply()

    def set_mode(self, mode):
        if mode != self.mode:
            self.mode = mode
            self.settings.setValue("appearance", mode)
            self.apply()

    def system_changed(self, scheme):
        if self.mode == "system":
            # Qt emits the hint before updating its platform palette.
            C.QTimer.singleShot(0, self.apply)

    def apply(self):
        scheme = self.portal_scheme
        if scheme == C.Qt.ColorScheme.Unknown:
            scheme = self.hints.colorScheme()
        dark = self.mode == "dark" or (self.mode == "system" and (
            scheme == C.Qt.ColorScheme.Dark or (scheme == C.Qt.ColorScheme.Unknown and self.platform_dark)
        ))
        colors = COLORS["dark" if dark else "light"]
        palette = self.app.style().standardPalette()
        for role, color in PALETTE_ROLES.items():
            palette.setColor(getattr(G.QPalette.ColorRole, role), G.QColor(colors[color]))
        for role in (G.QPalette.ColorRole.WindowText, G.QPalette.ColorRole.Text,
                     G.QPalette.ColorRole.ButtonText):
            palette.setColor(G.QPalette.ColorGroup.Disabled, role, G.QColor(colors["disabled_text"]))
        self.app.setPalette(palette)
        self.app.setStyleSheet(self.stylesheet.substitute(colors))
        self.changed.emit()
