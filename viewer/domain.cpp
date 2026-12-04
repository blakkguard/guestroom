// SPDX-License-Identifier: GPL-3.0-or-later
#include "domain.h"

#include <QFile>
#include <QUuid>
#include <QXmlStreamReader>
#include <libvirt/libvirt.h>
#include <libvirt/virterror.h>
#include <stdexcept>
#include <cstring>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

namespace {

[[noreturn]] void domainError(const QString &context)
{
    const virError *error = virGetLastError();
    throw std::runtime_error((error && error->message
        ? context + QStringLiteral(": ") + QString::fromUtf8(error->message)
        : context).toStdString());
}

}

struct Domain::State
{
    virConnectPtr connection = nullptr;
    virDomainPtr domain = nullptr;
    QString protocol;
    unsigned graphicsIndex = 0;
    unsigned flags = 0;

    ~State()
    {
        if (domain)
            virDomainFree(domain);
        if (connection)
            virConnectClose(connection);
    }
};

Domain::Domain(const QString &uri, const QString &name, bool uuid, bool attach)
    : state(std::make_unique<State>())
{
    if (uri != QStringLiteral("qemu:///system") && uri != QStringLiteral("qemu:///session"))
        throw std::runtime_error("Use qemu:///system or qemu:///session for a local domain.");
    state->connection = virConnectOpen(uri.toUtf8().constData());
    if (!state->connection)
        domainError(QStringLiteral("Could not connect to libvirt"));
    virConnSetErrorFunc(state->connection, nullptr, [](void *, virErrorPtr) {});
    if (uuid || !QUuid::fromString(name).isNull())
        state->domain = virDomainLookupByUUIDString(state->connection, name.toUtf8().constData());
    if (!uuid && !state->domain)
        state->domain = virDomainLookupByName(state->connection, name.toUtf8().constData());
    if (!state->domain)
        domainError(QStringLiteral("Could not find the virtual machine"));
    const std::unique_ptr<char, decltype(&free)> xml(virDomainGetXMLDesc(state->domain, 0), &free);
    if (!xml)
        domainError(QStringLiteral("Could not read the virtual machine configuration"));
    QXmlStreamReader reader(QString::fromUtf8(xml.get()));
    if (reader.readNextStartElement() && reader.name() == u"domain") {
        while (reader.readNextStartElement()) {
            if (reader.name() != u"devices") {
                reader.skipCurrentElement();
                continue;
            }
            while (reader.readNextStartElement()) {
                if (reader.name() == u"graphics") {
                    const auto type = reader.attributes().value(u"type");
                    if (type == u"spice" || type == u"vnc") {
                        state->protocol = type.toString();
                        while (reader.readNextStartElement()) {
                            if (reader.name() == u"gl" && reader.attributes().value(u"enable") == u"yes")
                                throw std::runtime_error(
#if VIRTUAL_VIEWER_QT_GUESTROOM
                                    "This display uses SPICE GL. In Guestroom Preferences → Resources, "
                                    "choose Switch to software graphics. Then shut down and start the "
                                    "virtual machine to apply the change.");
#else
                                    "This display uses SPICE GL. Switch the virtual machine to "
                                    "software graphics, then shut down and start it.");
#endif
                            reader.skipCurrentElement();
                        }
                        break;
                    }
                    ++state->graphicsIndex;
                }
                reader.skipCurrentElement();
            }
            break;
        }
    }
    if (state->protocol.isEmpty())
        throw std::runtime_error("The virtual machine has no SPICE or VNC display.");
    state->flags = attach ? VIR_DOMAIN_OPEN_GRAPHICS_SKIPAUTH : 0;
}

Domain::~Domain() = default;

QString Domain::title() const
{
    return QString::fromUtf8(virDomainGetName(state->domain));
}

QString Domain::protocol() const
{
    return state->protocol;
}

int Domain::openGraphics() const
{
    return virDomainOpenGraphicsFD(state->domain, state->graphicsIndex, state->flags);
}

Domain::RunState Domain::runState() const
{
    int status = VIR_DOMAIN_NOSTATE;
    if (virDomainGetState(state->domain, &status, nullptr, 0) < 0) {
        const auto *error = virGetLastError();
        return error && error->code == VIR_ERR_NO_DOMAIN ? RunState::Stopped : RunState::Unavailable;
    }
    switch (status) {
    case VIR_DOMAIN_RUNNING:
    case VIR_DOMAIN_BLOCKED:
        return RunState::Running;
    case VIR_DOMAIN_PAUSED:
    case VIR_DOMAIN_PMSUSPENDED:
        return RunState::Suspended;
    case VIR_DOMAIN_SHUTDOWN:
        return RunState::ShuttingDown;
    case VIR_DOMAIN_SHUTOFF:
    case VIR_DOMAIN_CRASHED:
        return RunState::Stopped;
    default:
        return RunState::Unavailable;
    }
}

unsigned Domain::id() const
{
    return virDomainGetID(state->domain);
}

int openUnixSocket(const QString &path)
{
    const auto encoded = QFile::encodeName(path);
    sockaddr_un address{};
    address.sun_family = AF_UNIX;
    if (encoded.isEmpty() || encoded.contains('\0') || size_t(encoded.size()) >= sizeof(address.sun_path))
        return -1;
    std::memcpy(address.sun_path, encoded.constData(), encoded.size());
    const int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0)
        return -1;
    if (connect(fd, reinterpret_cast<const sockaddr *>(&address), sizeof(address)) == 0)
        return fd;
    close(fd);
    return -1;
}
