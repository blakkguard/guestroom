# Guestroom

Guestroom is a Qt 6 desktop manager for local QEMU virtual machines on Linux. It uses the current user’s libvirt session, so machines already defined in `qemu:///session` also appear in Guestroom.

## Install

On an amd64 Linux system that uses APT, open a terminal in the directory containing the `.deb` package and run:

```sh
sudo apt install ./guestroom_1.0.4_amd64.deb
```

APT lists any additional packages it needs and asks for confirmation before installing them from your configured repositories.

Launch **Guestroom** from the application menu or run `guestroom`.

## Build from source

To build the `.deb` package on an APT-based system, run these commands from the repository root:

```sh
sudo apt install debhelper dpkg-dev python3
dpkg-buildpackage -us -uc -b
sudo apt install ../guestroom_1.0.4_amd64.deb
```

With the runtime dependencies installed, run `python3 -m guestroom` from the checkout to test source changes.

## Troubleshooting

If Guestroom does not open from the application menu, run `/usr/bin/guestroom` in a terminal in the same desktop session. Any Python traceback or Qt startup error will appear there.

If Guestroom cannot connect to libvirt or start a VM, check your user’s QEMU session:

```sh
virsh -c qemu:///session list --all
virsh -c qemu:///session domcapabilities
```

### Copy terminal output from a Wayland guest

If copying from a Wayland guest to the host fails, check that `spice-vdagent` is installed in the guest. Try running the terminal through XWayland. If you use Konsole, run this command inside the **guest** to open a separate window:

```sh
QT_QPA_PLATFORM=xcb konsole --separate
```

Select the output in the new Konsole window and press **Ctrl+Shift+C**. Paste into an app on the host using its usual paste shortcut. This setting applies to the new Konsole window for this session.

### Shut down without a guest desktop prompt

**Shut down** uses the QEMU guest agent when connected. Without the agent, Guestroom sends a virtual power-button event. The guest’s power settings determine whether it shuts down or displays a confirmation prompt.

To shut down without a prompt, open the guest desktop’s power settings and set the power-button action to **Shut down**. The setting’s name and location vary by desktop environment.

If you prefer agent-based shutdown, install `qemu-guest-agent` **inside the guest** using its package manager. If the guest uses SysVinit and provides an init script for the agent, run `sudo service qemu-guest-agent start`. If it uses systemd, run `sudo systemctl start qemu-guest-agent` if the service is not already running.

## Workflows

- Create a VM from a local installer, an HTTPS download, a catalog entry, or a copied virtual disk. You can also enter the path to readable physical installation media. The catalog shows one installer per release. It uses support dates when available and keeps the latest eligible release for distributions with incomplete lifecycle metadata. Publisher ISO links fill gaps in older libosinfo databases. Older installers and alternate editions can be added from a local ISO or HTTPS URL. For express installation, availability depends on the guest’s libosinfo install scripts and the installer media.
- Search the gallery or list, open a display, start, restart, shut down, pause, resume, save state, clone, and remove machines. Guestroom orders machines by most recently opened and fetches gallery previews from running guests.
- Choose whether to keep downloaded ISOs in the `Guestroom` subfolder of your Downloads directory or have Guestroom delete its temporary ISO when you eject it after installation. Use **Actions → Eject installation media** in the main window while the installer is waiting for the disc to be removed.
- Use **Preferences → Devices & Shares → Insert ISO…** to browse for an installer. On a powered-off VM with standard boot ordering, Guestroom enables the firmware boot menu and adds the optical drive as a fallback. Press **Shift+F12** in the guest display to release the mouse.
- Adjust CPU and memory, expand a file-backed disk, change optical media, view logs, edit and export domain XML, and toggle 3D acceleration. CPU, memory, and graphics updates apply on a new boot. After expanding a disk, resize the guest partition and filesystem if the guest requires it.
- Create, revert, and delete libvirt snapshots. Guestroom stores renamed snapshot labels locally so its names can change without changing QCOW2 snapshot identifiers.
- Use the separate virt-viewer display for full-screen mode, input, USB redirection, and SPICE guest integration. The guest needs `spice-vdagent` for clipboard and dynamic display integration.
- Use **Keep running after the display closes** to control whether closing the last successful display session saves the VM state. Configurations exported as XML can be used with libvirt tools. Copy the virtual disks separately for a complete offline backup.

Guestroom creates disks under `${XDG_DATA_HOME:-$HOME/.local/share}/guestroom`. The remove dialog can delete disk files inside the selected machine’s Guestroom directory. Disks for externally managed machines and clones generated by virt-clone are left on disk.

The [GNOME Boxes manual](https://gnome.pages.gitlab.gnome.org/gnome-boxes/) is the feature reference. Guestroom currently uses a separate display window and supports one shared folder per machine. Catalog availability depends on the installed libosinfo database and upstream URLs. Libvirt and guest support determine which snapshot, device, and display operations are available.

## Share a host folder with a guest

These steps cover Linux guests using SPICE.

1. On the **host**, select the VM and open **Preferences → Devices & Shares**. Click **Share Public** or choose another host folder. Reopen the guest display to apply the change. **Access share in guest…** shows the SPICE channel status and lets you copy the share address.
2. Inside the **guest**, install `spice-webdavd` if needed. If the guest uses APT, run:

   ```sh
   sudo apt install spice-webdavd
   ```

   If the service is disconnected and the guest uses systemd, run `sudo systemctl start spice-webdavd`. If the guest’s init system cannot start it as a service, run `sudo spice-webdavd -p 9843` and leave that terminal open while using the share.

3. In the **guest’s file manager**, press **Ctrl+L** and enter `webdav://127.0.0.1:9843/` in Dolphin or `dav://127.0.0.1:9843/` in Thunar or GNOME Files. If Thunar reports that the WebDAV location is unsupported, install `gvfs-backends` inside the guest. Keep the guest display open while using the share. **Home → Public** opens the guest’s own Public folder.
4. With the share open in Dolphin, choose **Add to Places** to open it from the sidebar later.

## License

Guestroom is licensed under the [GNU General Public License, version 3](LICENSE).
