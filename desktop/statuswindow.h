#pragma once

#include <QJsonObject>
#include <QPointer>
#include <QWidget>
#include <functional>

class QAction;
class QHideEvent;
class QLabel;
class QLineEdit;
class QListWidget;
class QProgressBar;
class QPushButton;
class QStackedWidget;
class DictationTest;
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

protected:
    void hideEvent(QHideEvent *event) override;

private:
    void addPage(const QString &title, const QString &description, const QString &icon,
                 const QString &keywords, QWidget *body);
    QWidget *dictationPage();
    void filterPages(const QString &query);
    void updateButtons();

    QAction *dictationAction;
    bool waitingForEditor = false;
    ServiceState state = ServiceState::Checking;
    QLineEdit *search;
    QListWidget *navigation;
    QStackedWidget *pages;
    int installationIndex;
    int emptyIndex;
    InstallationPage *installation;
    SettingsPage *audio;
    SettingsPage *performance;
    QPointer<DictationTest> test;
    QPushButton *testButton;
    QPushButton *start;
    QPushButton *stop;
    QLabel *activityIcon;
    QLabel *activity;
    QLabel *vram;
    QProgressBar *vramMeter;
    QLabel *gpu;
    QLabel *model;
    QLabel *residency;
    QLabel *words;
    QLabel *sessions;
    QLabel *uptime;
    QLabel *message;
};
