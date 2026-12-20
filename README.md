This app was created with Codex under the direction of Blakkguard.

# Guestroom

Guestroom is a Qt 6 app for creating and managing local QEMU virtual machines
on Linux. It uses your libvirt session (`qemu:///session`), so VMs already
defined there appear in Guestroom. Displays open in a separate native Qt
viewer with SPICE and VNC support.

## Install

Download an x86-64 Flatpak bundle or a compatible native `.deb` or `.rpm` package from [GitHub Releases](https://github.com/blakkguard/guestroom/releases/latest). Install native packages with your system’s package manager.

The Flatpak runs QEMU, libvirt, `virt-install`, `virt-clone`, and `qemu-img` on the host. Install those tools for your system and check the libvirt session before opening Guestroom for the first time.

```sh
virsh -c qemu:///session list --all
flatpak install --user ./Guestroom-x86_64.flatpak
```

The Flatpak can access files in your home directory for installers, disks
and shared folders. It has permission to run the host virtualization tools.

Launch **Guestroom** from the application menu. For a native installation, you can also run `guestroom`.

## Use Guestroom

- **Create a VM.** Choose **New machine** and select an installer from the
  catalog, an ISO on disk, an HTTPS download, a physical optical device, or
  an existing virtual disk to copy. Catalog and express-install availability
  depend on the installed libosinfo data and the installation media.
- **Manage a VM.** Select the VM in the gallery or list. Use **Open display**
  to open its console and **Actions** to manage power, eject installation
  media, clone, or remove it. Guestroom normally saves the VM state when its
  last display closes. Enable **Keep running after the display closes** in
  **Preferences → Resources** to keep it running.
- **Change hardware or media.** Use **Preferences → Resources** to adjust
  CPU, memory, or disk size, view the troubleshooting log, and
  edit or export libvirt XML. CPU and memory changes apply on the
  next boot. After expanding a disk, grow the partition and filesystem inside
  the guest if needed. Use **Preferences → Devices & Shares** to insert or
  eject media or manage the shared folder.
- **Take or restore a snapshot.** Select the intended VM and open
  **Preferences → Snapshots**. Reverting restores the VM to that point and
  discards changes made since the snapshot. Exporting libvirt XML saves the
  configuration. Copy the virtual disks separately for a full backup.

Guestroom stores the disks it creates under
`${XDG_DATA_HOME:-$HOME/.local/share}/guestroom`. The removal dialog can delete
disk files inside the selected VM's Guestroom directory. Externally managed
disks and disks created by `virt-clone` are left on disk.

### Use the display

Click inside the guest to capture input. Press **Shift+F12** to release it.
You can change that shortcut from the **Input** menu. Press **Shift+F11** to
toggle fullscreen. In fullscreen, move the pointer to the thin indicator at
the top to reveal the controls.

| Control | What it does |
| --- | --- |
| **Fit to window** | Scales the guest image to fit the viewer. |
| **Actual size** | Shows the image at its original size and adds scrollbars when it exceeds the visible area. |
| **Adjust guest resolution** | Asks a compatible SPICE guest agent to change the guest's display resolution as the viewer resizes. |
| **Save screenshot…** | Saves the guest display as a PNG. |

## Copy text between host and guest

On Linux, install `spice-vdagent` **inside the guest** and follow the guest
distribution's instructions to start its system daemon and desktop session
agent. The SPICE viewer exchanges plain text while its window has focus.
Copy a short line from each side and paste it on the other to test both
directions.

If you can paste into the guest but copying from a native Wayland app fails,
check the guest's clipboard integration. An agent that uses the X11 clipboard
relies on the guest compositor's XWayland clipboard bridge. Some compositors
allow writes through that bridge and restrict reads, which can produce
one-way clipboard sharing. [Example compositor issue](https://bugs.kde.org/show_bug.cgi?id=510225)

In a terminal inside the guest, run `printf '%s\n' "$XDG_SESSION_TYPE"` to
identify the desktop session. If it reports `wayland`, use a `spice-vdagent`
build with native clipboard support for the guest compositor. For example,
`wayland-info | grep ext_data_control_manager_v1` checks for the protocol
used by the [Wayland-native SPICE agent proposal](https://gitlab.freedesktop.org/spice/linux/vd_agent/-/merge_requests/57).
After updating the agent, restart the guest and test again. If a compatible
agent is unavailable, an X11 session inside the guest can provide clipboard
sharing on desktops that offer one.

## Share a host folder with a guest

These steps apply to Linux guests using SPICE. Each VM can share one host folder.

1. On the **host**, select the VM and open **Preferences → Devices & Shares**.
   Choose **Share Public**, if available, or **Choose folder…**. Reopen the
   guest display to apply the change.
2. Inside the **guest**, install `spice-webdavd` using its package manager.
   If the service is disconnected on a systemd guest, run
   `sudo systemctl start spice-webdavd`. On a SysVinit guest without an init
   script for it, run `sudo spice-webdavd -p 9843` and leave the terminal open
   while using the share.
3. Open **Access share in guest…** in Guestroom to check the connection and
   copy the address for your file manager. Inside the guest, press **Ctrl+L**
   in the file manager and paste or type the address.

   | Guest file manager | Address |
   | --- | --- |
   | GNOME Files or Thunar | `dav://127.0.0.1:9843/` |
   | Dolphin | `webdav://127.0.0.1:9843/` |

   If Thunar reports that the WebDAV location is unsupported, install
   `gvfs-backends` **inside the guest**. Keep the guest display open while
   using the share.

## Troubleshooting

- **Guestroom fails to launch.** Run `guestroom` in a terminal in the same
  desktop session to see startup errors.
- **Guestroom cannot list or start VMs.** Check the local libvirt connection
  with `virsh -c qemu:///session list --all` and
  `virsh -c qemu:///session domcapabilities`.
- **The display uses SPICE GL.** Open **Preferences → Resources** and choose
  **Switch to software graphics**. Fully shut down and start the VM to
  apply the change.
- **Shut down prompts for confirmation in the guest.** Guestroom uses the
  QEMU guest agent when connected and otherwise sends a virtual power-button
  event. Set the guest desktop's power-button action to **Shut down**, or
  install and start `qemu-guest-agent` inside the guest.

## Build and test

To build the viewer, install a C++17 compiler, CMake 3.22 or later, pkg-config, Qt 6 Widgets and Qt GUI private headers, libvirt, libvncclient, spice-client-glib 0.35 or later, libwayland-client, wayland-protocols, and wayland-scanner. Install development headers where your system packages them separately.

To run Guestroom from source, install Python 3.9 or later, PyQt6 6.5 or later with Qt SVG support, the Python libvirt bindings, PyGObject with the libosinfo 1.0 introspection data, osinfo-db, QEMU with SPICE support, libvirt’s QEMU driver and client tools, `virt-install`, `virt-clone`, `qemu-img`, and `curl`. Build the viewer and put it on your path for the launch:

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --parallel
PATH="$PWD/build:$PATH" python3 -m guestroom
```

To build a `.deb`, install the additional tooling in [`debian/control`](debian/control) on a system with `dpkg-buildpackage`, then run `dpkg-buildpackage -us -uc -b` from the repository root. The package is written to the parent directory.

For the viewer smoke tests, enable `GUESTROOM_VIEWER_SMOKE_TESTS` at configure
time, rebuild, and run `ctest --test-dir build --output-on-failure`. The tests
need `qemu-system-x86_64`, QEMU's SPICE module, and permission to create local
Unix sockets. They exercise SPICE and VNC rendering and reconnection with
disposable diskless guests.

### Standalone viewer

The viewer is developed in [Virtual Viewer Qt](https://github.com/blakkguard/virtual-viewer-qt).
Guestroom builds its managed viewer from the snapshot in `viewer/`.
`viewer/UPSTREAM` records the upstream commit.

Launch **Guestroom Viewer** to enter the name or UUID of a running local
domain, or run:

```sh
guestroom-viewer --attach --connect qemu:///session my-vm
guestroom-viewer --attach --connect qemu:///system --uuid YOUR-DOMAIN-UUID
```

Your account needs permission to open the domain's graphics console.
See the [viewer architecture](docs/viewer-architecture.md) for implementation
details.

### Flatpak build

With Flathub configured, build the x86-64 bundle from the repository root.

```sh
flatpak-builder --user --install-deps-from=flathub --default-branch=stable \
    --force-clean --state-dir=build/flatpak-state --repo=build/flatpak-repo build/flatpak \
    packaging/flatpak/io.github.blakkguard.Guestroom.json
mkdir -p dist
flatpak build-bundle --runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo \
    build/flatpak-repo dist/Guestroom-x86_64.flatpak io.github.blakkguard.Guestroom stable
```

## License

[GNU General Public License, version 3](LICENSE)
