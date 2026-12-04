// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

class QWindow;
struct zwp_keyboard_shortcuts_inhibitor_v1;

namespace SpiceQt {

class ShortcutInhibitor
{
public:
    ShortcutInhibitor() = default;
    ~ShortcutInhibitor();
    ShortcutInhibitor(const ShortcutInhibitor &) = delete;
    ShortcutInhibitor &operator=(const ShortcutInhibitor &) = delete;

    void start(QWindow *window);
    void stop();

private:
    zwp_keyboard_shortcuts_inhibitor_v1 *inhibitor = nullptr;
};

}
