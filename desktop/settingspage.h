#pragma once

#include <QJsonArray>
#include <QJsonObject>
#include <QWidget>
#include <functional>

class KTitleWidget;
class QComboBox;
class QLabel;
class QPushButton;
class QSpinBox;

class SettingsPage : public QWidget {
public:
    explicit SettingsPage(std::function<void(QByteArray)> sendCommand);
    void updateSettings(const QJsonObject &settings, const QJsonArray &sources, bool online);
    void commandFinished(const QString &error);

private:
    QJsonObject values() const;
    void updateControls();
    void showMessage(const QString &text);

    KTitleWidget *heading;
    QComboBox *input;
    QSpinBox *pause;
    QSpinBox *idle;
    QPushButton *save;
    QLabel *message;
    QJsonObject saved;
    QJsonObject submitted;
    QJsonArray knownSources;
    bool available = false;
};
