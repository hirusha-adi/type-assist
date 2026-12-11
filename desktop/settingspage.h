#pragma once

#include <QJsonArray>
#include <QJsonObject>
#include <QWidget>
#include <functional>

class QComboBox;
class QLabel;
class QPushButton;
class QSpinBox;

class SettingsPage : public QWidget {
public:
    enum class Section { Audio, Performance };
    SettingsPage(Section section, std::function<void(QByteArray)> sendCommand);
    void updateSettings(const QJsonObject &settings, const QJsonArray &sources, bool online,
                        const QJsonObject &stats = {});
    void commandFinished(const QByteArray &command, const QString &error);

private:
    QJsonObject values() const;
    void applySnapshot(const QJsonObject &settings, const QJsonArray &sources);
    void updateControls();

    QComboBox *input = nullptr;
    QSpinBox *pause = nullptr;
    QSpinBox *idle = nullptr;
    QLabel *gpu = nullptr;
    QLabel *totalMemory = nullptr;
    QLabel *residency = nullptr;
    QPushButton *save;
    QLabel *message;
    QJsonObject saved;
    QJsonObject submitted;
    QJsonArray knownSources;
    QString feedback;
    bool available = false;
};
