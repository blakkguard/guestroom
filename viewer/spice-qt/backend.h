// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <QCursor>
#include <QImage>
#include <QObject>
#include <functional>

namespace SpiceQt {

class Backend : public QObject
{
    Q_OBJECT

public:
    using QObject::QObject;
    using OpenSocket = std::function<int()>;

    virtual void stop() = 0;
    virtual void key(int scanCode, bool down, quint32 keysym = 0) = 0;
    virtual void pointer(QPoint position, QPoint delta, int buttons) = 0;
    virtual void button(int button, bool down, int buttons) = 0;
    virtual void resizeGuest(QSize size) = 0;

signals:
    void frameChanged(const QImage &frame, const QRect &damage);
    void cursorChanged(const QCursor &cursor);
    void relativeChanged(bool relative);
    void statusChanged(const QString &status);
    void connectionError(const QString &message);
};

}
