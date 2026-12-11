#pragma once

#include <QDialog>
#include <QLocalSocket>
#include <QTimer>

class QLabel;
class QPlainTextEdit;
class QPushButton;

class DictationTest : public QDialog {
public:
    explicit DictationTest(QWidget *parent = nullptr);
    ~DictationTest() override;
    bool isRunning() const { return state != State::Idle; }

protected:
    void hideEvent(QHideEvent *event) override;

private:
    enum class State { Idle, Connecting, Listening, Finishing };
    void startTest();
    void readEvents();
    void finish(const QString &message);
    void appendText(const QString &text);

    QPlainTextEdit *transcript;
    QLabel *status;
    QPushButton *action;
    QLocalSocket socket;
    QTimer timeout;
    State state = State::Idle;
};
