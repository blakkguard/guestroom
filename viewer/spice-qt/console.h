// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include "backend.h"
#include "shortcutinhibitor.h"
#include <QKeySequence>
#include <QPointer>
#include <QHash>
#include <QTimer>
#include <QWidget>

class QAbstractScrollArea;

namespace SpiceQt {

class Console : public QWidget
{
    Q_OBJECT

public:
    explicit Console(Backend &backend, QWidget *parent = nullptr);
    ~Console() override;
    QSize sizeHint() const override;
    QImage screenshot() const;
    void setFit(bool enabled);
    void setScrollArea(QAbstractScrollArea *area);
    void setAutoResize(bool enabled);
    void setReleaseShortcut(const QKeySequence &shortcut);
    void releaseInput();
    void sendCtrlAltDelete();

signals:
    void captureChanged(bool captured);

protected:
    bool event(QEvent *event) override;
    bool focusNextPrevChild(bool next) override;
    bool eventFilter(QObject *watched, QEvent *event) override;
    void paintEvent(QPaintEvent *) override;
    void resizeEvent(QResizeEvent *) override;
    void focusOutEvent(QFocusEvent *) override;
    void keyPressEvent(QKeyEvent *) override;
    void keyReleaseEvent(QKeyEvent *) override;
    void mousePressEvent(QMouseEvent *) override;
    void mouseReleaseEvent(QMouseEvent *) override;
    void mouseMoveEvent(QMouseEvent *) override;
    void wheelEvent(QWheelEvent *) override;

private:
    QRect displayRect() const;
    QPoint guestPosition(QPoint position) const;
    void updateButton(QMouseEvent *event, bool down);
    void updateKey(QKeyEvent *event, bool down);
    void captureInput();
    void queueResize();
    void updateScrollSize();
    QSize availableSize() const;

    Backend &backend;
    ShortcutInhibitor shortcuts;
    QImage frame;
    QPointer<QAbstractScrollArea> scrollArea;
    QCursor guestCursor;
    QTimer resizeTimer;
    QKeySequence releaseShortcut = QKeySequence(Qt::SHIFT | Qt::Key_F12);
    QHash<int, quint32> pressedKeys;
    QPoint lastPointer;
    int buttons = 0;
    int wheelDelta = 0;
    bool fit = true;
    bool autoResize = false;
    bool captured = false;
    bool relative = false;
};

}
