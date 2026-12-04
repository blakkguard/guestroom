// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include "backend.h"
#include <QTimer>
#include <memory>

class VncBackend : public SpiceQt::Backend
{
public:
    explicit VncBackend(QObject *parent = nullptr);
    ~VncBackend() override;
    void attach(OpenSocket openSocket);
    void stop() override;
    void key(int scanCode, bool down, quint32 keysym = 0) override;
    void pointer(QPoint position, QPoint delta, int buttons) override;
    void button(int button, bool down, int buttons) override;
    void resizeGuest(QSize) override {}

private:
    void update();
    void sendPointer(int buttons);

    struct Session;
    std::unique_ptr<Session> session;
    QTimer updates;
    QPoint position;
    int wheel = 0;
};
