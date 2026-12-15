"""Standalone domain window launcher used by `ncc <domain>` entries."""

from __future__ import annotations

import sys

from PySide6.QtCore import QSize, QTimer
from PySide6.QtWidgets import QMainWindow

from ncc_gui.app import ensure_app
from ncc_gui.catalog import DomainInfo, load_domains
from ncc_gui.pages.resolve import create_page_for
from ncc_gui.reload import domain_relaunch_argv, set_relaunch_argv
from ncc_gui.window_geom import persist_window, restore_window

_GEOM_DEFAULT = QSize(960, 640)
_GEOM_MINIMUM = QSize(640, 480)


class _DomainWindow(QMainWindow):
    """Standalone domain window that remembers size, position and maximized state.

    Uses the ``ncc_gui.window_geom`` kit with a per-domain key; the debounced
    save on resize/move keeps the geometry even when the process is killed by
    a GUI reload, and close persists once more.
    """

    def __init__(self, domain_id: str | None) -> None:
        super().__init__()
        self._geom_key = f"geometry/domain/{domain_id or 'generic'}"
        restore_window(
            self, self._geom_key, default=_GEOM_DEFAULT, minimum=_GEOM_MINIMUM
        )
        self._geom_timer = QTimer(self)
        self._geom_timer.setSingleShot(True)
        self._geom_timer.setInterval(400)
        self._geom_timer.timeout.connect(self._persist)

    def _persist(self) -> None:
        persist_window(self, self._geom_key)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self.isVisible():
            self._geom_timer.start()

    def moveEvent(self, event) -> None:  # noqa: N802
        super().moveEvent(event)
        if self.isVisible():
            self._geom_timer.start()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._persist()
        super().closeEvent(event)


def run_page(widget, title: str, argv=None, *, domain_id: str | None = None) -> int:
    app = ensure_app(argv)
    win = _DomainWindow(domain_id)
    win.setWindowTitle(title)
    win.setCentralWidget(widget)
    if domain_id:
        set_relaunch_argv(domain_relaunch_argv(domain_id))
    win.show()
    return app.exec()


def _info_for(domain_id: str) -> DomainInfo:
    for d in load_domains():
        if d.id == domain_id:
            return d
    # Standalone domain launch without full catalog (ncc-domain-gui <id>)
    return DomainInfo(
        id=domain_id,
        label=domain_id[:1].upper() + domain_id[1:] if domain_id else domain_id,
        description="",
        enabled=True,
        actions=[],
    )


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: ncc-domain-gui <domain>", file=sys.stderr)
        return 2
    name = sys.argv[1]
    # QApplication MUST exist before any QWidget (SshPage, etc.)
    ensure_app(sys.argv)
    info = _info_for(name)
    return run_page(create_page_for(info), f"ncc {name}", domain_id=name)


if __name__ == "__main__":
    raise SystemExit(main())
