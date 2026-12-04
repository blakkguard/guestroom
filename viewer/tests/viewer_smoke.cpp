// SPDX-License-Identifier: GPL-3.0-or-later
#include "console.h"
#include "domain.h"
#include "spicebackend.h"
#include "vncbackend.h"

#include <QApplication>
#include <QFileInfo>
#include <QProcess>
#include <QScrollArea>
#include <QScrollBar>
#include <QTemporaryDir>
#include <QTimer>
#include <exception>

int main(int argc, char **argv)
{
    QApplication app(argc, argv);
    if (argc != 3 && argc != 4)
        return 2;

    const bool viaLibvirt = argc == 4;
    std::shared_ptr<Domain> domain;
    if (viaLibvirt) {
        try {
            domain = std::make_shared<Domain>(QString::fromLocal8Bit(argv[1]), QString::fromLocal8Bit(argv[3]), false, true);
            if (domain->protocol() != QString::fromLocal8Bit(argv[2]))
                return 2;
        } catch (const std::exception &error) {
            qWarning().noquote() << error.what();
            return 2;
        }
    }

    QTemporaryDir directory;
    if (!directory.isValid())
        return 2;
    const bool useVnc = QByteArray(argv[2]) == "vnc";
    const QString socket = directory.filePath(QStringLiteral("display.sock"));
    QStringList graphics = useVnc
        ? QStringList{QStringLiteral("-vga"), QStringLiteral("std"),
                      QStringLiteral("-vnc"), QStringLiteral("unix:") + socket}
        : QStringList{QStringLiteral("-vga"), QStringLiteral("qxl"), QStringLiteral("-spice"),
                      QStringLiteral("unix=on,disable-ticketing=on,addr=") + socket};
    QProcess qemu;
    qemu.setProcessChannelMode(QProcess::ForwardedChannels);
    if (!viaLibvirt) {
        qemu.start(QString::fromLocal8Bit(argv[1]),
               QStringList{QStringLiteral("-machine"), QStringLiteral("q35,accel=tcg"),
                QStringLiteral("-display"), QStringLiteral("none"),
                QStringLiteral("-nodefaults")} + graphics);
        if (!qemu.waitForStarted())
            return 2;
    }

    SpiceQt::SpiceBackend spice;
    VncBackend vnc;
    SpiceQt::Backend &backend = useVnc ? static_cast<SpiceQt::Backend &>(vnc) : spice;
    QScrollArea scroll;
    auto *consoleWidget = new SpiceQt::Console(backend);
    auto &console = *consoleWidget;
    scroll.setWidgetResizable(true);
    scroll.setWidget(consoleWidget);
    console.setScrollArea(&scroll);
    scroll.resize(400, 220);
    scroll.show();
    QTimer waitForSocket;
    waitForSocket.setInterval(25);
    const auto attach = [&] {
        SpiceQt::Backend::OpenSocket open = [domain, socket] {
            return domain ? domain->openGraphics() : openUnixSocket(socket);
        };
        if (useVnc)
            vnc.attach(open);
        else
            spice.attach(open);
    };
    QObject::connect(&waitForSocket, &QTimer::timeout, &app, [&] {
        if (QFileInfo::exists(socket)) {
            waitForSocket.stop();
            attach();
        }
    });
    QObject::connect(&backend, &SpiceQt::Backend::connectionError, &app, [&](const QString &error) {
        qWarning().noquote() << error;
        app.exit(1);
    });

    bool guestFrame = false;
    int sessions = 0;
    QObject::connect(&backend, &SpiceQt::Backend::frameChanged, &app, [&](const QImage &frame, const QRect &damage) {
        if (frame.isNull() || damage.isEmpty() || guestFrame)
            return;
        const QImage screenshot = console.screenshot();
        if (screenshot.size() != frame.size()) {
            app.exit(1);
            return;
        }
        const auto corner = screenshot.pixel(0, 0);
        for (int y = 0; y < screenshot.height() && !guestFrame; ++y)
            for (int x = 0; x < screenshot.width() && !guestFrame; ++x)
                guestFrame = screenshot.pixel(x, y) != corner;
        if (guestFrame) {
            qInfo() << "Rendered guest firmware" << screenshot.size();
            QTimer::singleShot(0, &app, [&] {
                console.setFit(false);
                QApplication::sendPostedEvents(nullptr, QEvent::LayoutRequest);
                auto *horizontal = scroll.horizontalScrollBar();
                auto *vertical = scroll.verticalScrollBar();
                horizontal->setValue(horizontal->maximum());
                vertical->setValue(vertical->maximum());
                const bool canPan = console.x() < 0 && console.y() < 0;
                console.setFit(true);
                QApplication::sendPostedEvents(nullptr, QEvent::LayoutRequest);
                if (!canPan || horizontal->maximum() || vertical->maximum()) {
                    qWarning() << "Unexpected console scroll ranges in actual-size or fit mode";
                    app.exit(1);
                    return;
                }
                backend.stop();
                if (!console.screenshot().isNull()) {
                    app.exit(1);
                } else if (++sessions == 2) {
                    app.exit(0);
                } else {
                    guestFrame = false;
                    attach();
                }
            });
        }
    });
    QObject::connect(&qemu, &QProcess::finished, &app, [&] { app.exit(1); });
    QTimer::singleShot(15000, &app, [&] {
        qWarning() << "Timed out waiting for a non-uniform guest framebuffer";
        app.exit(1);
    });
    if (viaLibvirt)
        QTimer::singleShot(0, &app, attach);
    else
        waitForSocket.start();
    const int result = app.exec();
    if (qemu.state() != QProcess::NotRunning) {
        qemu.terminate();
        if (!qemu.waitForFinished(3000)) {
            qemu.kill();
            qemu.waitForFinished();
        }
    }
    return result;
}
