#pragma once

#include <QJsonObject>
#include <QWidget>
#include <functional>

class KTitleWidget;
class QLabel;
class QLineEdit;
class QProgressBar;
class QPushButton;

class InstallationPage : public QWidget {
public:
    explicit InstallationPage(std::function<void(QByteArray)> sendCommand);
    void updateModel(const QJsonObject &details, const QJsonValue &device, bool online, bool dictating);
    void commandFinished(const QString &error);

private:
    void render();

    KTitleWidget *heading;
    QLabel *language;
    QLabel *format;
    QLabel *size;
    QLabel *gpu;
    QLineEdit *path;
    QProgressBar *progress;
    QLabel *message;
    QPushButton *action;
    QJsonObject model;
    QJsonObject gpuDevice;
    QString requestError;
    bool available = false;
    bool pending = false;
    bool busyDictating = false;
};
