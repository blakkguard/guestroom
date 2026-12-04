# Native viewer progress

Guestroom launches its own Qt 6 viewer executable. The `spice-qt` CMake
subproject can be built separately, and Qt applications can embed its
`SpiceQt::Console` widget with a `SpiceQt::SpiceBackend`. The backend must
outlive the widget. Use both on the Qt GUI thread and queue any session
restart requested by a SPICE signal handler so the callback can return first.

| Area | Status |
| --- | --- |
| SPICE display | Software framebuffer, damage updates, cursor shapes, channel attach and teardown |
| VNC display | LibVNCClient over local Unix FDs, raw framebuffer, desktop resize notifications, and QEMU extended keys with keysym fallback |
| Input | Click to capture, configurable release shortcut, focus-loss cleanup, absolute and relative SPICE motion, wheel, and Ctrl+Alt+Delete |
| Qt interface | Status, fullscreen, fit and actual size, screenshots, connection controls and preferences |
| Guest resolution | Opt-in request through a capable SPICE guest agent. Automatic VNC resize requests are pending. |
| Domain integration | Local system/session URI, name/UUID, protocol discovery, detached simultaneous consoles and restart detection when a guest transitions through a stopped state or gets a new domain ID |
| Shared folders and audio | SPICE WebDAV passes through explicitly selected paths and SPICE audio uses the GLib audio API. End-to-end guest WebDAV, playback and recording tests are pending. |
| Clipboard | Plain text through Qt and the SPICE guest agent while the viewer is focused. Native guest Wayland and end-to-end clipboard tests are pending. |
| Missing integration | Embedding inside the Python Guestroom UI, USB device selection and redirection, file transfer, multi-monitor, keyboard LED synchronization, and advanced guest-agent actions |
| Missing connection options | Remote SPICE/VNC URIs, `.vv` files, credentials UI, and remote TLS. The implemented connection paths use local Unix sockets. |
| Acceleration | SPICE GL/DMA-BUF is pending. The viewer reports an error for domains configured with graphics GL. |
| Relative input on Wayland | Relative deltas are derived from window pointer motion. Unbounded relative capture requires Wayland relative-pointer and pointer-lock integration. |

The packaged manager retains its existing start and last-window save behavior
and uses the local libvirt graphics ACL via `--attach`. The standalone viewer
also accepts `--spice-socket` and `--vnc-socket` for explicitly selected local
Unix sockets. It opens no display listeners.

## Verification

The opt-in CTest smoke tests start disposable diskless QEMU guests over private
Unix sockets. They check that SPICE and VNC render non-uniform firmware pixels
through the console, clear the display on disconnect and render again after
reattaching. Both tests passed in offscreen Qt, native Wayland, and XWayland. `readelf` and `ldd` verified
the viewer's direct and transitive ELF dependencies contain no GTK, GDK,
GTK-VNC or SPICE-Client-GTK libraries.

The libvirt session test could list the existing domains, but libvirt was
unable to execute QEMU for capability probing, so the transient guests never
started. End-to-end libvirt attachment, installed Linux and Windows guests,
guest agents, restart/suspend, and compositor input capture remain to be
tested on a host where those facilities are available.
