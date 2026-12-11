#include "settingscard.h"

#include <QFrame>
#include <QHBoxLayout>
#include <QLabel>
#include <QPainter>
#include <QVBoxLayout>

SettingsCard::SettingsCard(const QString &title, QWidget *parent)
    : QWidget(parent), rows(new QVBoxLayout(this))
{
    setAccessibleName(title);
    rows->setContentsMargins(1, 1, 1, 1);
    rows->setSpacing(0);
    auto *heading = new QLabel(title);
    heading->setTextFormat(Qt::PlainText);
    auto headingFont = heading->font();
    headingFont.setBold(true);
    heading->setFont(headingFont);
    heading->setForegroundRole(QPalette::WindowText);
    heading->setContentsMargins(18, 15, 18, 5);
    rows->addWidget(heading);
}

void SettingsCard::addRow(const QString &label, const QString &description, QWidget *control)
{
    if (rows->count() > 1) {
        auto *divider = new QFrame;
        divider->setFrameShape(QFrame::HLine);
        divider->setFrameShadow(QFrame::Plain);
        divider->setForegroundRole(QPalette::AlternateBase);
        divider->setFixedHeight(1);
        rows->addWidget(divider);
    }
    auto *row = new QHBoxLayout;
    row->setContentsMargins(18, 11, 18, 12);
    row->setSpacing(16);
    auto *captions = new QVBoxLayout;
    captions->setSpacing(3);
    auto *name = new QLabel(label);
    name->setTextFormat(Qt::PlainText);
    name->setWordWrap(true);
    name->setBuddy(control);
    captions->addWidget(name);
    if (!description.isEmpty()) {
        auto *help = new QLabel(description);
        help->setTextFormat(Qt::PlainText);
        help->setWordWrap(true);
        help->setForegroundRole(QPalette::PlaceholderText);
        captions->addWidget(help);
        control->setAccessibleDescription(description);
    }
    row->addLayout(captions, 1);
    if (qobject_cast<QLabel *>(control))
        row->addWidget(control, 1);
    else
        row->addWidget(control, 0, Qt::AlignRight | Qt::AlignVCenter);
    rows->addLayout(row);
}

QLabel *SettingsCard::addValue(const QString &label, const QString &description)
{
    auto *value = new QLabel;
    value->setTextFormat(Qt::PlainText);
    value->setWordWrap(true);
    value->setTextInteractionFlags(Qt::TextSelectableByMouse);
    value->setAlignment(Qt::AlignRight | Qt::AlignVCenter);
    value->setMaximumWidth(fontMetrics().horizontalAdvance(QLatin1Char('n')) * 32);
    addRow(label, description, value);
    return value;
}

void SettingsCard::paintEvent(QPaintEvent *)
{
    QPainter painter(this);
    painter.setRenderHint(QPainter::Antialiasing);
    QColor border = palette().color(QPalette::WindowText);
    border.setAlpha(42);
    painter.setPen(border);
    painter.setBrush(palette().brush(QPalette::Base));
    painter.drawRoundedRect(QRectF(rect()).adjusted(0.5, 0.5, -0.5, -0.5), 9, 9);
}
