"""Local virtual machine operations. Each worker owns its libvirt connection."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import uuid
import xml.etree.ElementTree as ET

import libvirt


URI = "qemu:///session"
FLATPAK = Path("/.flatpak-info").is_file()
HOST_COMMANDS = {"qemu-img", "virsh", "virt-clone", "virt-install", "xdg-user-dir"}
GUEST_AGENT_TARGET = "./devices/channel/target[@name='org.qemu.guest_agent.0']"
DATA = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "guestroom"
GIB = 1024 ** 3
MIB = 1024 ** 2


def command(*args):
    if FLATPAK and args[0] in HOST_COMMANDS:
        args = ("flatpak-spawn", "--host", "--watch-bus", *args)
    result = subprocess.run(args, capture_output=True, text=True, check=False)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or f"{args[0]} failed.")
    return result.stdout


def download_size(headers):
    """Read the content length of the last response, skipping redirects."""
    size = None
    success = False
    for line in headers.splitlines():
        if line.startswith(b"HTTP/"):
            fields = line.split()
            success = len(fields) >= 2 and fields[1].startswith(b"2")
            size = None
        elif line.lower().startswith(b"content-length:"):
            value = line.split(b":", 1)[1].strip()
            if success and value.isdigit():
                size = int(value)
    return size


def download_installer(url, destination, report):
    args = ("curl", "--fail", "--location", "--proto", "=https", "--proto-redir", "=https",
            "--silent", "--show-error", "--dump-header", "-", "--output", str(destination), url)
    with tempfile.TemporaryFile() as headers, tempfile.TemporaryFile() as errors:
        with subprocess.Popen(args, stdout=headers, stderr=errors) as process:
            while True:
                try:
                    received = destination.stat().st_size
                except FileNotFoundError:
                    received = 0
                response = os.pread(headers.fileno(), os.fstat(headers.fileno()).st_size, 0)
                report("Downloading installer", received, download_size(response))
                try:
                    code = process.wait(timeout=0.4)
                except subprocess.TimeoutExpired:
                    continue
                break
        if code:
            errors.seek(0)
            detail = errors.read().decode(errors="replace").strip()
            raise RuntimeError(f"Installer download failed.\n\n{detail}")


class Backend:
    def __enter__(self):
        try:
            self.connection = libvirt.open(URI)
        except libvirt.libvirtError as error:
            if FLATPAK:
                raise RuntimeError(
                    "Could not connect to the host libvirt session. Run "
                    "virsh -c qemu:///session list --all in a host terminal, "
                    "then reopen Guestroom."
                ) from error
            raise
        return self

    def __exit__(self, *exc):
        self.connection.close()

    def domain(self, key):
        return self.connection.lookupByUUIDString(key)

    def machines(self):
        states = {
            libvirt.VIR_DOMAIN_RUNNING: "Running",
            libvirt.VIR_DOMAIN_PAUSED: "Paused",
            libvirt.VIR_DOMAIN_SHUTDOWN: "Shutting down",
            libvirt.VIR_DOMAIN_CRASHED: "Crashed",
            libvirt.VIR_DOMAIN_PMSUSPENDED: "Suspended",
        }
        result = []
        for domain in self.connection.listAllDomains():
            state = domain.state()[0]
            label = states.get(state, "Powered off")
            if not domain.isActive() and domain.isPersistent() and domain.hasManagedSaveImage():
                label = "Saved"
            result.append((domain.UUIDString(), domain.name(), label))
        return sorted(result, key=lambda item: item[1].casefold())

    def previews(self, keys):
        previews = {}
        for key in keys:
            stream = self.connection.newStream()
            try:
                self.domain(key).screenshot(stream, 0)
                chunks = []
                while chunk := stream.recv(65536):
                    chunks.append(chunk)
                stream.finish()
                previews[key] = b"".join(chunks)
            except libvirt.libvirtError as error:
                stream.abort()
                if "no surface" in str(error).lower():
                    previews[key] = None
        return previews

    def create(self, name, source, mode, cpus, memory, storage, os_id, unattended=None, *,
               progress=None, keep_iso_in=None, delete_iso_on_eject=False):
        def report(stage, received=0, total=None):
            if progress is not None:
                progress(stage, received, total)

        DATA.mkdir(parents=True, exist_ok=True)
        key = str(uuid.uuid4())
        folder = DATA / key
        folder.mkdir()
        disk = folder / "disk.qcow2"
        try:
            if mode == "download":
                destination = folder / "installer.iso"
                if keep_iso_in is None:
                    download_installer(source, destination, report)
                    if delete_iso_on_eject:
                        (folder / "delete-installer-on-eject").touch()
                else:
                    library = Path(keep_iso_in)
                    library.mkdir(parents=True, exist_ok=True)
                    filename = re.sub(r"[^\w .-]", "-", name)[:80].strip(". ") or "Installer"
                    destination = library / f"{filename}-{key}.iso"
                    with tempfile.TemporaryDirectory(prefix=".guestroom-", dir=library) as temporary:
                        partial = Path(temporary) / "installer.iso"
                        download_installer(source, partial, report)
                        partial.rename(destination)
                source = str(destination)
            if mode == "image":
                report("Copying virtual disk")
                command("qemu-img", "convert", "-O", "qcow2", source, str(disk))

            report("Setting up virtual machine")
            disk_path = str(disk).replace(",", ",,")
            disk_option = f"path={disk_path},format=qcow2,bus=virtio"
            if mode != "image":
                disk_option += f",size={storage}"
            args = [
                "virt-install", "--connect", URI, "--name", name, "--uuid", key,
                "--memory", str(memory), "--vcpus", str(cpus), "--disk", disk_option,
                "--graphics", "spice,listen=none", "--network", "user,model=virtio",
                "--controller", "usb,model=qemu-xhci",
                "--channel", "spicevmc", "--channel",
                "spiceport,source.channel=org.spice-space.webdav.0,"
                "target.type=virtio,target.name=org.spice-space.webdav.0",
                "--channel", "unix,target.type=virtio,target.name=org.qemu.guest_agent.0",
                "--redirdev", "usb,type=spicevmc", "--redirdev", "usb,type=spicevmc",
                "--noautoconsole",
            ]
            args += ["--osinfo", os_id or "detect=on,require=off"]
            args += ["--import"] if mode == "image" else ["--cdrom", source]
            if unattended:
                username, password = unattended
                with tempfile.TemporaryDirectory(dir=folder if FLATPAK else None) as temporary:
                    password_file = Path(temporary) / "password"
                    with password_file.open("x", encoding="utf-8") as file:
                        file.write(password + "\n")
                    args += ["--unattended", f"user-login={username},"
                             f"user-password-file={password_file},admin-password-file={password_file}"]
                    command(*args)
            else:
                command(*args)
        except Exception:
            if not any(domain.UUIDString() == key for domain in self.connection.listAllDomains()):
                shutil.rmtree(folder)
            raise
        return key

    def clone(self, key, name):
        domain = self.domain(key)
        command("virt-clone", "--connect", URI, "--original", domain.name(),
                "--name", name, "--auto-clone")

    def delete(self, key, remove_storage):
        domain = self.domain(key)
        if domain.isActive():
            raise RuntimeError("Power off the machine before removing it.")
        root = ET.fromstring(domain.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE))
        disks = [
            Path(source.attrib["file"])
            for source in root.findall("./devices/disk[@device='disk']/source[@file]")
        ]
        own = (DATA / key).resolve()
        flags = libvirt.VIR_DOMAIN_UNDEFINE_MANAGED_SAVE | libvirt.VIR_DOMAIN_UNDEFINE_SNAPSHOTS_METADATA
        if root.find("os/nvram") is not None:
            flags |= libvirt.VIR_DOMAIN_UNDEFINE_NVRAM
        domain.undefineFlags(flags)
        if remove_storage:
            for disk in disks:
                if disk.resolve().is_relative_to(own):
                    disk.unlink(missing_ok=True)

    def power(self, key, action):
        domain = self.domain(key)
        if action == "start":
            if not domain.isActive():
                domain.create()
            elif domain.state()[0] == libvirt.VIR_DOMAIN_PAUSED:
                domain.resume()
            return
        if action == "shutdown":
            live = ET.fromstring(domain.XMLDesc(0))
            agent = live.find(GUEST_AGENT_TARGET)
            if agent is not None and agent.get("state") == "connected":
                domain.shutdownFlags(libvirt.VIR_DOMAIN_SHUTDOWN_GUEST_AGENT)
                return "Shutdown requested through the QEMU guest agent."
            domain.shutdownFlags(libvirt.VIR_DOMAIN_SHUTDOWN_ACPI_POWER_BTN)
            return "Power-button request sent. Open the display if the guest asks you to confirm shutdown."
        operations = {
            "restart": lambda: domain.reboot(0),
            "force": domain.destroy,
            "pause": domain.suspend,
            "resume": domain.resume,
            "save": lambda: domain.managedSave(0),
        }
        operations[action]()

    def save_if_running(self, key):
        domain = self.domain(key)
        if domain.state()[0] in (libvirt.VIR_DOMAIN_RUNNING, libvirt.VIR_DOMAIN_PAUSED):
            domain.managedSave(0)

    def details(self, key):
        domain = self.domain(key)
        xml = domain.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE)
        root = ET.fromstring(xml)
        live = ET.fromstring(domain.XMLDesc(0)) if domain.isActive() else root
        dvd = root.find("./devices/disk[@device='cdrom']")
        dvd_source = dvd.find("source") if dvd is not None else None
        if domain.isActive():
            live_source = live.find("./devices/disk[@device='cdrom']/source")
            if live_source is not None:
                dvd_source = live_source
        disk = root.find("./devices/disk[@device='disk']/source[@file]")
        capacity = None
        if disk is not None:
            try:
                capacity = domain.blockInfo(disk.get("file"))[0]
            except libvirt.libvirtError:
                if not domain.isActive():
                    try:
                        capacity = json.loads(command("qemu-img", "info", "--output=json",
                                                      disk.get("file")))["virtual-size"]
                    except (OSError, RuntimeError, KeyError, ValueError):
                        pass
        addresses = []
        guest_agent = live.find(GUEST_AGENT_TARGET)
        if guest_agent is not None and guest_agent.get("state") == "connected":
            try:
                for interface in domain.interfaceAddresses(libvirt.VIR_DOMAIN_INTERFACE_ADDRESSES_SRC_AGENT).values():
                    addresses.extend(addr["addr"] for addr in interface.get("addrs", [])
                                     if addr["addr"] not in ("127.0.0.1", "::1"))
            except libvirt.libvirtError:
                pass
        snapshots = []
        for snap in domain.listAllSnapshots():
            snapshot_id = snap.getName()
            label = snapshot_id
            if re.fullmatch(r"guestroom-[0-9a-f]{32}", snapshot_id):
                label = ET.fromstring(snap.getXMLDesc()).findtext("description") or snapshot_id
            snapshots.append((snapshot_id, label, snap.isCurrent()))
        agent = live.find("./devices/channel/target[@name='com.redhat.spice.0']")
        webdav = live.find("./devices/channel/target[@name='org.spice-space.webdav.0']")
        return {
            "name": domain.name(), "xml": xml, "active": bool(domain.isActive()),
            "memory": domain.maxMemory() // 1024, "cpus": int(root.findtext("vcpu", "1")),
            "capacity": capacity, "addresses": addresses, "snapshots": snapshots,
            "dvd": next((dvd_source.get(attr) for attr in ("file", "dev") if dvd_source.get(attr)), "")
                   if dvd_source is not None else "",
            "spice_gl": root.find("./devices/graphics[@type='spice']/gl[@enable='yes']") is not None,
            "legacy_usb": self.legacy_usb_controllers(root),
            "clipboard_agent": agent is not None and agent.get("state") == "connected",
            "share_channel": webdav is not None,
            "share_connected": webdav is not None and webdav.get("state") == "connected",
        }

    @staticmethod
    def legacy_usb_controllers(root):
        controllers = root.findall("./devices/controller[@type='usb']")
        return bool(controllers) and all(
            controller.get("index", "0") == "0"
            and controller.get("model") in {"ich9-ehci1", "ich9-uhci1", "ich9-uhci2", "ich9-uhci3", "piix3-uhci"}
            for controller in controllers
        )

    def upgrade_usb(self, key):
        domain = self.domain(key)
        if domain.isActive() or domain.hasManagedSaveImage():
            raise RuntimeError("Shut down the virtual machine before changing its USB controller.")
        root = ET.fromstring(domain.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE))
        if not self.legacy_usb_controllers(root):
            raise RuntimeError("This virtual machine does not use the standard legacy USB controller.")
        devices = root.find("devices")
        for controller in devices.findall("./controller[@type='usb']"):
            devices.remove(controller)
        ET.SubElement(devices, "controller", type="usb", index="0", model="qemu-xhci")
        for device in devices:
            address = device.find("./address[@type='usb']")
            if address is not None:
                device.remove(address)
        self.connection.defineXML(ET.tostring(root, encoding="unicode"))

    def configure(self, key, name, cpus, memory):
        domain = self.domain(key)
        root = ET.fromstring(domain.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE))
        old_name = domain.name()
        if name != old_name:
            if domain.isActive():
                raise RuntimeError("Power off the machine before renaming it.")
            domain.rename(name)
            root.find("name").text = name
        vcpu = root.find("vcpu")
        vcpu.text = str(cpus)
        vcpu.attrib.pop("current", None)
        for tag in ("memory", "currentMemory"):
            element = root.find(tag)
            if element is None:
                element = ET.SubElement(root, tag)
            element.set("unit", "MiB")
            element.text = str(memory)
        try:
            self.connection.defineXML(ET.tostring(root, encoding="unicode"))
        except Exception:
            if name != old_name:
                domain.rename(old_name)
            raise

    def use_software_graphics(self, key):
        domain = self.domain(key)
        root = ET.fromstring(domain.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE))
        accelerated_displays = root.findall("./devices/graphics[@type='spice']/gl[@enable='yes']")
        if not accelerated_displays:
            return
        for gl in accelerated_displays:
            gl.set("enable", "no")
            gl.attrib.pop("rendernode", None)
        for acceleration in root.findall("./devices/video/model[@type='virtio']/acceleration[@accel3d='yes']"):
            acceleration.set("accel3d", "no")
        self.connection.defineXML(ET.tostring(root, encoding="unicode"))

    def resize(self, key, capacity):
        domain = self.domain(key)
        disk = ET.fromstring(domain.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE)).find(
            "./devices/disk[@device='disk']/source[@file]")
        if disk is None:
            raise RuntimeError("This machine has no file-backed disk.")
        path = disk.get("file")
        if domain.isActive():
            if capacity <= domain.blockInfo(path)[0]:
                raise RuntimeError("Choose a larger capacity.")
            domain.blockResize(path, capacity, libvirt.VIR_DOMAIN_BLOCK_RESIZE_BYTES)
        else:
            # qemu-img refuses to shrink unless --shrink is explicitly passed.
            command("qemu-img", "resize", path, str(capacity))

    def media(self, key, path):
        if not path:
            return self.eject_media(key)
        domain = self.domain(key)
        root = ET.fromstring(domain.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE))
        devices = root.find("devices")
        dvd = devices.find("./disk[@device='cdrom']")
        active = domain.isActive()
        flags = libvirt.VIR_DOMAIN_AFFECT_CONFIG
        if active:
            flags |= libvirt.VIR_DOMAIN_AFFECT_LIVE
        if dvd is None:
            dvd = ET.SubElement(devices, "disk", type="file", device="cdrom")
            ET.SubElement(dvd, "driver", name="qemu", type="raw")
            used = {target.get("dev") for target in devices.findall("./disk/target")}
            target = next(("sd" + letter for letter in "abcdefghijklmnopqrstuvwxyz"
                           if "sd" + letter not in used), None)
            if target is None:
                raise RuntimeError("No optical drive target is available.")
            ET.SubElement(dvd, "target", dev=target, bus="sata")
            ET.SubElement(dvd, "readonly")
            operation = domain.attachDeviceFlags
        else:
            operation = domain.updateDeviceFlags
        for source in dvd.findall("source"):
            dvd.remove(source)
        block = Path(path).is_block_device()
        dvd.set("type", "block" if block else "file")
        ET.SubElement(dvd, "source", {"dev" if block else "file": path})
        if active:
            operation(ET.tostring(dvd, encoding="unicode"), flags)
        else:
            self.enable_optical_boot(root)
            self.connection.defineXML(ET.tostring(root, encoding="unicode"))

    @staticmethod
    def enable_optical_boot(root):
        boot = root.find("os")
        if boot is None or root.find("./devices/*/boot") is not None:
            return
        devices = boot.findall("boot")
        if not devices:
            ET.SubElement(boot, "boot", dev="hd")
        if not any(device.get("dev") == "cdrom" for device in devices):
            ET.SubElement(boot, "boot", dev="cdrom")
        menu = boot.find("bootmenu")
        if menu is None:
            menu = ET.SubElement(boot, "bootmenu")
        menu.set("enable", "yes")
        menu.attrib.setdefault("timeout", "5000")

    def eject_media(self, key):
        domain = self.domain(key)
        configurations = []
        if domain.isActive():
            configurations.append((0, libvirt.VIR_DOMAIN_AFFECT_LIVE))
        if domain.isPersistent():
            configurations.append((libvirt.VIR_DOMAIN_XML_INACTIVE, libvirt.VIR_DOMAIN_AFFECT_CONFIG))
        ejected = False
        for xml_flags, affect in configurations:
            root = ET.fromstring(domain.XMLDesc(xml_flags))
            for dvd in root.findall("./devices/disk[@device='cdrom'][source]"):
                source = dvd.find("source")
                # QEMU can leave an index on the source of an empty tray.
                if not (set(source.attrib) - {"index"} or len(source)):
                    continue
                dvd.remove(source)
                update_flags = affect
                if affect == libvirt.VIR_DOMAIN_AFFECT_LIVE:
                    update_flags |= libvirt.VIR_DOMAIN_DEVICE_MODIFY_FORCE
                domain.updateDeviceFlags(ET.tostring(dvd, encoding="unicode"), update_flags)
                ejected = True
                break

        folder = DATA / key
        marker = folder / "delete-installer-on-eject"
        installer = folder / "installer.iso"
        if marker.is_file():
            if installer.exists() and self.installer_in_use(installer):
                return "The optical drive was checked. The downloaded ISO is still used by a VM or snapshot."
            installer.unlink(missing_ok=True)
            marker.unlink(missing_ok=True)
            return "Downloaded installer ISO removed."
        return "Installation media ejected." if ejected else "The optical drive is already empty."

    def installer_in_use(self, path):
        for domain in self.connection.listAllDomains():
            configurations = []
            if domain.isActive():
                configurations.append(domain.XMLDesc(0))
            if domain.isPersistent():
                configurations.append(domain.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE))
                if domain.hasManagedSaveImage():
                    configurations.append(domain.managedSaveGetXMLDesc(0))
            configurations.extend(snapshot.getXMLDesc(0) for snapshot in domain.listAllSnapshots())
            for xml in configurations:
                sources = ET.fromstring(xml).findall(".//source[@file]")
                if any(Path(source.get("file")).resolve() == path.resolve() for source in sources):
                    return True
        return False

    def snapshot(self, key, action, name):
        domain = self.domain(key)
        if action == "create":
            xml = ET.Element("domainsnapshot")
            ET.SubElement(xml, "name").text = f"guestroom-{uuid.uuid4().hex}"
            ET.SubElement(xml, "description").text = name
            return domain.snapshotCreateXML(ET.tostring(xml, encoding="unicode")).getName()
        snapshot = domain.snapshotLookupByName(name)
        if action == "delete":
            if snapshot.numChildren():
                raise RuntimeError("Remove child snapshots first.")
            snapshot.delete()
        elif action == "revert":
            domain.revertToSnapshot(snapshot)

    def define(self, key, xml):
        root = ET.fromstring(xml)
        domain = self.domain(key)
        if root.tag != "domain" or root.findtext("uuid") != key or root.findtext("name") != domain.name():
            raise RuntimeError("Keep the domain name and UUID unchanged in the XML editor.")
        self.connection.defineXML(xml)

    def keys(self, key, names):
        command("virsh", "--connect", URI, "send-key", key, "--codeset", "linux", *names)

    def log(self, key):
        name = self.domain(key).name()
        cache = Path.home() / ".cache" if FLATPAK else Path(
            os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
        for base in (cache / "libvirt/qemu/log", Path("/var/log/libvirt/qemu")):
            try:
                return (base / f"{name}.log").read_text(errors="replace")
            except OSError:
                continue
        raise RuntimeError("No readable QEMU log exists for this machine.")

    def console(self, key, share):
        viewer = shutil.which("guestroom-viewer")
        if not viewer:
            raise RuntimeError("Build or install guestroom-viewer to open the guest display.")
        self.power(key, "start")
        args = [viewer, "--guestroom-window", "--connect", URI, "--attach", "--uuid", key]
        if share:
            args += ["--spice-shared-dir", share]
        return args
