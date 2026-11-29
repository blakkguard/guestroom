"""Select one stable installer per supported OS release."""

from datetime import date
import platform
import re
from urllib.parse import urlsplit

from .backend import GIB, MIB


# Corrections for missing or extended lifecycle dates in osinfo-db.
# Ubuntu dates reflect standard security maintenance.
SUPPORT_END = {
    "ubuntu18.04": "2023-05-31",
    "ubuntu20.04": "2025-05-31",
    "ubuntu22.04": "2027-05-31",
    "ubuntu24.04": "2029-05-31",
    "ubuntu26.04": "2031-05-31",
    "almalinux8": "2029-05-31",
    "almalinux9": "2032-05-31",
    "almalinux10": "2035-05-31",
    "opensuse15.5": "2024-12-31",
    "opensuse15.6": "2026-04-30",
    "ucs5.0": "2026-02-05",
    "ucs4.4": "2023-04-30",
    "trisquel11": "2027-06-01",
}

# The installed osinfo-db can predate these releases. Prefer its entries when
# available. Fedora fallback entries expire after a conservative one-year window.
FEDORA_MIRRORS = "https://download.fedoraproject.org/pub/fedora/linux/releases"
FEDORA_FALLBACK = (
    (44, "1.7", "2026-04-28", "2027-04-28"),
    (45, "1.4", "2026-11-03", "2027-11-03"),
)
EXCLUDED_RELEASES = {
    "almalinux-kitten10", "circle8.4", "circle8.5", "clearlinux", "debiantesting",
    "haikur1beta4", "haikur1beta5", "hyperbola03", "trisquel10",
}

# These families have known release windows. An undated old database entry
# should not return when its replacement expires.
REQUIRE_LIFECYCLE = {"fedora", "nixos", "netbsd", "ol", "opensuse", "pureos", "ucs"}

# Publisher media for supported branches missing from older osinfo-db versions.
# Each row gives the OS ID, label, first and last catalog dates, and ISO URL.
X86_64_INSTALLERS = (
    ("alpinelinux3.22", "Alpine Linux 3.22", "2026-11-05", "2027-05-01",
     "https://dl-cdn.alpinelinux.org/alpine/v3.22/releases/x86_64/alpine-standard-3.22.8-x86_64.iso"),
    ("alpinelinux3.23", "Alpine Linux 3.23", "2026-11-05", "2027-11-01",
     "https://dl-cdn.alpinelinux.org/alpine/v3.23/releases/x86_64/alpine-standard-3.23.8-x86_64.iso"),
    ("alpinelinux3.24", "Alpine Linux 3.24", "2026-11-05", "2028-06-01",
     "https://dl-cdn.alpinelinux.org/alpine/v3.24/releases/x86_64/alpine-standard-3.24.4-x86_64.iso"),
    ("freebsd14.5", "FreeBSD 14.5", "2026-09-08", "2027-06-30",
     "https://download.freebsd.org/releases/ISO-IMAGES/14.5/FreeBSD-14.5-RELEASE-amd64-disc1.iso"),
    ("freebsd15.1", "FreeBSD 15.1", "2026-06-16", "2027-03-31",
     "https://download.freebsd.org/releases/ISO-IMAGES/15.1/FreeBSD-15.1-RELEASE-amd64-disc1.iso"),
    ("haikur1beta6", "Haiku R1/Beta6", "2026-08-26", None,
     "https://ftp.osuosl.org/pub/haiku/r1beta6/haiku-r1beta6-x86_64-anyboot.iso"),
    ("netbsd10.2", "NetBSD 10.2", "2026-09-15", None,
     "https://cdn.netbsd.org/pub/NetBSD/NetBSD-10.2/images/NetBSD-10.2-amd64.iso"),
    ("netbsd11.1", "NetBSD 11.1", "2026-11-02", None,
     "https://cdn.netbsd.org/pub/NetBSD/NetBSD-11.1/images/NetBSD-11.1-amd64.iso"),
    ("openbsd7.9", "OpenBSD 7.9", "2026-05-18", "2027-04-30",
     "https://cdn.openbsd.org/pub/OpenBSD/7.9/amd64/install79.iso"),
    ("openbsd8.0", "OpenBSD 8.0", "2026-10-16", "2027-10-31",
     "https://cdn.openbsd.org/pub/OpenBSD/8.0/amd64/install80.iso"),
    ("ol8.10", "Oracle Linux 8.10", "2024-06-01", "2029-07-31",
     "https://yum.oracle.com/ISOS/OracleLinux/OL8/u10/x86_64/OracleLinux-R8-U10-x86_64-dvd.iso"),
    ("ol9.9", "Oracle Linux 9.9", "2026-11-29", "2032-06-30",
     "https://yum.oracle.com/ISOS/OracleLinux/OL9/u9/x86_64/OracleLinux-R9-U9-x86_64-dvd.iso"),
    ("ol10.3", "Oracle Linux 10.3", "2026-11-29", "2035-06-30",
     "https://yum.oracle.com/ISOS/OracleLinux/OL10/u3/x86_64/OracleLinux-R10-U3-x86_64-dvd.iso"),
    ("opensusetumbleweed", "openSUSE Tumbleweed", "2026-11-27", None,
     "https://download.opensuse.org/tumbleweed/iso/openSUSE-Tumbleweed-DVD-x86_64-Current.iso"),
    ("trisquel12", "Trisquel 12 LTS", "2026-04-11", "2029-05-31",
     "https://cdimage.trisquel.info/trisquel-images/trisquel_12.0_amd64.iso"),
)

# One mainstream desktop image per distribution, independent of whether the
# host's libosinfo database recognizes that distribution.
DESKTOP_INSTALLERS = (
    ("antix26.1", "antiX 26.1", "2026-09-29", None,
     "https://downloads.sourceforge.net/project/antix-linux/Final/antiX-26.1/antiX-26.1_x64-full.iso"),
    ("cachyos", "CachyOS", "2026-11-23", None,
     "https://iso.cachyos.org/desktop/261123/cachyos-desktop-linux-261123.iso"),
    ("endeavouros", "EndeavourOS", "2026-08-15", None,
     "https://ftp.belnet.be/mirror/endeavouros/iso/EndeavourOS_Titan-Nova-2026.08.15.iso"),
    ("kalilinux", "Kali Linux 2026.3", "2026-10-26", None,
     "https://cdimage.kali.org/kali-images/kali-2026.3/kali-linux-2026.3-installer-amd64.iso"),
    ("kdeneon", "KDE neon User Edition", "2026-10-25", None,
     "https://files.kde.org/neon/images/desk/user/20261025-1825/neon-user-desk-20261025-1825.iso"),
    ("kubuntu26.04", "Kubuntu 26.04.1 LTS", "2026-08-27", "2029-04-30",
     "https://cdimage.ubuntu.com/kubuntu/releases/26.04/release/kubuntu-26.04.1-desktop-amd64.iso"),
    ("linuxmint22.3", "Linux Mint 22.3 Cinnamon", "2026-01-11", "2029-04-30",
     "https://mirrors.edge.kernel.org/linuxmint/stable/22.3/linuxmint-22.3-cinnamon-64bit.iso"),
    ("manjaro", "Manjaro KDE Plasma", "2026-08-12", None,
     "https://download.manjaro.org/kde/26.1.0/manjaro-kde-26.1.0-260812-linux71.iso"),
    ("mxlinux25.3", "MX Linux 25.3 Xfce", "2026-11-15", None,
     "https://downloads.sourceforge.net/project/mx-linux/Snapshots/MX-25.3_November_x64.iso"),
    ("nobara44", "Nobara 44", "2026-10-13", None,
     "https://nobara-images.nobaraproject.org/Nobara-44-Official-2026-10-13.iso"),
    ("popos26.04", "Pop!_OS 26.04 LTS (COSMIC)", "2026-11-29", None,
     "https://iso.pop-os.org/26.04/amd64/generic/8/pop-os_26.04_amd64_generic_8.iso"),
    ("solus4.9", "Solus 4.9 Budgie", "2026-04-18", None,
     "https://downloads.getsol.us/isos/2026-04-18/Solus-Budgie-Release-2026-04-18.iso"),
    ("tuxedoos", "TUXEDO OS", "2026-10-19", None,
     "https://os.tuxedocomputers.com/TUXEDO-OS_current.iso"),
    ("voidlinux", "Void Linux Xfce", "2025-02-02", None,
     "https://repo-default.voidlinux.org/live/current/void-live-x86_64-20250202-xfce.iso"),
    ("zorin18", "Zorin OS 18.1 Core", "2026-04-15", "2029-06-01",
     "https://mirror.kumi.systems/zorinos/18/Zorin-OS-18.1-Core-64-bit.iso"),
)

# Use the official stable point image even when osinfo-db predates its release.
DEBIAN_STABLE_MEDIA = {
    "x86_64": "amd64",
    "aarch64": "arm64",
}

MULTIARCH_INSTALLERS = (
    ("nixos-26.05", "NixOS 26.05", "2026-05-30", "2026-12-31",
     "https://channels.nixos.org/nixos-26.05/latest-nixos-graphical-{arch}-linux.iso"),
    ("opensuse16.0", "openSUSE Leap 16.0", "2025-10-01", "2027-10-31",
     "https://download.opensuse.org/distribution/leap/16.0/offline/Leap-16.0-offline-installer-{arch}.install.iso"),
    ("opensuse16.1", "openSUSE Leap 16.1", "2026-11-03", "2028-11-30",
     "https://download.opensuse.org/distribution/leap/16.1/offline/Leap-16.1-offline-installer-{arch}.install.iso"),
)


def media_url(os, arch):
    preferred = ("desktop", "workstation", "gnome", "live", "everything", "universal",
                 "server", "minimal", "netinst")
    if os.get_distro() == "rocky":
        preferred = ("everything", *preferred)
    candidates = []
    for media in os.get_media_list().get_elements():
        url = media.get_url()
        if media.get_architecture() != arch or not url:
            continue
        parts = urlsplit(url)
        path = parts.path.lower()
        if parts.scheme != "https" or not parts.hostname or not path.endswith(".iso"):
            continue
        if parts.hostname.startswith(("archive.", "old-releases.", "vault.")):
            continue
        if set(path.split("/")) & {"archive", "daily-live", "nightly", "testing", "test", "vault"}:
            continue
        variant = media.get_param_value("variant")
        rank = preferred.index(variant) if variant in preferred else len(preferred)
        candidates.append((rank, url))
    return min(candidates)[1] if candidates else None


def catalog(today=None):
    today = (today or date.today()).isoformat()
    arch = platform.machine()
    releases = {}
    ineligible = set()
    undated = {}
    try:
        import gi
        from gi.repository.GLib import Error as GLibError

        gi.require_version("Libosinfo", "1.0")
        from gi.repository import Libosinfo
        loader = Libosinfo.Loader()
        loader.process_default_path()
        systems = loader.get_db().get_os_list().get_elements()
    except (ImportError, ValueError):
        systems = []
    except GLibError:
        systems = []

    for os in systems:
        key = os.get_short_id()
        if not key or key in EXCLUDED_RELEASES:
            continue
        if key == "debian12" and arch in DEBIAN_STABLE_MEDIA and today >= "2026-11-21":
            continue
        status = os.get_release_status().value_nick
        released = os.get_release_date_string()
        end = SUPPORT_END.get(key, os.get_eol_date_string())
        if (released and released > today) or status not in ("released", "rolling") or (end and today > end):
            ineligible.add(key)
            continue
        distro = os.get_distro()
        unconfirmed = not end and status != "rolling"
        if unconfirmed and distro in REQUIRE_LIFECYCLE and key != "pureos11":
            continue
        url = media_url(os, arch)
        if not url:
            continue
        resources = {item.get_architecture(): item for item in os.get_recommended_resources().get_elements()}
        recommended = resources.get(arch) or resources.get("all")
        entry = (
            os.get_name(), key, url,
            max(1, recommended.get_n_cpus()) if recommended else 2,
            max(512, recommended.get_ram() // MIB) if recommended else 2048,
            max(8, (recommended.get_storage() + GIB - 1) // GIB) if recommended else 20,
        )

        if unconfirmed:
            version = tuple(int(part) for part in re.findall(r"[0-9]+", os.get_version() or ""))
            # Keep one current candidate when osinfo-db lacks lifecycle data.
            family = distro or key
            order = version, released or "", key
            if family not in undated or order > undated[family][0]:
                undated[family] = order, entry
        else:
            releases[key] = entry

    for _, entry in undated.values():
        releases[entry[1]] = entry

    extra_installers = ()
    if arch in ("x86_64", "aarch64"):
        extra_installers += MULTIARCH_INSTALLERS
    if arch == "x86_64":
        extra_installers += X86_64_INSTALLERS + DESKTOP_INSTALLERS
    for key, name, start, end, url in extra_installers:
        if key not in ineligible and start <= today and (end is None or today <= end):
            defaults = (4, 8192, 50) if key == "cachyos" else (2, 4096, 40)
            releases.setdefault(key, (name, "", url.format(arch=arch), *defaults))

    if arch in DEBIAN_STABLE_MEDIA and "2026-11-21" <= today <= "2030-06-30":
        deb_arch = DEBIAN_STABLE_MEDIA[arch]
        url = (f"https://cdimage.debian.org/debian-cd/current/{deb_arch}/iso-cd/"
               f"debian-13.8.0-{deb_arch}-netinst.iso")
        os_id = releases["debian13"][1] if "debian13" in releases else ""
        releases["debian13"] = ("Debian 13.8", os_id, url, 2, 4096, 40)

    if arch in ("x86_64", "aarch64"):
        for version, build, start, end in FEDORA_FALLBACK:
            key = f"fedora{version}"
            if key not in ineligible and start <= today <= end:
                url = (f"{FEDORA_MIRRORS}/{version}/Workstation/{arch}/iso/"
                       f"Fedora-Workstation-Live-{version}-{build}.{arch}.iso")
                releases.setdefault(key, (f"Fedora {version}", "", url, 2, 4096, 40))
    if (arch == "x86_64" and "ubuntu26.04" not in ineligible
            and "2026-08-27" <= today <= SUPPORT_END["ubuntu26.04"]):
        url = "https://releases.ubuntu.com/26.04/ubuntu-26.04.1-desktop-amd64.iso"
        releases.setdefault("ubuntu26.04", ("Ubuntu 26.04 LTS", "", url, 2, 4096, 40))
    if (arch == "x86_64" and "pureos11" not in ineligible and today >= "2026-05-20"
            and not any(key.startswith("pureos") for key in releases)):
        url = ("https://storage.puri.sm/pureos/images/crimson/2026.05/gnome/"
               "pureos-11-gnome-live-20260515_amd64.iso")
        releases["pureos11"] = ("PureOS 11", "", url, 2, 4096, 20)

    result = []
    seen_names = set()
    seen_urls = set()
    for entry in sorted(releases.values(), key=lambda item: (item[0].casefold(), item[2])):
        name = entry[0].casefold()
        url = entry[2]
        if name not in seen_names and url not in seen_urls:
            result.append(entry)
            seen_names.add(name)
            seen_urls.add(url)
    return result
