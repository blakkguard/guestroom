// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include "backend.h"
#include <memory>

namespace SpiceQt {

class SpiceBackend : public Backend
{
public:
    explicit SpiceBackend(QObject *parent = nullptr);
    ~SpiceBackend() override;

    // The factory returns a connected, owned socket for every channel.
    void attach(OpenSocket socket, const QString &sharedDirectory = {});
    void stop() override;
    void flushInput();
    void key(int scanCode, bool down, quint32 keysym = 0) override;
    void pointer(QPoint position, QPoint delta, int buttons) override;
    void button(int button, bool down, int buttons) override;
    void resizeGuest(QSize size) override;

private:
    struct Session;
    std::unique_ptr<Session> session;
};

}
