#pragma once

#include <QWidget>

class QLabel;
class QVBoxLayout;

class SettingsCard : public QWidget {
public:
    explicit SettingsCard(const QString &title, QWidget *parent = nullptr);
    void addRow(const QString &label, const QString &description, QWidget *control);
    QLabel *addValue(const QString &label, const QString &description = {});

protected:
    void paintEvent(QPaintEvent *event) override;

private:
    QVBoxLayout *rows;
};
