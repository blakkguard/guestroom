// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <QString>
#include <memory>

class Domain
{
public:
    enum class RunState { Running, Suspended, ShuttingDown, Stopped, Unavailable };
    Domain(const QString &uri, const QString &name, bool uuid, bool attach);
    ~Domain();
    QString title() const;
    QString protocol() const;
    int openGraphics() const;
    RunState runState() const;
    unsigned id() const;

private:
    struct State;
    std::unique_ptr<State> state;
};

int openUnixSocket(const QString &path);
