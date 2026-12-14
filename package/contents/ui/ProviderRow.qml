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
    // Whether the burndown charts under the summary are open. The applet
    // owns the state, so the popup can size itself to the open rows.
    property bool expanded: false
    signal toggled()

    readonly property var windows: provider && provider.windows && typeof provider.windows.length === "number"
        ? provider.windows
        : []
    readonly property var balances: provider && provider.balances && typeof provider.balances.length === "number"
        ? provider.balances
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
        var reset = new Date(item.resetAt);
        var end = reset.getTime();
        if (isNaN(end)) {
            return -1;
        }
        var start;
        if (typeof item.windowMinutes === "number" && item.windowMinutes > 0) {
            start = end - item.windowMinutes * 60000;
        } else if (item.period === "month") {
            var begin = new Date(end);
            begin.setMonth(begin.getMonth() - 1);
            start = begin.getTime();
        } else {
            return -1;
        }
        var now = Date.now();
        if (now <= start || now >= end) {
            return -1;
        }
        return (end - now) / (end - start);
    }

    // Windows with enough recorded history to draw how they were spent.
    readonly property var charts: row.windows.filter(function (item) {
        return item.history && item.history.length >= 2;
    })
    readonly property int summaryHeight: row.compact ? 24 : (54 + Math.max(1, row.gauges.length) * 7)
    implicitHeight: row.summaryHeight + (row.expanded && !row.compact ? row.charts.length * 62 : 0)
    Layout.fillWidth: true
    Layout.minimumHeight: implicitHeight

    // Every value in the widget means allowance left, never consumption.
    function formatValue(value) {
        if (typeof value !== "number") {
            return "—";
        }
        return Math.abs(value - Math.round(value)) < 0.05
            ? String(Math.round(value))
            : value.toFixed(1);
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
        var symbols = { "USD": "$", "EUR": "€", "GBP": "£", "CNY": "¥", "JPY": "¥", "INR": "₹" };
        var text = typeof value === "number" ? value.toFixed(2) : "—";
        return symbols[currency] !== undefined ? symbols[currency] + text : text + " " + currency;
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
        var text = resets.length > 0 ? qsTr("Next reset: ") + resets.join(" · ") : "";
        var out = row.runsOut();
        return out ? (text ? out + " · " + text : out) : text;
    }

    // The soonest a window empties at its current rate, when that is before
    // it resets: "Out ~14:20". The collector only projects from half an hour
    // or more of spending since the window last refilled.
    function runsOut() {
        var soonest = 0;
        for (var index = 0; index < row.windows.length; index++) {
            var item = row.windows[index];
            var moment = typeof item.runsOutAt === "string" ? new Date(item.runsOutAt).getTime() : NaN;
            if (!isNaN(moment) && moment > Date.now() && (soonest === 0 || moment < soonest)) {
                soonest = moment;
            }
        }
        if (soonest === 0) {
            return "";
        }
        var date = new Date(soonest);
        var format = soonest - Date.now() < 24 * 60 * 60 * 1000 ? "HH:mm" : "d MMM HH:mm";
        return qsTr("Out ~%1").arg(Qt.formatDateTime(date, format));
    }

    Item {
        id: summaryArea
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        height: row.summaryHeight
    }

    // A click on a row with recorded history opens its burndown charts.
    MouseArea {
        anchors.fill: summaryArea
        enabled: !row.compact && row.charts.length > 0
        cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: row.toggled()
    }

    Kirigami.Icon {
        id: providerIcon
        anchors.left: parent.left
        anchors.leftMargin: row.compact ? 0 : 2
        anchors.verticalCenter: summaryArea.verticalCenter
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
        anchors.verticalCenter: summaryArea.verticalCenter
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

            // A service incident on the provider's status page: a warning
            // for degraded service or maintenance, an error for an outage.
            // Hover names it; a click opens the status page.
            Kirigami.Icon {
                id: statusBadge
                readonly property var incident: row.provider.status || null
                readonly property bool serious: !!statusBadge.incident
                    && (statusBadge.incident.indicator === "major" || statusBadge.incident.indicator === "critical")
                visible: !row.compact && !!statusBadge.incident && statusBadge.incident.indicator !== "none"
                    && statusBadge.incident.indicator !== "unknown"
                Layout.preferredWidth: 14
                Layout.preferredHeight: 14
                source: statusBadge.serious ? "dialog-error-symbolic" : "dialog-warning-symbolic"
                isMask: true
                color: Kirigami.Theme.textColor
                Accessible.name: statusBadge.incident ? (statusBadge.incident.description || i18n("Service incident")) : ""

                HoverHandler {
                    id: statusHover
                    cursorShape: Qt.PointingHandCursor
                }
                TapHandler {
                    onTapped: {
                        if (statusBadge.incident && statusBadge.incident.url) {
                            Qt.openUrlExternally(statusBadge.incident.url);
                        }
                    }
                }
                QQC2.ToolTip.visible: statusHover.hovered
                QQC2.ToolTip.text: statusBadge.incident ? (statusBadge.incident.description || i18n("Service incident")) : ""
                QQC2.ToolTip.delay: 300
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
                    // usage is running ahead of the refill. Drawn in the
                    // colour that contrasts with what it sits on.
                    Rectangle {
                        visible: gauge.modelData.pace >= 0
                        x: Math.round(gauge.width * gauge.modelData.pace) - 1
                        anchors.verticalCenter: parent.verticalCenter
                        width: 2
                        height: gauge.height + 4
                        radius: 1
                        color: gauge.modelData.ratio >= gauge.modelData.pace
                            ? Kirigami.Theme.backgroundColor
                            : Kirigami.Theme.textColor
                    }
                }
            }
        }

        QQC2.Label {
            visible: !row.compact
            Layout.fillWidth: true
            text: row.resetSummary() || (row.hasValue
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
        anchors.verticalCenter: summaryArea.verticalCenter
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

    // Burndown: the share left through the window so far, filled, against
    // a faint even-use guide — the share an evenly spent allowance would
    // have left at each moment, full at the window's start and empty at its
    // reset. A vertical tick marks now; the caption reads both numbers.
    Column {
        visible: row.expanded && !row.compact
        anchors.top: summaryArea.bottom
        anchors.left: parent.left
        anchors.leftMargin: 42
        anchors.right: parent.right
        anchors.rightMargin: 36
        spacing: 0

        Repeater {
            model: row.expanded && !row.compact ? row.charts : []

            delegate: Item {
                id: chart
                required property var modelData
                width: parent ? parent.width : 0
                height: 62

                readonly property real endTime: {
                    var reset = typeof chart.modelData.resetAt === "string" ? new Date(chart.modelData.resetAt).getTime() : NaN;
                    var last = chart.modelData.history[chart.modelData.history.length - 1][0] * 1000;
                    return isNaN(reset) ? last : reset;
                }
                readonly property real startTime: {
                    if (typeof chart.modelData.windowMinutes === "number" && !isNaN(chart.endTime)) {
                        return chart.endTime - chart.modelData.windowMinutes * 60000;
                    }
                    if (chart.modelData.period === "month") {
                        var begin = new Date(chart.endTime);
                        begin.setMonth(begin.getMonth() - 1);
                        return begin.getTime();
                    }
                    return chart.modelData.history[0][0] * 1000;
                }
                readonly property bool hasGuide: typeof chart.modelData.windowMinutes === "number"
                    || chart.modelData.period === "month"
                readonly property real latest: chart.modelData.history[chart.modelData.history.length - 1][1]
                // The share an even pace leaves now, or -1 outside the window.
                readonly property real pace: {
                    var now = Date.now();
                    if (!chart.hasGuide || now <= chart.startTime || now >= chart.endTime) {
                        return -1;
                    }
                    return (chart.endTime - now) / (chart.endTime - chart.startTime) * 100;
                }

                QQC2.Label {
                    id: chartLabel
                    anchors.top: parent.top
                    anchors.topMargin: 4
                    anchors.left: parent.left
                    text: row.periodLabel(chart.modelData.label || qsTr("Window"))
                    color: Kirigami.Theme.disabledTextColor
                    font.pixelSize: 10
                }

                QQC2.Label {
                    anchors.baseline: chartLabel.baseline
                    anchors.right: parent.right
                    text: chart.pace >= 0
                        ? qsTr("%1% left · even pace %2%").arg(Math.round(chart.latest)).arg(Math.round(chart.pace))
                        : qsTr("%1% left").arg(Math.round(chart.latest))
                    color: Kirigami.Theme.disabledTextColor
                    font.pixelSize: 10
                }

                Canvas {
                    id: plot
                    anchors.top: chartLabel.bottom
                    anchors.topMargin: 2
                    anchors.left: parent.left
                    anchors.right: parent.right
                    height: 40
                    property color ink: Kirigami.Theme.textColor
                    onInkChanged: requestPaint()
                    onWidthChanged: requestPaint()
                    Component.onCompleted: requestPaint()

                    onPaint: {
                        var context = getContext("2d");
                        context.reset();
                        var span = Math.max(1, chart.endTime - chart.startTime);
                        var xAt = function (time) {
                            return Math.max(0, Math.min(width, (time - chart.startTime) / span * width));
                        };
                        var yAt = function (share) {
                            return 1 + (1 - share / 100) * (height - 2);
                        };
                        var faint = function (alpha) {
                            return Qt.rgba(ink.r, ink.g, ink.b, alpha);
                        };
                        // Baseline: empty.
                        context.strokeStyle = faint(0.2);
                        context.lineWidth = 1;
                        context.beginPath();
                        context.moveTo(0, height - 0.5);
                        context.lineTo(width, height - 0.5);
                        context.stroke();
                        if (chart.hasGuide) {
                            context.strokeStyle = faint(0.3);
                            context.beginPath();
                            context.moveTo(0, yAt(100));
                            context.lineTo(width, yAt(0));
                            context.stroke();
                        }
                        var points = chart.modelData.history;
                        var nowX = xAt(Math.min(Date.now(), chart.endTime));
                        var lastX = xAt(points[points.length - 1][0] * 1000);
                        var lastY = yAt(points[points.length - 1][1]);
                        // Now.
                        context.strokeStyle = faint(0.35);
                        context.beginPath();
                        context.moveTo(Math.round(nowX) + 0.5, 0);
                        context.lineTo(Math.round(nowX) + 0.5, height);
                        context.stroke();
                        // The recorded shares, filled down to the baseline.
                        context.beginPath();
                        for (var index = 0; index < points.length; index++) {
                            var x = xAt(points[index][0] * 1000);
                            var y = yAt(points[index][1]);
                            if (index === 0) {
                                context.moveTo(x, y);
                            } else {
                                context.lineTo(x, y);
                            }
                        }
                        context.lineTo(Math.max(lastX, nowX), lastY);
                        context.lineTo(Math.max(lastX, nowX), height);
                        context.lineTo(xAt(points[0][0] * 1000), height);
                        context.closePath();
                        context.fillStyle = faint(0.18);
                        context.fill();
                        context.strokeStyle = ink;
                        context.lineWidth = 1.5;
                        context.beginPath();
                        for (var line = 0; line < points.length; line++) {
                            var lx = xAt(points[line][0] * 1000);
                            var ly = yAt(points[line][1]);
                            if (line === 0) {
                                context.moveTo(lx, ly);
                            } else {
                                context.lineTo(lx, ly);
                            }
                        }
                        context.lineTo(Math.max(lastX, nowX), lastY);
                        context.stroke();
                        context.fillStyle = ink;
                        context.beginPath();
                        context.arc(Math.max(lastX, nowX), lastY, 2.5, 0, 2 * Math.PI);
                        context.fill();
                    }
                }
            }
        }
    }
}
