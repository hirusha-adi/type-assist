#pragma once

#include <QJsonObject>
#include <QWidget>
#include <functional>

class QAction;
class QLabel;
class KTitleWidget;
class QTabWidget;
class InstallationPage;
class SettingsPage;

enum class ServiceState { Checking, Stopped, Unavailable, Setup, Verifying, Idle, Recording, Finishing, Error };
struct Presentation {
    QString icon;
    QString service;
    QString activity;
};
Presentation describe(ServiceState state);

class StatusWindow : public QWidget {
public:
    StatusWindow(QAction *dictationAction, std::function<void(QByteArray)> sendCommand);
    void showInstallation();
    void commandFinished(const QByteArray &command, const QString &error = {});
    void updateStatus(ServiceState state, const QJsonObject &stats, const QString &error);

private:
    QTabWidget *tabs;
    InstallationPage *installation;
    SettingsPage *settings;
    KTitleWidget *header;
    QLabel *vram;
    QLabel *gpu;
    QLabel *model;
    QLabel *words;
    QLabel *sessions;
    QLabel *uptime;
    QLabel *message;
};
