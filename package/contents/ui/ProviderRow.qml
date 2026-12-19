// SPDX-FileCopyrightText: 2026 SLASHLogin
// SPDX-License-Identifier: GPL-3.0-or-later

import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts

import org.kde.kirigami as Kirigami

Item {
    id: row

    required property var provider
    property bool compact: false
    // Set by the applet when an exhausted session/weekly window should name
    // its closest reset, e.g. "R 5H 14:30". Empty means no hint.
    property string resetHint: ""
    property bool showPace: true

    readonly property var windows: provider && provider.windows && typeof provider.windows.length === "number"
        ? provider.windows
        : []
    readonly property var balances: provider && provider.balances && typeof provider.balances.length === "number"
        ? provider.balances.filter(function (item) {
            return item && typeof item.amount === "number" && isFinite(item.amount);
        })
        : []
    readonly property bool hasValue: provider
        && typeof provider.remaining === "number"
        && typeof provider.limit === "number"
        && provider.limit > 0
    readonly property real ratio: hasValue
        ? Math.max(0, Math.min(1, provider.remaining / provider.limit))
        : 0
    // One gauge per window, so a multi-window provider gets a bar per window
    // instead of a single bar that only describes the first one. Each carries
    // its fill ratio and, where the window's span is known, the share an even
    // pace would have left by now (-1 when unknown).
    readonly property var gauges: {
        var list = [];
        for (var index = 0; index < row.windows.length; index++) {
            var item = row.windows[index];
            if (typeof item.remaining === "number" && typeof item.limit === "number" && item.limit > 0) {
                list.push({
                    ratio: Math.max(0, Math.min(1, item.remaining / item.limit)),
                    pace: row.showPace ? row.evenPace(item) : -1
                });
            }
        }
        if (list.length === 0 && row.hasValue) {
            list.push({ ratio: row.ratio, pace: -1 });
        }
        return list;
    }

    // The share of a window an even pace leaves at this moment: 1 at the
    // start, 0 at the reset. Rolling windows know their length; monthly
    // allowances started one calendar month before their reset.
    function evenPace(item) {
        if (!item || typeof item.resetAt !== "string" || !item.resetAt) {
            return -1;
        }
        var reset = new Date(item.resetAt.replace(/(\.\d{3})\d+/, "$1"));
        var end = reset.getTime();
        if (isNaN(end)) {
            return -1;
        }
        var start;
        if (typeof item.windowMinutes === "number" && isFinite(item.windowMinutes) && item.windowMinutes > 0) {
            start = end - item.windowMinutes * 60000;
        } else if (item.period === "month") {
            var prevYear = reset.getUTCMonth() === 0 ? reset.getUTCFullYear() - 1 : reset.getUTCFullYear();
            var prevMonth = reset.getUTCMonth() === 0 ? 11 : reset.getUTCMonth() - 1;
            var daysInPrev = new Date(Date.UTC(prevYear, prevMonth + 1, 0)).getUTCDate();
            var prevDay = Math.min(reset.getUTCDate(), daysInPrev);
            start = Date.UTC(prevYear, prevMonth, prevDay,
                             reset.getUTCHours(), reset.getUTCMinutes(),
                             reset.getUTCSeconds(), reset.getUTCMilliseconds());
        } else {
            return -1;
        }
        var now = Date.now();
        if (now <= start || now >= end) {
            return -1;
        }
        return (end - now) / (end - start);
    }

    implicitHeight: row.compact ? 24 : (54 + Math.max(1, row.gauges.length) * 7)
    Layout.fillWidth: true
    Layout.minimumHeight: implicitHeight

    // Every value in the widget means allowance left, never consumption.
    function formatValue(value) {
        if (typeof value !== "number" || !isFinite(value)) {
            return "—";
        }
        var text = Math.abs(value - Math.round(value)) < 0.05
            ? String(Math.round(value))
            : value.toFixed(1);
        return /^-0(?:\.0+)?$/.test(text) ? text.slice(1) : text;
    }

    // Codex and Claude report a share of the allowance, so their windows read
    // as "12%"; a counted quota such as Copilot's keeps "12 / 300".
    function isPercentWindow(item) {
        if (!item) {
            return false;
        }
        if (item.unit === "percent" || item.unit === "count") {
            return item.unit === "percent";
        }
        return typeof item.usedPercentage === "number" || Number(item.limit) === 100;
    }

    function money(value, currency) {
        if (typeof value !== "number" || !isFinite(value)) {
            return "—";
        }
        var symbols = { "USD": "$", "EUR": "€", "GBP": "£", "CNY": "¥", "JPY": "¥", "INR": "₹" };
        var text = value.toFixed(2);
        if (text === "-0.00") {
            text = "0.00";
        }
        if (symbols[currency] === undefined) {
            return currency ? text + " " + currency : text;
        }
        // An overdraft reads "-$5.00", with the sign ahead of the symbol.
        return text.charAt(0) === "-" ? "-" + symbols[currency] + text.slice(1) : symbols[currency] + text;
    }

    function windowValue(item) {
        if (row.isPercentWindow(item)) {
            return row.formatValue(item.remaining) + "%";
        }
        if (item.currency) {
            return row.money(item.remaining, item.currency) + " / " + row.money(item.limit, item.currency);
        }
        return row.formatValue(item.remaining) + " / " + row.formatValue(item.limit);
    }

    // Prepaid balances: "Credits $37.75", or "Points 1200 points".
    function balanceSummary() {
        return row.balances.map(function (item) {
            var amount = item.currency
                ? row.money(item.amount, item.currency)
                : row.formatValue(item.amount) + (item.unit ? " " + item.unit : "");
            return (item.label || qsTr("Balance")) + " " + amount;
        }).join("  ·  ");
    }

    // The rolling-period windows arrive labelled "5h" and "7d"; the popup
    // shows them capitalised: "5H", "7D", "Opus 7D".
    function periodLabel(label) {
        return String(label || "").replace(/5h$/, "5H").replace(/7d$/, "7D");
    }

    function windowSummary() {
        return row.windows.map(function (item) {
            return row.periodLabel(item.label || qsTr("Window")) + " " + row.windowValue(item);
        }).join("  ·  ");
    }

    function resetSummary() {
        var resets = [];
        var candidates = row.windows.length > 0 ? row.windows : [row.provider];
        for (var index = 0; index < candidates.length; index++) {
            var item = candidates[index];
            if (!item || typeof item.resetAt !== "string" || !item.resetAt) {
                continue;
            }
            var resetDate = new Date(item.resetAt);
            var timestamp = resetDate.getTime();
            if (isNaN(timestamp) || timestamp <= Date.now()) {
                continue;
            }
            var delta = timestamp - Date.now();
            var formatted = delta < 24 * 60 * 60 * 1000
                ? Qt.formatDateTime(resetDate, "HH:mm")
                : Qt.formatDateTime(resetDate, "d MMM HH:mm");
            var label = row.windows.length > 1 ? row.periodLabel(item.label || qsTr("Window")) + " " : "";
            resets.push(label + formatted);
        }
        return resets.length > 0 ? qsTr("Next reset: ") + resets.join(" · ") : "";
    }

    Kirigami.Icon {
        id: providerIcon
        anchors.left: parent.left
        anchors.leftMargin: row.compact ? 0 : 2
        anchors.verticalCenter: parent.verticalCenter
        width: row.compact ? 16 : 28
        height: width
        source: Qt.resolvedUrl("../icons/" + (row.provider.symbol || "codex-symbolic.svg"))
        isMask: true
        color: Kirigami.Theme.textColor
        Accessible.name: row.provider.name || "AI provider"
    }

    ColumnLayout {
        anchors.left: providerIcon.right
        anchors.leftMargin: row.compact ? 7 : 12
        anchors.right: row.compact ? parent.right : usageButton.left
        anchors.rightMargin: row.compact ? 0 : 8
        anchors.verticalCenter: parent.verticalCenter
        spacing: row.compact ? 0 : 3

        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            QQC2.Label {
                // The name keeps its preferred width, capped so a long vendor
                // name elides instead of pushing the value out of the row.
                Layout.preferredWidth: Math.min(implicitWidth, 110)
                Layout.minimumWidth: Math.min(implicitWidth, 72)
                text: row.provider.name || "AI provider"
                font.bold: !row.compact
                font.pixelSize: row.compact ? 11 : 13
                elide: Text.ElideRight
            }

            // A service incident on the provider's status page: a quiet
            // warning for degraded service or maintenance, full-colour error
            // for an outage. Hover names it; a click opens the status page.
            Kirigami.Icon {
                id: statusBadge
                readonly property var incident: row.provider && row.provider.status ? row.provider.status : null
                readonly property string indicator: statusBadge.incident && typeof statusBadge.incident.indicator === "string"
                    ? statusBadge.incident.indicator
                    : ""
                readonly property bool serious: statusBadge.indicator === "major" || statusBadge.indicator === "critical"
                readonly property bool clickable: !!statusBadge.incident
                    && typeof statusBadge.incident.url === "string"
                    && /^https?:\/\/[^\s/]+[^\s]*$/i.test(statusBadge.incident.url)
                visible: !row.compact && statusBadge.indicator.length > 0
                    && statusBadge.indicator !== "none" && statusBadge.indicator !== "unknown"
                Layout.preferredWidth: 13
                Layout.preferredHeight: 13
                source: Qt.resolvedUrl("../icons/" + (statusBadge.serious ? "status-error-symbolic.svg" : "status-warning-symbolic.svg"))
                isMask: true
                // Monochrome: degraded service is secondary-text grey; an outage is full text colour.
                color: statusBadge.serious ? Kirigami.Theme.textColor : Kirigami.Theme.disabledTextColor
                Accessible.name: statusBadge.incident && statusBadge.incident.description
                    ? String(statusBadge.incident.description)
                    : i18n("Service incident")

                HoverHandler {
                    id: statusHover
                    cursorShape: statusBadge.clickable ? Qt.PointingHandCursor : Qt.ArrowCursor
                }
                TapHandler {
                    onTapped: {
                        if (statusBadge.clickable) {
                            Qt.openUrlExternally(statusBadge.incident.url);
                        }
                    }
                }
                QQC2.ToolTip.visible: statusHover.hovered
                QQC2.ToolTip.text: statusBadge.Accessible.name
                QQC2.ToolTip.delay: 300
            }

            // Keep the status badge anchored next to the provider name even on
            // error/rate-limited rows where the value label is hidden.
            Item {
                visible: !(row.hasValue || row.balances.length > 0)
                Layout.fillWidth: true
            }

            QQC2.Label {
                visible: row.hasValue || row.balances.length > 0
                // The value fills whatever width is left and elides, so a
                // long multi-window summary can never overflow the row and
                // paint over the Usage button beside it.
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                text: {
                    var balanceText = row.balanceSummary();
                    if (!row.hasValue) {
                        return balanceText || qsTr("—");
                    }
                    var body = row.windows.length > 1
                        ? row.windowSummary()
                        : row.windowValue(row.windows.length === 1 ? row.windows[0] : row.provider);
                    body = row.resetHint ? body + " · " + row.resetHint : body + " " + i18n("left");
                    return balanceText ? body + "  ·  " + balanceText : body;
                }
                font.bold: true
                // One size for every row, so a provider with several windows
                // does not read as smaller than a single-window one. A summary
                // too wide for the row elides from the left, as it always has.
                font.pixelSize: row.compact ? 11 : 13
                horizontalAlignment: Text.AlignRight
                elide: Text.ElideLeft
                Accessible.name: row.hasValue || row.balances.length > 0 ? text : qsTr("Limit unavailable")
            }
        }

        ColumnLayout {
            visible: !row.compact && row.gauges.length > 0
            Layout.fillWidth: true
            spacing: 3

            Repeater {
                model: row.gauges

                delegate: Rectangle {
                    id: gauge
                    required property var modelData

                    Layout.fillWidth: true
                    Layout.preferredHeight: 4
                    radius: 2
                    // Alpha lives in the colours, not in `opacity`: Qt folds a
                    // parent's opacity into its children, which would dim the
                    // fill by the track's factor and flatten the two together.
                    // The empty part is the consumed share, so it stays legible.
                    color: Qt.rgba(Kirigami.Theme.textColor.r,
                                   Kirigami.Theme.textColor.g,
                                   Kirigami.Theme.textColor.b,
                                   0.3)

                    Rectangle {
                        width: gauge.width * gauge.modelData.ratio
                        height: gauge.height
                        radius: gauge.radius
                        color: Kirigami.Theme.textColor
                    }

                    // The even-use pace: where the fill would end if the
                    // allowance were spent evenly. A fill short of it means
                    // usage is running ahead of the refill. One mark on
                    // fill and track alike: a notch cut through the bar.
                    Rectangle {
                        visible: gauge.modelData.pace >= 0
                        x: Math.max(0, Math.min(gauge.width - width, Math.round(gauge.width * gauge.modelData.pace) - 1))
                        width: 2
                        height: gauge.height
                        radius: 0
                        color: Kirigami.Theme.backgroundColor
                    }
                }
            }
        }

        QQC2.Label {
            visible: !row.compact
            Layout.fillWidth: true
            text: row.resetSummary() || (row.hasValue || row.balances.length > 0
                ? (row.provider.detail || qsTr("Remaining"))
                : (row.provider.detail || qsTr("No official remaining-limit data")))
            color: Kirigami.Theme.disabledTextColor
            font.pixelSize: 10
            elide: Text.ElideRight
            maximumLineCount: 1
        }
    }

    QQC2.Button {
        id: usageButton
        visible: !row.compact && !!row.provider.url
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        width: 28
        height: 28
        display: QQC2.AbstractButton.IconOnly
        text: i18n("Usage")
        icon.name: "globe"
        Accessible.name: "Open " + row.provider.name + " usage website"
        onClicked: Qt.openUrlExternally(row.provider.url)
        QQC2.ToolTip.visible: usageButton.hovered
        QQC2.ToolTip.text: "Open " + row.provider.name + " usage website"
        QQC2.ToolTip.delay: 500
    }
}
