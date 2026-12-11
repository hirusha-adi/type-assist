#include "dictationtest.h"

#include <QDialogButtonBox>
#include <QHideEvent>
#include <QIcon>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLabel>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QScrollBar>
#include <QStandardPaths>
#include <QTextCursor>
#include <QVBoxLayout>

DictationTest::DictationTest(QWidget *parent)
    : QDialog(parent)
{
    setWindowTitle("Test dictation");
    setAttribute(Qt::WA_DeleteOnClose);
    resize(530, 330);

    auto *layout = new QVBoxLayout(this);
    layout->setContentsMargins(20, 18, 20, 16);
    layout->setSpacing(12);
    auto *description = new QLabel("Speak into your selected microphone. Your words appear only in this preview.");
    description->setWordWrap(true);
    layout->addWidget(description);

    transcript = new QPlainTextEdit;
    transcript->setReadOnly(true);
    transcript->setUndoRedoEnabled(false);
    transcript->setAccessibleName("Test transcript");
    transcript->setPlaceholderText("Your transcription will appear here…");
    layout->addWidget(transcript, 1);
    status = new QLabel;
    status->setWordWrap(true);
    status->setTextFormat(Qt::PlainText);
    layout->addWidget(status);
    auto *buttons = new QDialogButtonBox(QDialogButtonBox::Close);
    action = buttons->addButton("Start test", QDialogButtonBox::ActionRole);
    layout->addWidget(buttons);
    connect(buttons, &QDialogButtonBox::rejected, this, &QDialog::reject);
    connect(action, &QPushButton::clicked, this, [this] {
        if (state == State::Idle) {
            startTest();
        } else if (state == State::Listening) {
            state = State::Finishing;
            action->setEnabled(false);
            status->setText("Finishing the last words…");
            socket.write("stop\n");
            timeout.start(60000);
        }
    });

    timeout.setSingleShot(true);
    connect(&timeout, &QTimer::timeout, this, [this] {
        finish("The dictation service did not respond. Try again.");
    });
    socket.setReadBufferSize(65536);
    connect(&socket, &QLocalSocket::connected, this, [this] { socket.write("test-dictation\n"); });
    connect(&socket, &QLocalSocket::readyRead, this, &DictationTest::readEvents);
    connect(&socket, &QLocalSocket::errorOccurred, this, [this](QLocalSocket::LocalSocketError error) {
        readEvents();
        if (state != State::Idle)
            finish(error == QLocalSocket::ServerNotFoundError || error == QLocalSocket::ConnectionRefusedError
                       ? QStringLiteral("The dictation service is offline.")
                       : QStringLiteral("The connection to the dictation service was interrupted."));
    });
    connect(&socket, &QLocalSocket::disconnected, this, [this] {
        readEvents();
        if (state != State::Idle)
            finish("The connection to the dictation service was interrupted.");
    });
    startTest();
}

DictationTest::~DictationTest()
{
    socket.disconnect(this);
    socket.abort();
}

void DictationTest::hideEvent(QHideEvent *event)
{
    if (state != State::Idle)
        finish("Test stopped.");
    QDialog::hideEvent(event);
}

void DictationTest::startTest()
{
    state = State::Connecting;
    transcript->clear();
    status->setText("Connecting to the dictation service…");
    action->setText("Stop test");
    action->setIcon(QIcon::fromTheme("media-playback-stop"));
    action->setEnabled(false);
    timeout.start(4000);
    socket.connectToServer(QStandardPaths::writableLocation(QStandardPaths::RuntimeLocation)
                           + "/type-assist/control.sock");
}

void DictationTest::readEvents()
{
    while (state != State::Idle && socket.canReadLine()) {
        const auto line = socket.readLine().trimmed();
        const auto event = QJsonDocument::fromJson(line).object();
        if (event.value("state").toString() == "recording" && state == State::Connecting) {
            state = State::Listening;
            timeout.stop();
            status->setText("Listening");
            action->setEnabled(true);
        } else if (event.value("text").isString()) {
            appendText(event.value("text").toString());
        } else if (event.value("state").toString() == "idle") {
            finish(transcript->document()->isEmpty() ? "Test finished. No speech was recognized." : "Test finished.");
        } else if (event.value("error").isString()) {
            finish(event.value("error").toString());
        } else {
            finish(line.startsWith("error: ") ? QString::fromUtf8(line.mid(7))
                                              : QStringLiteral("Unexpected reply from the dictation service."));
        }
    }
    if (state != State::Idle && socket.bytesAvailable() >= socket.readBufferSize())
        finish("The dictation service sent an oversized update.");
}

void DictationTest::appendText(const QString &text)
{
    const bool following = transcript->verticalScrollBar()->value() == transcript->verticalScrollBar()->maximum();
    QTextCursor cursor(transcript->document());
    cursor.movePosition(QTextCursor::End);
    cursor.insertText(text);
    // Bound memory even when a test stays open for a long session.
    const int excess = cursor.position() - 64000;
    if (excess > 0) {
        cursor.setPosition(0);
        cursor.setPosition(excess, QTextCursor::KeepAnchor);
        cursor.removeSelectedText();
    }
    if (following)
        transcript->verticalScrollBar()->setValue(transcript->verticalScrollBar()->maximum());
}

void DictationTest::finish(const QString &message)
{
    state = State::Idle;
    timeout.stop();
    socket.abort();
    status->setText(message);
    action->setText("Start test");
    action->setIcon(QIcon::fromTheme("media-playback-start"));
    action->setEnabled(true);
}
