#pragma once

#include <QJsonObject>
#include <QWidget>

class QAction;
class QLabel;
class KTitleWidget;

enum class ServiceState { Checking, Stopped, Unavailable, Idle, Recording, Finishing, Error };
struct Presentation {
    QString icon;
    QString service;
    QString activity;
};
Presentation describe(ServiceState state);

class StatusWindow : public QWidget {
public:
    explicit StatusWindow(QAction *dictationAction);
    void updateStatus(ServiceState state, const QJsonObject &stats, const QString &error);

private:
    KTitleWidget *header;
    QLabel *vram;
    QLabel *gpu;
    QLabel *model;
    QLabel *words;
    QLabel *sessions;
    QLabel *uptime;
    QLabel *message;
};
