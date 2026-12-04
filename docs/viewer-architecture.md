# Native Qt viewer architecture

Guestroom manages local guests in Python and PyQt6. The existing console launch
boundary starts the selected guest and opens a separate display process. Keep
that boundary for the first integration, with a native executable and a C++
widget that other Qt applications can embed. Guestroom retains VM management.
SPICE guests created by Guestroom use `listen=none`, so opening a TCP connection
to a guessed port would break existing guests.

## Upstream source review

Reviewed virt-viewer a634fa8, spice-gtk dab81d0, LibVNCServer ef2d039 and
libvirt bc45c46. Implementation uses their public libraries and does not copy
upstream implementation code. Their licenses and notices apply to the
respective dependencies.

| Area | Upstream implementation | Qt approach |
| --- | --- | --- |
| Application, windows, authentication UI | virt-viewer app, window, auth and notebook sources use GTK | Rebuild in Qt Widgets |
| Libvirt discovery and lifecycle | virt-viewer.c reads graphics XML, opens graphics FDs and subscribes to domain events | Reuse public libvirt APIs and preserve graphics ACLs |
| SPICE session | virt-viewer-session-spice.c attaches a fresh FD on each channel's open-fd signal | Adapt using public spice-client-glib |
| Software display | spice-widget.c and spice-widget-cairo.c consume primary surface and invalidation signals | Copy damaged pixels into owned QImages and paint through Qt |
| Input and cursor | spice-widget.c translates keycodes, tracks grabs and sends absolute or relative motion | Qt event handlers, Linux evdev to set-1 mapping and cursor signals |
| Guest resolution | Main channel sends monitor configuration to the guest agent | Issue debounced resize requests with the same GLib API |
| Clipboard | spice-gtk-session.c ties agent selection messages to GTK clipboards | Implement selection negotiation with QClipboard |
| Audio | spice-audio.c and spice-gstaudio.c provide protocol audio and playback/recording | Use public audio session API |
| USB | GLib device manager and GTK device selector | Reuse manager with Qt device selection |
| Shared folders and file transfer | GLib WebDAV channel and main channel file copy API | Reuse GLib transport and implement Qt progress UI |
| VNC | virt-viewer-session-vnc.c and display-vnc.c rely on GTK-VNC | LibVNCClient with owned framebuffer and asynchronous I/O |
| TLS and authentication | Session options, channel events and GTK dialogs | Preserve verification and add explicit Qt credential flows |

The reusable `spice-qt` library owns SPICE session and channel lifetimes without
libvirt or Guestroom dependencies. The viewer owns domain discovery and supplies
an FD factory. A standalone CMake build from `viewer/spice-qt` provides a
versioned `SpiceQt` package and the `SpiceQt::spice-qt` target. Widgets and SPICE callbacks live on the GUI thread and use the
GLib default context integrated with Qt. The display copies pixels during the
callback, so paint events never access borrowed SPICE storage.

The initial renderer consumes software surfaces. The GLib API also exposes
DMA-BUF metadata and draw-completion signaling. An accelerated path needs EGL
import, format/modifier validation, draw acknowledgments after GPU consumption,
and testing with Qt's Wayland and X11 platform plugins. A protocol rewrite is
unnecessary for the initial console.

The VNC backend hands ownership of its socket and decoder to a worker thread.
A bounded input queue and a single replaceable frame snapshot bridge to Qt.
Shutdown interrupts the socket before joining the worker. QEMU's VNC server
can send an ExtendedDesktopSize notification without a usable screen record,
so the client requests the classic desktop-size notification for compatibility.
