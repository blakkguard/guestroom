// SPDX-License-Identifier: GPL-3.0-or-later
#include "vncbackend.h"

#include <QtEndian>
#include <rfb/rfbclient.h>
#include <fcntl.h>
#include <sys/socket.h>
#include <unistd.h>
#include <deque>
#include <csignal>
#include <pthread.h>
#include <mutex>
#include <thread>
#include <utility>

namespace {

int clientDataTag;

bool configureClient(rfbClient *client)
{
    rfbSetPixelFormatMsg pixelFormat{};
    pixelFormat.type = rfbSetPixelFormat;
    pixelFormat.format = client->format;
    pixelFormat.format.redMax = qToBigEndian(client->format.redMax);
    pixelFormat.format.greenMax = qToBigEndian(client->format.greenMax);
    pixelFormat.format.blueMax = qToBigEndian(client->format.blueMax);

    // QEMU can announce ExtendedDesktopSize without a usable screen record.
    // Request the classic size notification that does not carry a screen list.
    const rfbSetEncodingsMsg header{rfbSetEncodings, 0, qToBigEndian(quint16(3))};
    const quint32 encodings[] = {qToBigEndian(quint32(rfbEncodingRaw)),
                                 qToBigEndian(quint32(rfbEncodingNewFBSize)),
                                 qToBigEndian(quint32(rfbEncodingQemuExtendedKeyEvent))};
    return WriteToRFBServer(client, reinterpret_cast<const char *>(&pixelFormat), sz_rfbSetPixelFormatMsg) &&
        WriteToRFBServer(client, reinterpret_cast<const char *>(&header), sz_rfbSetEncodingsMsg) &&
        WriteToRFBServer(client, reinterpret_cast<const char *>(encodings), sizeof(encodings));
}

}

struct VncBackend::Session
{
    using Input = std::function<bool(rfbClient *)>;
    struct Frame {
        QImage image;
        QRect damage;
    };

    int interruptSocket;
    std::mutex mutex;
    std::deque<Input> input;
    Frame pending;
    QImage decoded;
    QRect damage;
    QString error;
    bool stopping = false;
    bool ready = false;
    bool announced = false;
    std::thread worker;

    Session(int socket, int interruptSocket)
        : interruptSocket(interruptSocket), worker([this, socket] { run(socket); }) {}

    ~Session()
    {
        {
            std::lock_guard lock(mutex);
            stopping = true;
        }
        shutdown(interruptSocket, SHUT_RDWR);
        worker.join();
        close(interruptSocket);
    }

    void send(Input event)
    {
        std::lock_guard lock(mutex);
        if (input.size() >= 2048) {
            error = QObject::tr("The VNC server could not keep up with input.");
            stopping = true;
            shutdown(interruptSocket, SHUT_RDWR);
            return;
        }
        input.push_back(std::move(event));
    }

    static Session &from(rfbClient *client)
    {
        return *static_cast<Session *>(rfbClientGetClientData(client, &clientDataTag));
    }

    static rfbBool allocate(rfbClient *client)
    {
        auto &self = from(client);
        if (client->width <= 0 || client->height <= 0 || client->width > 8192 || client->height > 8192)
            return FALSE;
        self.decoded = QImage(client->width, client->height, QImage::Format_RGB32);
        if (self.decoded.isNull())
            return FALSE;
        self.decoded.fill(Qt::black);
        client->frameBuffer = self.decoded.bits();
        self.damage = self.decoded.rect();
        return TRUE;
    }

    static void invalidate(rfbClient *client, int x, int y, int w, int h)
    {
        auto &self = from(client);
        self.damage |= QRect(x, y, w, h) & self.decoded.rect();
    }

    static void publish(rfbClient *client)
    {
        auto &self = from(client);
        if (self.damage.isEmpty())
            return;
        std::lock_guard lock(self.mutex);
        self.pending.image = self.decoded.copy();
        self.pending.damage |= self.damage;
        self.damage = {};
    }

    void reportError(const QString &message)
    {
        std::lock_guard lock(mutex);
        if (!stopping)
            error = message;
    }

    void run(int socket)
    {
        sigset_t blocked;
        sigemptyset(&blocked);
        sigaddset(&blocked, SIGPIPE);
        pthread_sigmask(SIG_BLOCK, &blocked, nullptr);
        rfbClient *client = rfbGetClient(8, 3, 4);
        if (!client) {
            close(socket);
            reportError(QObject::tr("Could not create a VNC client."));
            return;
        }
        client->sock = socket;
        if (!SetNonBlocking(socket)) {
            rfbClientCleanup(client);
            reportError(QObject::tr("Could not configure the VNC socket."));
            return;
        }
        client->listenSpecified = TRUE;
        client->readTimeout = 3;
        client->appData.shareDesktop = TRUE;
        client->format.redShift = 16;
        client->format.greenShift = 8;
        client->format.blueShift = 0;
        const uint32_t auth[] = {rfbNoAuth};
        SetClientAuthSchemes(client, auth, 1);
        client->MallocFrameBuffer = allocate;
        client->GotFrameBufferUpdate = invalidate;
        client->FinishedFrameBufferUpdate = publish;
        rfbClientSetClientData(client, &clientDataTag, this);
        if (!InitialiseRFBConnection(client)) {
            rfbClientCleanup(client);
            reportError(QObject::tr("Could not establish a VNC session through the local socket. "
                                    "Password and TLS authentication are unavailable."));
            return;
        }
        client->width = client->si.framebufferWidth;
        client->height = client->si.framebufferHeight;
        client->updateRect.x = client->updateRect.y = 0;
        client->updateRect.w = client->width;
        client->updateRect.h = client->height;
        client->isUpdateRectManagedByLib = TRUE;
        if (!allocate(client) || !configureClient(client) ||
            !SendFramebufferUpdateRequest(client, 0, 0, client->width, client->height, FALSE)) {
            rfbClientCleanup(client);
            reportError(QObject::tr("Could not initialize the VNC framebuffer."));
            return;
        }
        {
            std::lock_guard lock(mutex);
            ready = true;
        }
        while (true) {
            std::deque<Input> events;
            {
                std::lock_guard lock(mutex);
                if (stopping)
                    break;
                events.swap(input);
            }
            bool sent = true;
            for (const auto &event : events)
                sent = sent && event(client);
            const int readable = sent ? WaitForMessage(client, 16000) : -1;
            if (readable < 0 || (readable > 0 && !HandleRFBServerMessage(client))) {
                reportError(QObject::tr("The VNC connection closed."));
                break;
            }
        }
        rfbClientCleanup(client);
    }
};

VncBackend::VncBackend(QObject *parent) : Backend(parent)
{
    updates.setInterval(16);
    connect(&updates, &QTimer::timeout, this, &VncBackend::update);
}

VncBackend::~VncBackend() = default;

void VncBackend::attach(OpenSocket openSocket)
{
    stop();
    emit statusChanged(tr("Connecting…"));
    const int socket = openSocket();
    const int interrupt = socket >= 0 ? fcntl(socket, F_DUPFD_CLOEXEC, 0) : -1;
    if (interrupt < 0) {
        if (socket >= 0)
            close(socket);
        emit statusChanged(tr("Disconnected"));
        emit connectionError(tr("Could not open the guest graphics socket."));
        return;
    }
    session = std::make_unique<Session>(socket, interrupt);
    updates.start();
}

void VncBackend::stop()
{
    updates.stop();
    session.reset();
    wheel = 0;
    position = {};
    emit frameChanged({}, {});
    emit statusChanged(tr("Disconnected"));
}

void VncBackend::update()
{
    Session::Frame next;
    QString error;
    bool connected = false;
    {
        std::lock_guard lock(session->mutex);
        next = std::exchange(session->pending, {});
        error = session->error;
        connected = session->ready && !session->announced;
        session->announced |= connected;
    }
    if (!error.isEmpty()) {
        stop();
        emit connectionError(error);
        return;
    }
    if (connected)
        emit statusChanged(tr("Connected"));
    if (!next.image.isNull())
        emit frameChanged(next.image, next.damage);
}

void VncBackend::key(int scanCode, bool down, quint32 keysym)
{
    if (session) {
        // QEMU's RFB extension uses the high bit for extended set-1 codes.
        const quint32 qnum = (scanCode & 0x100) ? (scanCode & 0x7f) | 0x80 : scanCode;
        session->send([qnum, down, keysym](rfbClient *client) {
            if (SendExtendedKeyEvent(client, keysym, qnum, down))
                return true;
            return !keysym || SendKeyEvent(client, keysym, down);
        });
    }
}

void VncBackend::pointer(QPoint point, QPoint, int buttons)
{
    position = point;
    sendPointer(buttons);
}

void VncBackend::button(int number, bool down, int buttons)
{
    if (number == 4 || number == 5) {
        const int mask = 1 << (number - 1);
        wheel = down ? wheel | mask : wheel & ~mask;
    }
    sendPointer(buttons);
}

void VncBackend::sendPointer(int buttons)
{
    if (session) {
        session->send([point = position, mask = buttons | wheel](rfbClient *client) {
            return SendPointerEvent(client, point.x(), point.y(), mask);
        });
    }
}
