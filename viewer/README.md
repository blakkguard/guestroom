# Virtual Viewer Qt

Virtual Viewer Qt is a native Qt 6 viewer for local QEMU virtual machine
displays. It supports SPICE and VNC through libvirt or a local Unix socket.
This viewer originated in [Guestroom](https://github.com/blakkguard/guestroom).

## Build

You need a C++17 compiler, CMake 3.22 or later, pkg-config, Qt 6 Widgets and
Qt GUI private headers, libvirt, libvncclient, spice-client-glib 0.35 or later,
libwayland-client, wayland-protocols, and wayland-scanner.

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --parallel
cmake --install build --prefix ~/.local
```

## Use

Launch **Virtual Viewer Qt** to enter the name or UUID of a running local
domain, or specify it on the command line.

```sh
virtual-viewer-qt --attach --connect qemu:///session my-vm
virtual-viewer-qt --attach --connect qemu:///system --uuid YOUR-DOMAIN-UUID
```

Your user account needs permission to open the graphics console. Use
`--spice-socket PATH` or `--vnc-socket PATH` for a local socket. Click the guest
display to capture input and press **Shift+F12** to release it. SPICE features
such as clipboard sharing and guest resolution changes require a compatible
guest agent. Use software graphics for SPICE displays.

## Test

Configure with `-DGUESTROOM_VIEWER_SMOKE_TESTS=ON`, rebuild, then run
`ctest --test-dir build --output-on-failure`. These tests require
`qemu-system-x86_64` and its SPICE module, and use disposable diskless guests.

## License

[GNU General Public License, version 3](LICENSE)
