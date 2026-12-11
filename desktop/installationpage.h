#pragma once

#include <QJsonObject>
#include <QWidget>
#include <functional>

class QLabel;
class QLineEdit;
class QProgressBar;
class QPushButton;

class InstallationPage : public QWidget {
public:
    explicit InstallationPage(std::function<void(QByteArray)> sendCommand);
    QWidget *speechModelPage(std::function<void()> showInstallation);
    void updateModel(const QJsonObject &details, const QJsonValue &device, bool online, bool dictating);
    void commandFinished(const QString &error);

private:
    void render();

    QLabel *installationStatus;
    QLabel *size;
    QLineEdit *path;
    QProgressBar *progress;
    QLabel *message;
    QPushButton *action;
    QWidget *modelPage = nullptr;
    QLabel *name = nullptr;
    QLabel *language = nullptr;
    QLabel *format = nullptr;
    QLabel *modelStatus = nullptr;
    QJsonObject model;
    QJsonObject gpuDevice;
    QString requestError;
    bool available = false;
    bool pending = false;
    bool busyDictating = false;
};
