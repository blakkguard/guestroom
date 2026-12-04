# Keep the build system's OS identifier out of the binary package note.
%undefine _package_note_flags

Name:           guestroom
Version:        1.1.4
Release:        1
Summary:        Qt desktop manager for local virtual machines

License:        GPL-3.0-only AND HPND
URL:            https://github.com/blakkguard/guestroom
Source0:        %{url}/archive/refs/tags/v%{version}/%{name}-%{version}.tar.gz
ExclusiveArch:  x86_64

BuildRequires:  cmake
BuildRequires:  gcc
BuildRequires:  gcc-c++
BuildRequires:  make
BuildRequires:  /usr/bin/pkg-config
BuildRequires:  python3-devel
BuildRequires:  cmake(Qt6Widgets)
BuildRequires:  cmake(Qt6GuiPrivate)
BuildRequires:  pkgconfig(libvirt)
BuildRequires:  pkgconfig(libvncclient)
BuildRequires:  pkgconfig(spice-client-glib-2.0) >= 0.35
BuildRequires:  pkgconfig(wayland-client)
BuildRequires:  pkgconfig(wayland-protocols)
BuildRequires:  /usr/bin/wayland-scanner

Requires:       /usr/bin/curl
Requires:       /usr/bin/qemu-img
Requires:       /usr/bin/virsh
Requires:       /usr/bin/virt-clone
Requires:       /usr/bin/virt-install
Requires:       %{_libdir}/girepository-1.0/Libosinfo-1.0.typelib
Requires:       (libvirt-daemon-qemu or libvirt-daemon-driver-qemu)
Requires:       osinfo-db
Requires:       python3dist(pygobject)
Requires:       python3dist(libvirt-python)
Requires:       python3dist(pyqt6)
Requires:       (qemu-system-x86 or (qemu-ui-spice-core and /usr/bin/qemu-system-x86_64))
Requires:       libQt6Svg.so.6()(64bit)
Recommends:     edk2-ovmf
Recommends:     qt6-qtwayland

%description
Guestroom creates and manages local QEMU virtual machines in the user's
libvirt session. It includes an installer catalog, snapshots, optical media
management, and native Qt SPICE and VNC displays.

%prep
%autosetup

%build
cmake -S . -B build -DCMAKE_BUILD_TYPE=RelWithDebInfo \
    -DCMAKE_INSTALL_PREFIX="%{_prefix}" -DCMAKE_INSTALL_LIBDIR="%{_lib}" \
    -DCMAKE_C_FLAGS="%{optflags}" -DCMAKE_CXX_FLAGS="%{optflags}" \
    -DCMAKE_EXE_LINKER_FLAGS="${RPM_LD_FLAGS:-}"
cmake --build build --parallel %{?_smp_build_ncpus}

%install
DESTDIR="%{buildroot}" cmake --install build
install -Dm0755 packaging/bin/guestroom %{buildroot}%{_bindir}/guestroom
install -Dm0644 packaging/guestroom.desktop %{buildroot}%{_datadir}/applications/guestroom.desktop
install -Dm0644 -t %{buildroot}%{_prefix}/lib/guestroom/guestroom guestroom/*.py guestroom/*.qss guestroom/*.svg

%check
QT_QPA_PLATFORM=offscreen %{buildroot}%{_bindir}/guestroom-viewer --version | grep -Fx 'Guestroom Viewer %{version}'
%{python3} -c 'import ast, pathlib; [ast.parse(p.read_bytes(), filename=str(p)) for p in pathlib.Path("guestroom").glob("*.py")]'

%files
%license LICENSE debian/copyright
%doc README.md
%{_bindir}/guestroom
%{_bindir}/guestroom-viewer
%{_prefix}/lib/guestroom/
%{_datadir}/applications/guestroom.desktop
%{_datadir}/applications/guestroom-viewer.desktop
%{_datadir}/icons/hicolor/scalable/apps/guestroom.svg

%changelog
* Fri Dec 04 2026 Guestroom contributors - 1.1.4-1
- Build the managed console from the standalone Virtual Viewer Qt source.

* Fri Dec 04 2026 Guestroom contributors - 1.1.3-1
- Follow the desktop portal's light or dark preference in System appearance.

* Fri Dec 04 2026 Guestroom contributors - 1.1.2-1
- Batch SPICE display updates and provide recovery for SPICE GL guests.

* Fri Dec 04 2026 Guestroom contributors - 1.1-2
- Build an RPM without a distribution suffix and resolve dependencies by capability where available.
