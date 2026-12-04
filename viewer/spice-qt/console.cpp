// SPDX-License-Identifier: GPL-3.0-or-later
#include "console.h"

#include <QAbstractScrollArea>

#include <QGuiApplication>
#include <QKeyEvent>
#include <QPainter>
#include <QStyle>
#include <linux/input-event-codes.h>

namespace SpiceQt {

namespace {

int scanCode(const QKeyEvent &event)
{
    // Qt's XCB and Wayland keyboard events both use XKB keycodes.
    const auto native = event.nativeScanCode();
    if (native < 8)
        return 0;
    const auto code = native - 8;
    if (code > 0 && code <= KEY_KPDOT)
        return code;
    if (code == KEY_102ND || code == KEY_F11 || code == KEY_F12)
        return code;

    switch (code) {
    case KEY_KPENTER: return 0x11c;
    case KEY_RIGHTCTRL: return 0x11d;
    case KEY_KPSLASH: return 0x135;
    case KEY_SYSRQ: return 0x137;
    case KEY_RIGHTALT: return 0x138;
    case KEY_HOME: return 0x147;
    case KEY_UP: return 0x148;
    case KEY_PAGEUP: return 0x149;
    case KEY_LEFT: return 0x14b;
    case KEY_RIGHT: return 0x14d;
    case KEY_END: return 0x14f;
    case KEY_DOWN: return 0x150;
    case KEY_PAGEDOWN: return 0x151;
    case KEY_INSERT: return 0x152;
    case KEY_DELETE: return 0x153;
    case KEY_LEFTMETA: return 0x15b;
    case KEY_RIGHTMETA: return 0x15c;
    case KEY_COMPOSE: return 0x15d;
    default: return 0;
    }
}

int buttonNumber(Qt::MouseButton button)
{
    switch (button) {
    case Qt::LeftButton: return 1;
    case Qt::MiddleButton: return 2;
    case Qt::RightButton: return 3;
    default: return 0;
    }
}

}

Console::Console(Backend &backend, QWidget *parent) : QWidget(parent), backend(backend)
{
    setFocusPolicy(Qt::StrongFocus);
    setMouseTracking(true);
    setBackgroundRole(QPalette::Base);
    setAutoFillBackground(true);
    resizeTimer.setSingleShot(true);
    resizeTimer.setInterval(300);
    connect(&resizeTimer, &QTimer::timeout, this, [this] {
        this->backend.resizeGuest(availableSize() * devicePixelRatioF());
    });
    connect(&backend, &Backend::frameChanged, this, [this](const QImage &image, const QRect &damage) {
        const bool firstFrame = frame.isNull() && !image.isNull();
        const bool sizeChanged = image.size() != frame.size();
        frame = image;
        if (frame.isNull())
            releaseInput();
        if (sizeChanged) {
            updateScrollSize();
            updateGeometry();
            update();
            if (firstFrame)
                queueResize();
            return;
        }
        const QRect target = displayRect();
        if (target.isEmpty() || damage.isEmpty())
            return;
        const qreal sx = qreal(target.width()) / frame.width();
        const qreal sy = qreal(target.height()) / frame.height();
        // Bilinear filtering can sample a changed pixel from the adjacent pixel.
        const QRect source = damage.adjusted(-1, -1, 1, 1).intersected(frame.rect());
        update(QRectF(target.x() + source.x() * sx, target.y() + source.y() * sy,
                      source.width() * sx, source.height() * sy).toAlignedRect());
    });
    connect(&backend, &Backend::cursorChanged, this, [this](const QCursor &cursor) {
        guestCursor = cursor;
        setCursor(relative && captured ? QCursor(Qt::BlankCursor) : guestCursor);
    });
    connect(&backend, &Backend::relativeChanged, this, [this](bool enabled) {
        relative = enabled;
        lastPointer = mapFromGlobal(QCursor::pos());
        if (captured && QGuiApplication::platformName() == QStringLiteral("xcb")) {
            if (relative)
                grabMouse();
            else if (mouseGrabber() == this)
                releaseMouse();
        }
        setCursor(relative && captured ? QCursor(Qt::BlankCursor) : guestCursor);
    });
}

Console::~Console()
{
    releaseInput();
}

QSize Console::sizeHint() const
{
    return frame.isNull() ? QSize(960, 600) : frame.size() / devicePixelRatioF();
}

QImage Console::screenshot() const
{
    return frame;
}

void Console::setFit(bool enabled)
{
    fit = enabled;
    updateScrollSize();
    update();
}

void Console::setScrollArea(QAbstractScrollArea *area)
{
    if (scrollArea)
        scrollArea->removeEventFilter(this);
    scrollArea = area;
    if (scrollArea)
        scrollArea->installEventFilter(this);
    updateScrollSize();
    queueResize();
}

QSize Console::availableSize() const
{
    return scrollArea ? scrollArea->maximumViewportSize() : size();
}

void Console::updateScrollSize()
{
    setMinimumSize(scrollArea && !fit && !frame.isNull() ? sizeHint() : QSize(0, 0));
}

bool Console::eventFilter(QObject *watched, QEvent *event)
{
    if (watched == scrollArea && event->type() == QEvent::Resize)
        queueResize();
    return QWidget::eventFilter(watched, event);
}

void Console::setAutoResize(bool enabled)
{
    autoResize = enabled;
    queueResize();
}

void Console::setReleaseShortcut(const QKeySequence &shortcut)
{
    if (!shortcut.isEmpty())
        releaseShortcut = shortcut;
}

QRect Console::displayRect() const
{
    if (frame.isNull())
        return {};
    QSize display = frame.size() / devicePixelRatioF();
    if (fit)
        display = frame.size().scaled(size(), Qt::KeepAspectRatio);
    return QStyle::alignedRect(Qt::LeftToRight, Qt::AlignCenter, display, rect());
}

void Console::paintEvent(QPaintEvent *)
{
    QPainter painter(this);
    if (frame.isNull()) {
        painter.setPen(palette().color(QPalette::Text));
        painter.drawText(rect(), Qt::AlignCenter, tr("Waiting for a guest display. Click to wake."));
    } else {
        const QRect target = displayRect();
        painter.setRenderHint(QPainter::SmoothPixmapTransform,
                              target.size() * devicePixelRatioF() != frame.size());
        painter.drawImage(target, frame);
    }
}

void Console::queueResize()
{
    const QSize available = availableSize();
    if (autoResize && available.width() >= 320 && available.height() >= 200)
        resizeTimer.start();
    else
        resizeTimer.stop();
}

void Console::resizeEvent(QResizeEvent *)
{
    if (!scrollArea)
        queueResize();
}

void Console::captureInput()
{
    if (captured)
        return;
    setFocus();
    captured = true;
    if (QGuiApplication::platformName().startsWith(QStringLiteral("wayland")))
        shortcuts.start(window()->windowHandle());
    else
        grabKeyboard();
    // Pointer warping is an X11 capability. Wayland motion is bounded by the window.
    if (relative && QGuiApplication::platformName() == QStringLiteral("xcb"))
        grabMouse();
    setCursor(relative ? QCursor(Qt::BlankCursor) : guestCursor);
    emit captureChanged(true);
}

void Console::releaseInput()
{
    for (auto it = pressedKeys.cbegin(); it != pressedKeys.cend(); ++it)
        backend.key(it.key(), false, it.value());
    pressedKeys.clear();
    for (int number = 1; number <= 3; ++number) {
        const int mask = 1 << (number - 1);
        if (buttons & mask) {
            buttons &= ~mask;
            backend.button(number, false, buttons);
        }
    }
    wheelDelta = 0;
    if (!captured)
        return;
    captured = false;
    shortcuts.stop();
    if (keyboardGrabber() == this)
        releaseKeyboard();
    if (mouseGrabber() == this)
        releaseMouse();
    unsetCursor();
    emit captureChanged(false);
}

void Console::focusOutEvent(QFocusEvent *)
{
    releaseInput();
}

bool Console::focusNextPrevChild(bool next)
{
    // QWidget tries Tab traversal before calling keyPressEvent.
    return !captured && QWidget::focusNextPrevChild(next);
}

bool Console::event(QEvent *event)
{
    if (event->type() == QEvent::DevicePixelRatioChange) {
        updateScrollSize();
        queueResize();
    }
    if (captured && event->type() == QEvent::ShortcutOverride) {
        auto *key = static_cast<QKeyEvent *>(event);
        if (key->keyCombination() != QKeyCombination(Qt::ShiftModifier, Qt::Key_F11)) {
            event->accept();
            return true;
        }
    }
    if (event->type() == QEvent::WindowDeactivate || event->type() == QEvent::Hide)
        releaseInput();
    return QWidget::event(event);
}

void Console::updateKey(QKeyEvent *event, bool down)
{
    if (!captured)
        return;
    if (down && event->keyCombination() == releaseShortcut[0]) {
        releaseInput();
        return;
    }
    const int code = scanCode(*event);
    if (code && !event->isAutoRepeat()) {
        if (down && !pressedKeys.contains(code)) {
            pressedKeys.insert(code, event->nativeVirtualKey());
            backend.key(code, true, event->nativeVirtualKey());
        } else if (!down && pressedKeys.contains(code)) {
            backend.key(code, false, pressedKeys.take(code));
        }
    }
    event->accept();
}

void Console::keyPressEvent(QKeyEvent *event)
{
    event->ignore();
    updateKey(event, true);
}

void Console::keyReleaseEvent(QKeyEvent *event)
{
    event->ignore();
    updateKey(event, false);
}

void Console::sendCtrlAltDelete()
{
    releaseInput();
    const std::pair<int, quint32> keys[] = {{0x1d, 0xffe3}, {0x38, 0xffe9}, {0x153, 0xffff}};
    for (const auto &[code, symbol] : keys)
        backend.key(code, true, symbol);
    for (auto it = std::rbegin(keys); it != std::rend(keys); ++it)
        backend.key(it->first, false, it->second);
}

QPoint Console::guestPosition(QPoint position) const
{
    const QRect display = displayRect();
    const QPoint local = position - display.topLeft();
    return {qBound(0, int(qreal(local.x()) * frame.width() / display.width()), frame.width() - 1),
            qBound(0, int(qreal(local.y()) * frame.height() / display.height()), frame.height() - 1)};
}

void Console::updateButton(QMouseEvent *event, bool down)
{
    const QPoint position = event->position().toPoint();
    if (frame.isNull() || displayRect().isEmpty() || (!captured && !displayRect().contains(position)))
        return;
    const int number = buttonNumber(event->button());
    if (!number)
        return;
    if (down)
        captureInput();
    const int mask = 1 << (number - 1);
    if (!down && !(buttons & mask))
        return;
    if (!relative)
        backend.pointer(guestPosition(position), {}, buttons);
    lastPointer = position;
    buttons = down ? buttons | mask : buttons & ~mask;
    backend.button(number, down, buttons);
    event->accept();
}

void Console::mousePressEvent(QMouseEvent *event)
{
    if (frame.isNull() && event->button() == Qt::LeftButton) {
        // A sleeping guest may not publish a primary surface until it sees input.
        backend.key(0x2a, true, 0xffe1);
        backend.key(0x2a, false, 0xffe1);
        event->accept();
        return;
    }
    updateButton(event, true);
}

void Console::mouseReleaseEvent(QMouseEvent *event)
{
    updateButton(event, false);
}

void Console::mouseMoveEvent(QMouseEvent *event)
{
    const QPoint position = event->position().toPoint();
    if (frame.isNull() || displayRect().isEmpty())
        return;
    if (relative && captured) {
        const QPoint delta = position - lastPointer;
        if (!delta.isNull())
            backend.pointer({}, delta, buttons);
        lastPointer = position;
        if (QGuiApplication::platformName() == QStringLiteral("xcb")) {
            const QPoint center = rect().center();
            if (!(rect().adjusted(30, 30, -30, -30)).contains(position)) {
                lastPointer = center;
                QCursor::setPos(mapToGlobal(center));
            }
        }
    } else if (!relative && (displayRect().contains(position) || buttons)) {
        backend.pointer(guestPosition(position), {}, buttons);
    }
}

void Console::wheelEvent(QWheelEvent *event)
{
    if (!captured || frame.isNull())
        return;
    wheelDelta += event->angleDelta().y();
    while (qAbs(wheelDelta) >= 120) {
        const int number = wheelDelta > 0 ? 4 : 5;
        backend.button(number, true, buttons);
        backend.button(number, false, buttons);
        wheelDelta += wheelDelta > 0 ? -120 : 120;
    }
    event->accept();
}

}
