// SPDX-License-Identifier: GPL-3.0-or-later
#include "spicebackend.h"

#include <QAbstractEventDispatcher>
#include <QClipboard>
#include <QGuiApplication>
#include <QMimeData>
#include <QPixmap>
#include <QEventLoop>
#include <QPointer>
#include <QTimer>
#include <cstring>
#include <unistd.h>

#pragma push_macro("signals")
#undef signals
#include <spice-client.h>
#include <spice/vd_agent.h>
#pragma pop_macro("signals")

namespace SpiceQt {

struct SpiceBackend::Session
{
    SpiceBackend &owner;
    OpenSocket openSocket;
    SpiceSession *client = spice_session_new();
    SpiceMainChannel *main = nullptr;
    SpiceInputsChannel *inputs = nullptr;
    SpiceChannel *display = nullptr;
    SpiceChannel *cursor = nullptr;
    bool relative = false;
    bool failed = false;
    bool shareEnabled = false;
    bool receivingClipboard = false;
    bool guestOffersText = false;
    bool hostOffersText = false;
    QMetaObject::Connection clipboardConnection;
    QMetaObject::Connection activationConnection;
    QImage frame;
    QRect pendingDamage;
    QSize lastResizeRequest;
    SpiceDisplayPrimary primary{};
    QTimer contextPump;
    QTimer frameUpdate;

    Session(SpiceBackend &owner, OpenSocket socket, const QString &sharedDirectory)
        : owner(owner), openSocket(std::move(socket)), shareEnabled(!sharedDirectory.isEmpty())
    {
        // Keep small SPICE updates together so writing the next rectangle
        // doesn't detach a full QImage for every display message.
        frameUpdate.setSingleShot(true);
        frameUpdate.setTimerType(Qt::PreciseTimer);
        frameUpdate.setInterval(8);
        QObject::connect(&frameUpdate, &QTimer::timeout, &owner, [this] {
            const QRect damage = pendingDamage;
            pendingDamage = {};
            emit this->owner.frameChanged(frame, damage);
        });
        if (!QAbstractEventDispatcher::instance()->inherits("QEventDispatcherGlib")) {
            QObject::connect(&contextPump, &QTimer::timeout, &owner, [] {
                for (int count = 0; count < 32 && g_main_context_iteration(nullptr, FALSE); ++count) {
                }
            });
            contextPump.start(10);
        }
        g_object_set(client, "enable-usbredir", FALSE, "enable-audio", TRUE, nullptr);
        const auto sharedPath = sharedDirectory.toUtf8();
        g_object_set(client, "shared-dir", sharedPath.isEmpty() ? nullptr : sharedPath.constData(), nullptr);
        g_signal_connect(client, "channel-new", G_CALLBACK(channelNew), this);
        spice_audio_get(client, nullptr);
        clipboardConnection = QObject::connect(QGuiApplication::clipboard(), &QClipboard::changed, &owner,
            [this](QClipboard::Mode mode) {
                if (mode == QClipboard::Clipboard && !receivingClipboard) {
                    guestOffersText = false;
                    publishClipboard();
                }
            });
        activationConnection = QObject::connect(qGuiApp, &QGuiApplication::applicationStateChanged, &owner,
            [this](Qt::ApplicationState state) {
                if (state == Qt::ApplicationActive)
                    publishClipboard();
            });
        g_signal_connect(client, "channel-destroy", G_CALLBACK(channelDestroyed), this);
    }

    ~Session()
    {
        QObject::disconnect(clipboardConnection);
        QObject::disconnect(activationConnection);
        GList *channels = spice_session_get_channels(client);
        for (GList *entry = channels; entry; entry = entry->next)
            g_signal_handlers_disconnect_by_data(entry->data, this);
        g_list_free(channels);
        g_signal_handlers_disconnect_by_data(client, this);
        spice_session_disconnect(client);
        g_object_unref(client);
    }

    void fail(const QString &message)
    {
        if (failed)
            return;
        failed = true;
        resetFrame();
        emit owner.statusChanged(QObject::tr("Disconnected"));
        emit owner.connectionError(message);
    }

    void resetFrame()
    {
        frameUpdate.stop();
        pendingDamage = {};
        primary = {};
        frame = {};
        emit owner.frameChanged(frame, {});
    }

    static bool clipboardActive()
    {
        return QGuiApplication::applicationState() == Qt::ApplicationActive;
    }

    static constexpr qsizetype clipboardLimit = 4 * 1024 * 1024;

    void publishClipboard()
    {
        if (!main || failed || !clipboardActive() ||
            !spice_main_channel_agent_test_capability(main, VD_AGENT_CAP_CLIPBOARD_BY_DEMAND))
            return;
        if (guestOffersText) {
            spice_main_channel_clipboard_selection_request(main, VD_AGENT_CLIPBOARD_SELECTION_CLIPBOARD,
                                                           VD_AGENT_CLIPBOARD_UTF8_TEXT);
            return;
        }

        const auto *data = QGuiApplication::clipboard()->mimeData();
        if (data && data->hasText() && !data->hasUrls()) {
            guint32 type = VD_AGENT_CLIPBOARD_UTF8_TEXT;
            spice_main_channel_clipboard_selection_grab(main, VD_AGENT_CLIPBOARD_SELECTION_CLIPBOARD, &type, 1);
            hostOffersText = true;
        } else if (hostOffersText) {
            spice_main_channel_clipboard_selection_release(main, VD_AGENT_CLIPBOARD_SELECTION_CLIPBOARD);
            hostOffersText = false;
        }
    }

    static void agentUpdated(SpiceMainChannel *, Session *self)
    {
        self->publishClipboard();
    }

    static gboolean clipboardGrab(SpiceMainChannel *, guint selection, const guint32 *types,
                                  guint count, Session *self)
    {
        if (selection != VD_AGENT_CLIPBOARD_SELECTION_CLIPBOARD)
            return FALSE;
        self->hostOffersText = false;
        self->guestOffersText = false;
        for (guint i = 0; i < count; ++i) {
            if (types[i] == VD_AGENT_CLIPBOARD_UTF8_TEXT) {
                self->guestOffersText = true;
                self->publishClipboard();
                return TRUE;
            }
        }
        return FALSE;
    }

    static gboolean clipboardRequest(SpiceMainChannel *channel, guint selection, guint type, Session *self)
    {
        if (selection != VD_AGENT_CLIPBOARD_SELECTION_CLIPBOARD || type != VD_AGENT_CLIPBOARD_UTF8_TEXT)
            return FALSE;
        if (!clipboardActive() || !self->hostOffersText)
            return FALSE;
        const auto *data = QGuiApplication::clipboard()->mimeData();
        if (!data || !data->hasText() || data->hasUrls())
            return FALSE;
        const auto bytes = data->text().toUtf8();
        if (bytes.size() > clipboardLimit)
            return FALSE;
        spice_main_channel_clipboard_selection_notify(channel, selection, type,
            reinterpret_cast<const guchar *>(bytes.constData()), bytes.size());
        return TRUE;
    }

    static void clipboardData(SpiceMainChannel *, guint selection, guint type, const guchar *bytes,
                              guint size, Session *self)
    {
        if (selection != VD_AGENT_CLIPBOARD_SELECTION_CLIPBOARD || type != VD_AGENT_CLIPBOARD_UTF8_TEXT ||
            !clipboardActive() || !self->guestOffersText || !bytes || size > clipboardLimit)
            return;
        self->receivingClipboard = true;
        QGuiApplication::clipboard()->setText(QString::fromUtf8(reinterpret_cast<const char *>(bytes), size));
        self->receivingClipboard = false;
    }

    static void clipboardRelease(SpiceMainChannel *, guint selection, Session *self)
    {
        if (selection == VD_AGENT_CLIPBOARD_SELECTION_CLIPBOARD)
            self->guestOffersText = false;
    }

    static void channelNew(SpiceSession *, SpiceChannel *channel, Session *self)
    {
        g_signal_connect(channel, "open-fd", G_CALLBACK(openChannel), self);
        int id = -1;
        g_object_get(channel, "channel-id", &id, nullptr);
        if (SPICE_IS_MAIN_CHANNEL(channel)) {
            self->main = SPICE_MAIN_CHANNEL(channel);
            g_signal_connect(channel, "channel-event", G_CALLBACK(channelEvent), self);
            g_signal_connect(channel, "main-mouse-update", G_CALLBACK(mouseMode), self);
            g_signal_connect(channel, "main-agent-update", G_CALLBACK(agentUpdated), self);
            g_signal_connect(channel, "main-clipboard-selection-grab", G_CALLBACK(clipboardGrab), self);
            g_signal_connect(channel, "main-clipboard-selection-request", G_CALLBACK(clipboardRequest), self);
            g_signal_connect(channel, "main-clipboard-selection", G_CALLBACK(clipboardData), self);
            g_signal_connect(channel, "main-clipboard-selection-release", G_CALLBACK(clipboardRelease), self);
        } else if (SPICE_IS_WEBDAV_CHANNEL(channel) && self->shareEnabled) {
            spice_channel_connect(channel);
        } else if (SPICE_IS_INPUTS_CHANNEL(channel)) {
            self->inputs = SPICE_INPUTS_CHANNEL(channel);
            spice_channel_connect(channel);
        } else if (SPICE_IS_DISPLAY_CHANNEL(channel) && id == 0) {
            self->display = channel;
            g_signal_connect(channel, "channel-event", G_CALLBACK(channelEvent), self);
            g_signal_connect(channel, "display-primary-create", G_CALLBACK(primaryCreated), self);
            g_signal_connect(channel, "display-invalidate", G_CALLBACK(invalidate), self);
            g_signal_connect(channel, "display-primary-destroy", G_CALLBACK(clearFrame), self);
            spice_channel_connect(channel);
        } else if (SPICE_IS_CURSOR_CHANNEL(channel) && id == 0) {
            self->cursor = channel;
            g_signal_connect(channel, "cursor-set", G_CALLBACK(cursorSet), self);
            g_signal_connect(channel, "cursor-hide", G_CALLBACK(cursorHide), self);
            g_signal_connect(channel, "cursor-reset", G_CALLBACK(cursorReset), self);
            spice_channel_connect(channel);
        }
    }

    static void channelDestroyed(SpiceSession *, SpiceChannel *channel, Session *self)
    {
        if (channel == reinterpret_cast<SpiceChannel *>(self->main))
            self->main = nullptr;
        if (channel == reinterpret_cast<SpiceChannel *>(self->inputs))
            self->inputs = nullptr;
        if (channel == self->display) {
            self->display = nullptr;
            clearFrame(channel, self);
        }
        if (channel == self->cursor) {
            self->cursor = nullptr;
            cursorReset(channel, self);
        }
        g_signal_handlers_disconnect_by_data(channel, self);
    }

    static void openChannel(SpiceChannel *channel, gint, Session *self)
    {
        int fd = self->openSocket();
        if (fd < 0) {
            if (channel == self->display || SPICE_IS_MAIN_CHANNEL(channel))
                self->fail(QObject::tr("Could not open a SPICE channel through the socket provider."));
            return;
        }
        spice_channel_open_fd(channel, fd);
    }

    static void channelEvent(SpiceChannel *channel, SpiceChannelEvent event, Session *self)
    {
        switch (event) {
        case SPICE_CHANNEL_OPENED:
            if (SPICE_IS_MAIN_CHANNEL(channel))
                emit self->owner.statusChanged(QObject::tr("Waiting for the guest display…"));
            break;
        case SPICE_CHANNEL_CLOSED:
        case SPICE_CHANNEL_ERROR_IO:
            self->fail(QObject::tr("The SPICE connection closed."));
            break;
        case SPICE_CHANNEL_ERROR_AUTH:
            self->fail(QObject::tr("SPICE authentication failed."));
            break;
        case SPICE_CHANNEL_ERROR_TLS:
            self->fail(QObject::tr("SPICE TLS negotiation failed."));
            break;
        case SPICE_CHANNEL_ERROR_CONNECT:
        case SPICE_CHANNEL_ERROR_LINK:
            self->fail(QObject::tr("Could not establish the SPICE connection."));
            break;
        default:
            break;
        }
    }

    static void mouseMode(SpiceMainChannel *channel, Session *self)
    {
        int mode = 0;
        g_object_get(channel, "mouse-mode", &mode, nullptr);
        self->relative = mode == SPICE_MOUSE_MODE_SERVER;
        emit self->owner.relativeChanged(self->relative);
    }

    static QImage::Format pixelFormat(int format)
    {
        switch (format) {
        case SPICE_SURFACE_FMT_32_xRGB:
        case SPICE_SURFACE_FMT_32_ARGB:
            return QImage::Format_RGB32;
        case SPICE_SURFACE_FMT_16_555:
            return QImage::Format_RGB555;
        case SPICE_SURFACE_FMT_16_565:
            return QImage::Format_RGB16;
        default:
            return QImage::Format_Invalid;
        }
    }

    static void primaryCreated(SpiceChannel *channel, gint format, gint width, gint height,
                               gint stride, gint, gpointer pixels, Session *self)
    {
        // The primary surface is identified by this signal, independently of
        // its numeric surface ID. Its storage is valid until primary-destroy.
        self->primary.format = static_cast<SpiceSurfaceFmt>(format);
        self->primary.width = width;
        self->primary.height = height;
        self->primary.stride = stride;
        self->primary.data = static_cast<guint8 *>(pixels);
        invalidate(channel, 0, 0, width, height, self);
    }

    static void invalidate(SpiceChannel *, gint x, gint y, gint width, gint height, Session *self)
    {
        const auto &primary = self->primary;
        if (self->failed || !primary.data)
            return;
        if (primary.width <= 0 || primary.height <= 0 || primary.width > 16384 || primary.height > 16384) {
            self->fail(QObject::tr("Unsupported SPICE framebuffer dimensions."));
            return;
        }
        auto format = pixelFormat(primary.format);
        if (format == QImage::Format_Invalid) {
            self->fail(QObject::tr("Unsupported SPICE framebuffer format."));
            return;
        }
        QRect damage(x, y, width, height);
        if (self->frame.size() != QSize(primary.width, primary.height) || self->frame.format() != format) {
            self->frame = QImage(primary.width, primary.height, format);
            if (self->frame.isNull()) {
                self->fail(QObject::tr("Could not allocate the guest framebuffer."));
                return;
            }
            damage = self->frame.rect();
            emit self->owner.statusChanged(QObject::tr("Connected"));
        }
        damage &= self->frame.rect();
        if (damage.isEmpty())
            return;
        const int bytes = self->frame.depth() / 8;
        for (int row = damage.top(); row <= damage.bottom(); ++row) {
            const auto *source = primary.data + qsizetype(row) * primary.stride;
            std::memcpy(self->frame.scanLine(row) + damage.x() * bytes,
                        source + damage.x() * bytes, damage.width() * bytes);
        }
        self->pendingDamage = (self->pendingDamage | damage) & self->frame.rect();
        if (!self->frameUpdate.isActive())
            self->frameUpdate.start();
    }

    static void clearFrame(SpiceChannel *, Session *self)
    {
        self->resetFrame();
    }

    static void cursorSet(SpiceChannel *, gint width, gint height, gint x, gint y,
                          gpointer pixels, Session *self)
    {
        if (pixels && width > 0 && height > 0 && width <= 512 && height <= 512) {
            const QImage image(static_cast<const uchar *>(pixels), width, height, QImage::Format_RGBA8888);
            emit self->owner.cursorChanged(QCursor(QPixmap::fromImage(image), x, y));
        }
    }

    static void cursorHide(SpiceChannel *, Session *self)
    {
        emit self->owner.cursorChanged(QCursor(Qt::BlankCursor));
    }

    static void cursorReset(SpiceChannel *, Session *self)
    {
        emit self->owner.cursorChanged(QCursor(Qt::ArrowCursor));
    }
};

SpiceBackend::SpiceBackend(QObject *parent) : Backend(parent) {}
SpiceBackend::~SpiceBackend() = default;

void SpiceBackend::attach(OpenSocket socket, const QString &sharedDirectory)
{
    stop();
    emit statusChanged(tr("Connecting…"));
    const int fd = socket();
    if (fd < 0) {
        emit statusChanged(tr("Disconnected"));
        emit connectionError(tr("Could not open the guest graphics socket."));
        return;
    }
    session = std::make_unique<Session>(*this, std::move(socket), sharedDirectory);
    if (!spice_session_open_fd(session->client, fd))
        session->fail(tr("Could not start the SPICE session."));
}

void SpiceBackend::flushInput()
{
    if (!session || !session->inputs)
        return;

    QEventLoop loop;
    QTimer::singleShot(250, &loop, &QEventLoop::quit);
    spice_channel_flush_async(SPICE_CHANNEL(session->inputs), nullptr,
        [](GObject *channel, GAsyncResult *result, gpointer data) {
            const std::unique_ptr<QPointer<QEventLoop>> pending(static_cast<QPointer<QEventLoop> *>(data));
            spice_channel_flush_finish(SPICE_CHANNEL(channel), result, nullptr);
            if (*pending)
                (*pending)->quit();
        }, new QPointer<QEventLoop>(&loop));
    loop.exec(QEventLoop::ExcludeUserInputEvents);
}

void SpiceBackend::stop()
{
    session.reset();
    emit frameChanged({}, {});
    emit relativeChanged(false);
    emit cursorChanged(QCursor(Qt::ArrowCursor));
    emit statusChanged(tr("Disconnected"));
}

void SpiceBackend::key(int scanCode, bool down, quint32)
{
    if (!session || !session->inputs)
        return;
    if (down)
        spice_inputs_channel_key_press(session->inputs, scanCode);
    else
        spice_inputs_channel_key_release(session->inputs, scanCode);
}

void SpiceBackend::pointer(QPoint position, QPoint delta, int buttons)
{
    if (!session || !session->inputs)
        return;
    if (session->relative)
        spice_inputs_channel_motion(session->inputs, delta.x(), delta.y(), buttons);
    else
        spice_inputs_channel_position(session->inputs, position.x(), position.y(), 0, buttons);
}

void SpiceBackend::button(int button, bool down, int buttons)
{
    if (!session || !session->inputs)
        return;
    if (down)
        spice_inputs_channel_button_press(session->inputs, button, buttons);
    else
        spice_inputs_channel_button_release(session->inputs, button, buttons);
}

void SpiceBackend::resizeGuest(QSize size)
{
    if (!session || !session->main || size.isEmpty() ||
        size == session->frame.size() || size == session->lastResizeRequest)
        return;

    auto *channel = session->main;
    gboolean agentConnected = FALSE;
    g_object_get(channel, "agent-connected", &agentConnected, nullptr);
    if (!agentConnected || !spice_main_channel_agent_test_capability(channel, VD_AGENT_CAP_MONITORS_CONFIG))
        return;

    // The SPICE monitor message omits displays that haven't been enabled.
    spice_main_channel_update_display(channel, 0, 0, 0, size.width(), size.height(), FALSE);
    spice_main_channel_update_display_enabled(channel, 0, TRUE, FALSE);
    if (spice_main_channel_send_monitor_config(channel))
        session->lastResizeRequest = size;
}

}
