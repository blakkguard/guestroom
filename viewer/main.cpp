// SPDX-License-Identifier: GPL-3.0-or-later
#include "console.h"
#include "domain.h"
#include "spicebackend.h"
#include "vncbackend.h"

#include <QApplication>
#include <QCommandLineParser>
#include <QDir>
#include <QFileDialog>
#include <QInputDialog>
#include <QLabel>
#include <QMainWindow>
#include <QMenuBar>
#include <QMessageBox>
#include <QMouseEvent>
#include <QSettings>
#include <QScrollArea>
#include <QStatusBar>
#include <QTimer>
#include <QToolBar>
#include <QToolButton>
#include <stdexcept>
#include <utility>

namespace {

class FullscreenControls : public QToolBar
{
public:
    FullscreenControls(QWidget *viewport, QWidget *display)
        : QToolBar(viewport), viewport(viewport), display(display), indicator(new QWidget(viewport))
    {
        indicator->setAttribute(Qt::WA_TransparentForMouseEvents);
        indicator->setBackgroundRole(QPalette::Highlight);
        indicator->setAutoFillBackground(true);
        indicator->hide();
        setAutoFillBackground(true);
        setMovable(false);
        setFloatable(false);
        hide();
        display->installEventFilter(this);
        viewport->installEventFilter(this);
        hideTimer.setInterval(250);
        connect(&hideTimer, &QTimer::timeout, this, [this] {
            if (!underMouse() && !QApplication::activePopupWidget()) {
                hide();
                indicator->show();
                indicator->raise();
                hideTimer.stop();
            }
        });
    }

    void setEnabledInFullscreen(bool enabled)
    {
        revealEnabled = enabled;
        hide();
        hideTimer.stop();
        center();
        indicator->setVisible(enabled);
        if (enabled)
            indicator->raise();
    }

protected:
    bool eventFilter(QObject *watched, QEvent *event) override
    {
        if (revealEnabled) {
            if (watched == viewport && event->type() == QEvent::Resize)
                center();
            if (watched == display &&
                (event->type() == QEvent::MouseMove || event->type() == QEvent::Enter)) {
                const QPoint local = event->type() == QEvent::MouseMove
                    ? static_cast<QMouseEvent *>(event)->position().toPoint()
                    : static_cast<QEnterEvent *>(event)->position().toPoint();
                const QPoint point = display->mapTo(viewport, local);
                const int halfWidth = qMax(80, sizeHint().width() / 2);
                if (point.y() >= 0 && point.y() < 8 &&
                    qAbs(point.x() - viewport->width() / 2) <= halfWidth) {
                    center();
                    indicator->hide();
                    show();
                    raise();
                    hideTimer.start();
                }
            }
        }
        return QToolBar::eventFilter(watched, event);
    }

private:
    void center()
    {
        adjustSize();
        move(qMax(0, (viewport->width() - width()) / 2), 0);
        indicator->setGeometry(x(), y(), width(), 2);
    }

    QWidget *viewport;
    QWidget *display;
    QWidget *indicator;
    QTimer hideTimer;
    bool revealEnabled = false;
};

}

int main(int argc, char **argv)
{
    QApplication app(argc, argv);
#if VIRTUAL_VIEWER_QT_GUESTROOM
    app.setOrganizationName(QStringLiteral("Guestroom"));
    app.setApplicationName(QStringLiteral("Guestroom Viewer"));
    app.setDesktopFileName(QStringLiteral("guestroom-viewer"));
    app.setWindowIcon(QIcon::fromTheme(QStringLiteral("guestroom")));
#else
    app.setOrganizationName(QStringLiteral("VirtualViewerQt"));
    app.setApplicationName(QStringLiteral("Virtual Viewer Qt"));
    app.setDesktopFileName(QStringLiteral("virtual-viewer-qt"));
    app.setWindowIcon(QIcon::fromTheme(QStringLiteral("computer")));
#endif
    app.setApplicationVersion(QStringLiteral(VIRTUAL_VIEWER_QT_VERSION));

    QCommandLineParser parser;
    parser.setApplicationDescription(QObject::tr("Open a local libvirt virtual machine display."));
    parser.addHelpOption();
    parser.addVersionOption();
    const QCommandLineOption uri({QStringLiteral("c"), QStringLiteral("connect")},
        QObject::tr("Local libvirt connection URI."), QStringLiteral("URI"), QStringLiteral("qemu:///session"));
    const QCommandLineOption uuid(QStringLiteral("uuid"), QObject::tr("Interpret the domain as a UUID."));
    const QCommandLineOption attach(QStringLiteral("attach"),
        QObject::tr("Authorize graphics through the local libvirt graphics ACL."));
    const QCommandLineOption shared(QStringLiteral("spice-shared-dir"),
        QObject::tr("Share a host directory over SPICE WebDAV."), QStringLiteral("directory"));
    const QCommandLineOption socket(QStringLiteral("spice-socket"),
        QObject::tr("Connect to a local SPICE Unix socket."), QStringLiteral("path"));
    const QCommandLineOption vncSocket(QStringLiteral("vnc-socket"),
        QObject::tr("Connect to a local VNC Unix socket."), QStringLiteral("path"));
    parser.addOptions({uri, uuid, attach, shared, socket, vncSocket});
#if VIRTUAL_VIEWER_QT_GUESTROOM
    const QCommandLineOption managed(QStringLiteral("guestroom-window"),
        QObject::tr("Group this console with the Guestroom manager."));
    parser.addOption(managed);
#endif
    parser.addPositionalArgument(QStringLiteral("domain"), QObject::tr("Libvirt domain name or UUID."), QStringLiteral("[domain]"));
    parser.process(app);
#if VIRTUAL_VIEWER_QT_GUESTROOM
    if (parser.isSet(managed))
        app.setDesktopFileName(QStringLiteral("guestroom"));
#endif
    const auto arguments = parser.positionalArguments();
    const bool direct = parser.isSet(socket) || parser.isSet(vncSocket);
    if (arguments.size() > 1 || (direct && !arguments.isEmpty()) ||
        (parser.isSet(socket) && parser.isSet(vncSocket)))
        parser.showHelp(2);

    QString name = arguments.value(0);
    if (name.isEmpty() && !direct) {
        bool accepted = false;
        name = QInputDialog::getText(nullptr, QObject::tr("Open virtual machine"),
                                    QObject::tr("Domain name or UUID"), QLineEdit::Normal, {}, &accepted);
        if (!accepted || name.isEmpty())
            return 0;
    }

    const auto getDomain = [&] {
        return std::make_shared<Domain>(parser.value(uri), name, parser.isSet(uuid), parser.isSet(attach));
    };
    std::shared_ptr<Domain> initialDomain;
    try {
        if (!direct)
            initialDomain = getDomain();
    } catch (const std::exception &error) {
        QMessageBox::warning(nullptr, QObject::tr("Guest display"), QString::fromUtf8(error.what()));
        return 1;
    }

    const bool useVnc = parser.isSet(vncSocket) ||
        (initialDomain && initialDomain->protocol() == QStringLiteral("vnc"));
    QSettings settings;
    SpiceQt::SpiceBackend spice;
    VncBackend vnc;
    SpiceQt::Backend &backend = useVnc ? static_cast<SpiceQt::Backend &>(vnc) : spice;
    QMainWindow window;
    auto *console = new SpiceQt::Console(backend);
    auto *scroll = new QScrollArea;
    scroll->setFrameShape(QFrame::NoFrame);
    scroll->setWidgetResizable(true);
    scroll->setWidget(console);
    console->setScrollArea(scroll);
    window.setCentralWidget(scroll);
    window.setWindowTitle(name);
    window.resize(960, 640);
    window.restoreGeometry(settings.value(QStringLiteral("geometry")).toByteArray());

    bool displayShown = false;
    bool exiting = false;
    bool domainWasActive = false;
    std::shared_ptr<Domain> watchedDomain;
    QObject::connect(&backend, &SpiceQt::Backend::frameChanged, &window,
                     [&](const QImage &frame) { displayShown |= !frame.isNull(); });
    QObject::connect(&backend, &SpiceQt::Backend::statusChanged, window.statusBar(),
                     [&](const QString &status) { window.statusBar()->showMessage(status); });
    QObject::connect(&backend, &SpiceQt::Backend::connectionError, &window, [&](const QString &message) {
        // Leave the SPICE callback before entering a dialog event loop.
        QTimer::singleShot(0, &window, [&, message] {
            if (exiting)
                return;
            if (watchedDomain) {
                const auto state = watchedDomain->runState();
                if (state == Domain::RunState::ShuttingDown || state == Domain::RunState::Stopped)
                    return;
            }
            window.statusBar()->showMessage(message);
            auto *dialog = new QMessageBox(QMessageBox::Warning, QObject::tr("Guest display"), message,
                                           QMessageBox::Ok, &window);
            dialog->setAttribute(Qt::WA_DeleteOnClose);
            dialog->open();
        });
    });

    auto *guestState = new QLabel;
    window.statusBar()->addPermanentWidget(guestState);
    unsigned lastDomainId = 0;
    bool connectRequested = true;
    bool waitingForRestart = false;
    const auto connectDisplay = [&] {
        console->releaseInput();
        backend.stop();
        try {
            if (!useVnc && parser.isSet(shared) &&
                (parser.value(shared).isEmpty() || !QDir(parser.value(shared)).exists()))
                throw std::runtime_error("The requested shared directory does not exist.");

            SpiceQt::Backend::OpenSocket open;
            if (direct) {
                const auto path = parser.value(useVnc ? vncSocket : socket);
                window.setWindowTitle(useVnc ? QObject::tr("VNC socket") : QObject::tr("SPICE socket"));
                open = [path] { return openUnixSocket(path); };
            } else {
                const auto domain = initialDomain ? std::exchange(initialDomain, {}) : getDomain();
                const bool domainUsesVnc = domain->protocol() == QStringLiteral("vnc");
                if (domainUsesVnc != useVnc)
                    throw std::runtime_error("The guest display protocol changed. Reopen the viewer.");
                watchedDomain = domain;
                const auto state = domain->runState();
                domainWasActive |= state == Domain::RunState::Running ||
                                   state == Domain::RunState::Suspended ||
                                   state == Domain::RunState::ShuttingDown;
                lastDomainId = domain->id();
                waitingForRestart = state == Domain::RunState::Stopped ||
                                    state == Domain::RunState::ShuttingDown ||
                                    state == Domain::RunState::Unavailable;
                window.setWindowTitle(domain->title());
                if (waitingForRestart) {
                    window.statusBar()->showMessage(QObject::tr("Waiting for the virtual machine to start…"));
                    return;
                }
                open = [domain] { return domain->openGraphics(); };
            }
            if (useVnc)
                vnc.attach(std::move(open));
            else
                spice.attach(std::move(open), parser.value(shared));
        } catch (const std::exception &error) {
            emit backend.connectionError(QString::fromUtf8(error.what()));
        }
    };

    QTimer monitor;
    monitor.setInterval(750);
    QObject::connect(&monitor, &QTimer::timeout, &window, [&] {
        if (!watchedDomain)
            return;
        const auto state = watchedDomain->runState();
        if (state == Domain::RunState::Stopped && domainWasActive) {
            // Guestroom uses this exit status to refresh without saving guest state.
            app.exit(3);
            return;
        }
        const auto id = watchedDomain->id();
        switch (state) {
        case Domain::RunState::Running:
            guestState->setText(QObject::tr("Running"));
            break;
        case Domain::RunState::Suspended:
            guestState->setText(QObject::tr("Suspended"));
            console->releaseInput();
            break;
        case Domain::RunState::ShuttingDown:
            guestState->setText(QObject::tr("Shutting down"));
            console->releaseInput();
            break;
        case Domain::RunState::Stopped:
        case Domain::RunState::Unavailable:
            guestState->setText(state == Domain::RunState::Stopped
                ? QObject::tr("Stopped") : QObject::tr("Guest unavailable"));
            if (connectRequested && !waitingForRestart) {
                backend.stop();
                waitingForRestart = true;
            }
            break;
        }
        const bool active = state == Domain::RunState::Running || state == Domain::RunState::Suspended;
        domainWasActive |= active || state == Domain::RunState::ShuttingDown;
        const auto previousId = std::exchange(lastDomainId, id);
        if (connectRequested && active && (waitingForRestart || previousId != id))
            connectDisplay();
    });
    if (!direct)
        monitor.start();

    auto *connection = window.menuBar()->addMenu(QObject::tr("&Connection"));
    connection->addAction(QObject::tr("&Reconnect"), &window, [&] {
        connectRequested = true;
        connectDisplay();
    });
    connection->addAction(QObject::tr("&Disconnect"), &window, [&] {
        connectRequested = false;
        console->releaseInput();
        backend.stop();
    });
    auto *close = connection->addAction(QObject::tr("&Close"), &window, &QWidget::close);
    close->setShortcut(QKeySequence::Close);

    auto *view = window.menuBar()->addMenu(QObject::tr("&View"));
    auto *fullscreen = view->addAction(QObject::tr("&Fullscreen"), &window, [&] {
        const bool entering = !window.isFullScreen();
        window.menuBar()->setVisible(!entering);
        window.statusBar()->setVisible(!entering);
        if (entering)
            window.showFullScreen();
        else
            window.showNormal();
    });
    window.addAction(fullscreen);
    fullscreen->setShortcut(QKeySequence(Qt::SHIFT | Qt::Key_F11));
    fullscreen->setShortcutContext(Qt::WindowShortcut);
    auto *fit = view->addAction(QObject::tr("&Fit to window"));
    fit->setCheckable(true);
    fit->setChecked(settings.value(QStringLiteral("fit"), true).toBool());
    console->setFit(fit->isChecked());
    QObject::connect(fit, &QAction::toggled, console, &SpiceQt::Console::setFit);
    auto *actualSize = view->addAction(QObject::tr("&Actual size"), &window, [&, fit] {
        fit->setChecked(false);
        if (!window.isFullScreen())
            window.resize(console->sizeHint() + (window.size() - scroll->maximumViewportSize()));
    });
    auto *resize = view->addAction(QObject::tr("Adjust guest resolution"));
    resize->setVisible(!useVnc);
    resize->setCheckable(true);
    resize->setChecked(settings.value(QStringLiteral("resizeGuest"), false).toBool());
    console->setAutoResize(resize->isChecked());
    QObject::connect(resize, &QAction::toggled, console, &SpiceQt::Console::setAutoResize);
    auto *screenshot = view->addAction(QObject::tr("Save screenshot…"), &window, [&] {
        const auto frame = console->screenshot();
        if (frame.isNull())
            return;
        const auto path = QFileDialog::getSaveFileName(&window, QObject::tr("Save screenshot"),
                                                      QStringLiteral("guest.png"), QObject::tr("PNG image (*.png)"));
        if (!path.isEmpty() && !frame.save(path, "PNG"))
            QMessageBox::warning(&window, QObject::tr("Screenshot"), QObject::tr("Could not save the image."));
    });

    auto *input = window.menuBar()->addMenu(QObject::tr("&Input"));
    auto *sendKeys = input->addAction(QObject::tr("Send Ctrl+Alt+Delete"), console, &SpiceQt::Console::sendCtrlAltDelete);
    auto shortcut = QKeySequence::fromString(settings.value(QStringLiteral("release"), QStringLiteral("Shift+F12")).toString());
    console->setReleaseShortcut(shortcut);
    auto *releaseShortcut = input->addAction(QObject::tr("Set release shortcut…"), &window, [&] {
        bool accepted = false;
        const auto value = QInputDialog::getText(&window, QObject::tr("Release shortcut"),
            QObject::tr("Key sequence"), QLineEdit::Normal, shortcut.toString(), &accepted);
        const auto parsed = QKeySequence::fromString(value);
        if (accepted && parsed.count() == 1 && parsed[0].key() != Qt::Key_unknown &&
            parsed != fullscreen->shortcut()) {
            shortcut = parsed;
            console->setReleaseShortcut(shortcut);
        }
    });
    QObject::connect(console, &SpiceQt::Console::captureChanged, &window, [&](bool captured) {
        window.statusBar()->showMessage(captured
            ? QObject::tr("Input captured. Press %1 to release.").arg(shortcut.toString(QKeySequence::NativeText))
            : QObject::tr("Input released"));
    });

    auto *toolbar = window.addToolBar(QObject::tr("Viewer controls"));
    toolbar->setMovable(false);
    toolbar->setFloatable(false);
    auto *overlay = new FullscreenControls(scroll->viewport(), console);
    fullscreen->setIcon(QIcon::fromTheme(QStringLiteral("view-fullscreen")));
    fit->setIcon(QIcon::fromTheme(QStringLiteral("zoom-fit-best")));
    screenshot->setIcon(QIcon::fromTheme(QStringLiteral("camera-photo")));
    const auto populateToolbar = [&](QToolBar *bar, bool compact) {
        bar->setToolButtonStyle(compact ? Qt::ToolButtonTextUnderIcon : Qt::ToolButtonTextBesideIcon);
        bar->addActions({fullscreen, fit, screenshot});
        auto *preferences = new QToolButton(bar);
        preferences->setText(QObject::tr("Preferences"));
        preferences->setIcon(QIcon::fromTheme(QStringLiteral("preferences-system")));
        preferences->setToolButtonStyle(bar->toolButtonStyle());
        preferences->setPopupMode(QToolButton::InstantPopup);
        auto *menu = new QMenu(preferences);
        menu->addActions({fit, actualSize, resize, releaseShortcut, sendKeys});
        preferences->setMenu(menu);
        bar->addWidget(preferences);
    };
    populateToolbar(toolbar, false);
    populateToolbar(overlay, true);
    QObject::connect(fullscreen, &QAction::triggered, &window, [&] {
        const bool active = window.isFullScreen();
        fullscreen->setText(active ? QObject::tr("Exit fullscreen") : QObject::tr("Fullscreen"));
        fullscreen->setIcon(QIcon::fromTheme(active
            ? QStringLiteral("view-restore") : QStringLiteral("view-fullscreen")));
        toolbar->setVisible(!active);
        overlay->setEnabledInFullscreen(active);
    });

    window.show();
    QTimer::singleShot(0, &window, connectDisplay);
    const int status = app.exec();
    exiting = true;
    monitor.stop();
    console->releaseInput();
    if (status == 0 && !useVnc)
        spice.flushInput();
    backend.stop();
    window.hide();
    window.setWindowState(window.windowState() & ~Qt::WindowFullScreen);
    settings.setValue(QStringLiteral("geometry"), window.saveGeometry());
    settings.setValue(QStringLiteral("fit"), fit->isChecked());
    settings.setValue(QStringLiteral("resizeGuest"), resize->isChecked());
    settings.setValue(QStringLiteral("release"), shortcut.toString());
    return status == 0 && !displayShown ? 1 : status;
}
