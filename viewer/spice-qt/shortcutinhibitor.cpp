// SPDX-License-Identifier: GPL-3.0-or-later
#include "shortcutinhibitor.h"
#include "keyboard-shortcuts-inhibit-client.h"

#include <QGuiApplication>
#include <QWindow>
#include <qpa/qplatformnativeinterface.h>
#include <cstring>

namespace SpiceQt {

namespace {

void bindManager(void *data, wl_registry *registry, uint32_t name, const char *interface, uint32_t)
{
    if (std::strcmp(interface, zwp_keyboard_shortcuts_inhibit_manager_v1_interface.name) != 0)
        return;
    auto **manager = static_cast<zwp_keyboard_shortcuts_inhibit_manager_v1 **>(data);
    *manager = static_cast<zwp_keyboard_shortcuts_inhibit_manager_v1 *>(
        wl_registry_bind(registry, name, &zwp_keyboard_shortcuts_inhibit_manager_v1_interface, 1));
}

void ignoreGlobalRemoval(void *, wl_registry *, uint32_t) {}
void ignoreInhibitorState(void *, zwp_keyboard_shortcuts_inhibitor_v1 *) {}

}

ShortcutInhibitor::~ShortcutInhibitor()
{
    stop();
}

void ShortcutInhibitor::start(QWindow *window)
{
#if QT_CONFIG(wayland)
    if (inhibitor || !window)
        return;
    auto *application = qGuiApp->nativeInterface<QNativeInterface::QWaylandApplication>();
    if (!application)
        return;
    auto *surface = static_cast<wl_surface *>(
        QGuiApplication::platformNativeInterface()->nativeResourceForWindow("surface", window));
    auto *seat = application->lastInputSeat();
    if (!seat)
        seat = application->seat();
    auto *display = application->display();
    if (!surface || !seat || !display)
        return;

    // Discover the extension without dispatching Qt's Wayland events reentrantly.
    auto *queue = wl_display_create_queue(display);
    if (!queue)
        return;
    auto *wrapper = static_cast<wl_display *>(wl_proxy_create_wrapper(display));
    if (!wrapper) {
        wl_event_queue_destroy(queue);
        return;
    }
    wl_proxy_set_queue(reinterpret_cast<wl_proxy *>(wrapper), queue);
    auto *registry = wl_display_get_registry(wrapper);
    wl_proxy_wrapper_destroy(wrapper);
    if (!registry) {
        wl_event_queue_destroy(queue);
        return;
    }
    zwp_keyboard_shortcuts_inhibit_manager_v1 *manager = nullptr;
    static const wl_registry_listener registryListener{bindManager, ignoreGlobalRemoval};
    wl_registry_add_listener(registry, &registryListener, &manager);
    const bool available = wl_display_roundtrip_queue(display, queue) >= 0;
    if (available && manager) {
        inhibitor = zwp_keyboard_shortcuts_inhibit_manager_v1_inhibit_shortcuts(manager, surface, seat);
        if (inhibitor) {
            wl_proxy_set_queue(reinterpret_cast<wl_proxy *>(inhibitor), nullptr);
            static const zwp_keyboard_shortcuts_inhibitor_v1_listener listener{
                ignoreInhibitorState, ignoreInhibitorState};
            zwp_keyboard_shortcuts_inhibitor_v1_add_listener(inhibitor, &listener, nullptr);
        }
    }
    if (manager)
        zwp_keyboard_shortcuts_inhibit_manager_v1_destroy(manager);
    wl_registry_destroy(registry);
    wl_event_queue_destroy(queue);
#endif
}

void ShortcutInhibitor::stop()
{
    if (inhibitor) {
        zwp_keyboard_shortcuts_inhibitor_v1_destroy(inhibitor);
        inhibitor = nullptr;
    }
}

}
