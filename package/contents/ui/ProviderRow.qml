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
    // Show consumption instead of the allowance left.
    property bool showUsed: false
    // Whether the burndown charts under the summary are open. The applet
    // owns the state, so the popup can size itself to the open rows.
    property bool expanded: false
    signal toggled()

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
        ? row.fillRatio(provider)
        : 0
    // One gauge per window, so a multi-window provider gets a bar per window
    // instead of a single bar that only describes the first one. Each carries
    // its fill ratio and, where the window's span is known, the share an even
    // pace would sit at now (-1 when unknown).
    readonly property var gauges: {
        var list = [];
        for (var index = 0; index < row.windows.length; index++) {
            var item = row.windows[index];
            if (typeof item.remaining === "number" && typeof item.limit === "number" && item.limit > 0) {
                list.push({
                    ratio: row.fillRatio(item),
                    pace: row.showPace ? row.evenPace(item) : -1
                });
            }
        }
        if (list.length === 0 && row.hasValue) {
            list.push({ ratio: row.ratio, pace: -1 });
        }
        return list;
    }

    // The share a gauge fills: what is left, or in used mode what was consumed.
    function fillRatio(item) {
        var left = Math.max(0, Math.min(1, item.remaining / item.limit));
        if (!row.showUsed) {
            return left;
        }
        return row.isPercentWindow(item) && typeof item.usedPercentage === "number"
            ? Math.max(0, Math.min(1, item.usedPercentage / 100))
            : 1 - left;
    }

    // Consumption in the window's own unit. Claude and Codex report it
    // directly; a counted or currency quota derives it from what is left.
    // Without both numbers it stays unknown rather than becoming zero.
    function usedValue(item) {
        if (row.isPercentWindow(item) && typeof item.usedPercentage === "number") {
            return Math.max(0, Math.min(100, item.usedPercentage));
        }
        if (typeof item.remaining !== "number" || typeof item.limit !== "number") {
            return null;
        }
        return Math.max(0, Math.min(item.limit, item.limit - item.remaining));
    }

    // Parse an ISO timestamp string to a Date, trimming >3 fractional digits.
    function parseIsoDate(value) {
        if (typeof value !== "string" || !value) {
            return null;
        }
        var parsed = new Date(value.replace(/(\.\d{3})\d+/, "$1"));
        return isNaN(parsed.getTime()) ? null : parsed;
    }

    // Start timestamp (ms) of a window ending at `reset`, or NaN when unknown.
    function windowStartMs(item, reset) {
        var end = reset.getTime();
        if (typeof item.windowMinutes === "number" && isFinite(item.windowMinutes) && item.windowMinutes > 0) {
            return end - item.windowMinutes * 60000;
        }
        if (item.period === "month") {
            var prevYear = reset.getUTCMonth() === 0 ? reset.getUTCFullYear() - 1 : reset.getUTCFullYear();
            var prevMonth = reset.getUTCMonth() === 0 ? 11 : reset.getUTCMonth() - 1;
            var daysInPrev = new Date(Date.UTC(prevYear, prevMonth + 1, 0)).getUTCDate();
            var prevDay = Math.min(reset.getUTCDate(), daysInPrev);
            return Date.UTC(prevYear, prevMonth, prevDay,
                            reset.getUTCHours(), reset.getUTCMinutes(),
                            reset.getUTCSeconds(), reset.getUTCMilliseconds());
        }
        return NaN;
    }

    // The share of a window an even pace sits at now: 1 at the start and 0 at
    // the reset in remaining mode, or 0 to 1 in used mode. Rolling windows know
    // their length; monthly allowances started one calendar month before their reset.
    function evenPace(item) {
        var reset = item ? row.parseIsoDate(item.resetAt) : null;
        if (!reset) {
            return -1;
        }
        var end = reset.getTime();
        var start = row.windowStartMs(item, reset);
        if (isNaN(start)) {
            return -1;
        }
        var now = Date.now();
        if (now <= start || now >= end) {
            return -1;
        }
        var left = (end - now) / (end - start);
        return row.showUsed ? 1 - left : left;
    }

    // The span a window runs over, for its burndown: { start, end, guide }.
    // Rolling windows know their length; monthly allowances started a
    // calendar month before their reset; anything else spans its history.
    function chartSpan(item) {
        var history = row.validHistory(item);
        var reset = item ? row.parseIsoDate(item.resetAt) : null;
        var end = reset ? reset.getTime() : (history.length ? history[history.length - 1][0] * 1000 : Date.now());
        if (reset) {
            var start = row.windowStartMs(item, reset);
            if (!isNaN(start)) {
                return { start: start, end: end, guide: true };
            }
        }
        return { start: history.length ? history[0][0] * 1000 : end, end: end, guide: false };
    }

    function validHistory(item) {
        var raw = item ? item.history : null;
        // Qt converts JS arrays inside Repeater modelData into QVariantList
        // sequence objects, for which Array.isArray() returns false.
        if (!raw || typeof raw !== "object" || typeof raw.length !== "number") {
            return [];
        }
        var out = [];
        for (var i = 0; i < raw.length; i++) {
            var point = raw[i];
            if (point && typeof point === "object" && point.length === 2
                    && typeof point[0] === "number" && isFinite(point[0])
                    && typeof point[1] === "number" && isFinite(point[1])) {
                out.push([point[0], point[1]]);
            }
        }
        return out;
    }

    // The samples recorded inside the window's current span. Older ones
    // belong to an earlier window and would draw at its left edge.
    function chartPoints(item) {
        var span = row.chartSpan(item);
        return row.validHistory(item).filter(function (point) {
            return point[0] * 1000 >= span.start && point[0] * 1000 <= span.end;
        });
    }

    // Width the burndown plots get: under the gauges, clear of the button.
    readonly property real plotWidth: Math.max(1, row.width - 42 - 36)

    // A plot is worth drawing once its history spans 12 px: about ten
    // minutes of a 5H window, five and a half hours of a 7D one. Shorter
    // history would draw a dot on a diagonal, so it gets a caption only.
    function chartReady(item) {
        var points = row.chartPoints(item);
        if (points.length < 2) {
            return false;
        }
        var span = row.chartSpan(item);
        var covered = Math.min(Date.now(), span.end) - points[0][0] * 1000;
        return covered / Math.max(1, span.end - span.start) * row.plotWidth >= 12;
    }

    // History too short for the whole window still plots once it spans two
    // minutes: zoomed to the recorded stretch, from its first sample to now.
    function chartZoomable(item) {
        var points = row.chartPoints(item);
        if (points.length < 2) {
            return false;
        }
        var span = row.chartSpan(item);
        return Math.min(Date.now(), span.end) - points[0][0] * 1000 >= 120000;
    }

    // How a window's chart draws: over the whole window, zoomed to the
    // recorded stretch, or not yet ("" — a caption only).
    function chartMode(item) {
        return row.chartReady(item) ? "window" : (row.chartZoomable(item) ? "zoom" : "");
    }

    // Windows that have any history to show when the row is open, and
    // whether any of them can be plotted, which makes the row openable.
    readonly property var charts: row.windows.filter(function (item) {
        return row.chartPoints(item).length > 0;
    })
    readonly property bool expandable: !row.compact && row.charts.some(function (item) {
        return row.chartMode(item) !== "";
    })
    readonly property bool showCharts: row.expanded && row.expandable
    readonly property int chartsHeight: row.charts.reduce(function (total, item) {
        return total + (row.chartMode(item) !== "" ? 56 : 20);
    }, 0) + 6

    // A stretch of time in its biggest unit, as the panel writes it.
    function spanText(ms) {
        var minutes = ms / 60000;
        if (minutes >= 60 * 24) {
            return i18n("%1d", Math.round(minutes / 1440));
        }
        if (minutes >= 60) {
            return i18n("%1h", Math.round(minutes / 60));
        }
        return i18n("%1min", Math.max(1, Math.round(minutes)));
    }

    readonly property int summaryHeight: row.compact ? 24 : (54 + Math.max(1, row.gauges.length) * 7)
    // The summary is centred in its area, leaving slack below the reset
    // line. Open charts start right after the text instead, so the gap to
    // the first chart matches the gap between charts.
    readonly property real summarySlack: Math.max(0, Math.floor((row.summaryHeight - summaryColumn.implicitHeight) / 2))
    implicitHeight: row.summaryHeight + (row.showCharts ? row.chartsHeight - row.summarySlack : 0)
    Layout.fillWidth: true
    Layout.minimumHeight: implicitHeight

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
        var value = row.showUsed ? row.usedValue(item) : item.remaining;
        if (row.isPercentWindow(item)) {
            return row.formatValue(value) + "%";
        }
        if (item.currency) {
            return row.money(value, item.currency) + " / " + row.money(item.limit, item.currency);
        }
        return row.formatValue(value) + " / " + row.formatValue(item.limit);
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
            var parsed = item ? row.parseIsoDate(item.runsOutAt) : null;
            var moment = parsed ? parsed.getTime() : NaN;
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
        enabled: row.expandable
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
        id: summaryColumn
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
                    enabled: statusBadge.clickable
                    gesturePolicy: TapHandler.ReleaseWithinBounds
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
                    body = row.resetHint ? body + " · " + row.resetHint : body + " " + (row.showUsed ? i18n("used") : i18n("left"));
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
                    // The empty part is the other share, so it stays legible.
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
                    // allowance were spent evenly. One mark on fill and track
                    // alike: a notch cut through the bar.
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

        RowLayout {
            visible: !row.compact
            Layout.fillWidth: true
            spacing: 4

            QQC2.Label {
                Layout.fillWidth: true
                text: row.resetSummary() || (row.hasValue || row.balances.length > 0
                    ? (row.provider.detail || (row.showUsed ? qsTr("Used") : qsTr("Remaining")))
                    : (row.provider.detail || qsTr("No official remaining-limit data")))
                color: Kirigami.Theme.disabledTextColor
                font.pixelSize: 10
                elide: Text.ElideRight
                maximumLineCount: 1
            }

            // The row opens into its burndown; the chevron says so.
            Kirigami.Icon {
                visible: row.expandable
                Layout.preferredWidth: 12
                Layout.preferredHeight: 12
                source: "go-down-symbolic"
                isMask: true
                color: Kirigami.Theme.disabledTextColor
                rotation: row.expanded ? 180 : 0
            }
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

    // Burndown: each window as a small tile under the gauges. The shaded
    // wedge is the even-use guide — what an evenly spent allowance would
    // have left at each moment, full at the window's start, empty at its
    // reset on the tile's right edge. The line is what was actually left;
    // its dot is now. Above the wedge is slower than even, inside it faster.
    // A window with only a short history is zoomed to that stretch instead,
    // with the slice of the guide it covers, and its caption says so.
    Column {
        visible: row.showCharts
        anchors.top: summaryArea.bottom
        anchors.topMargin: -row.summarySlack
        anchors.left: parent.left
        anchors.leftMargin: 42
        anchors.right: parent.right
        anchors.rightMargin: 36
        spacing: 0
        bottomPadding: 6

        Repeater {
            model: row.showCharts ? row.charts : []

            delegate: Item {
                id: chart
                required property var modelData
                readonly property string mode: row.chartMode(chart.modelData)
                readonly property bool ready: chart.mode !== ""
                readonly property var span: row.chartSpan(chart.modelData)
                readonly property var points: row.chartPoints(chart.modelData)
                // What the tile's width covers: the whole window, or the
                // recorded stretch up to now when zoomed.
                readonly property real viewStart: chart.mode === "zoom" && chart.points.length > 0
                    ? chart.points[0][0] * 1000 : chart.span.start
                readonly property real viewEnd: chart.mode === "zoom"
                    ? Math.min(Date.now(), chart.span.end) : chart.span.end
                readonly property real share: {
                    var item = chart.modelData;
                    if (typeof item.remaining === "number" && typeof item.limit === "number" && item.limit > 0) {
                        return Math.max(0, Math.min(100, item.remaining / item.limit * 100));
                    }
                    return chart.points.length > 0 ? chart.points[chart.points.length - 1][1] : 0;
                }
                // The share an even pace leaves now, or -1 outside the span.
                readonly property real pace: {
                    var now = Date.now();
                    if (!chart.span.guide || now <= chart.span.start || now >= chart.span.end) {
                        return -1;
                    }
                    return (chart.span.end - now) / (chart.span.end - chart.span.start) * 100;
                }
                width: parent ? parent.width : 0
                height: chart.ready ? 56 : 20

                onPointsChanged: burndownCanvas.requestPaint()
                onViewStartChanged: burndownCanvas.requestPaint()
                onViewEndChanged: burndownCanvas.requestPaint()

                QQC2.Label {
                    id: chartLabel
                    y: 8
                    height: 12
                    anchors.left: parent.left
                    // The window's name keeps up to half the tile; a longer
                    // one elides rather than run under the caption.
                    width: Math.min(implicitWidth, parent.width / 2)
                    elide: Text.ElideRight
                    verticalAlignment: Text.AlignVCenter
                    text: row.periodLabel(chart.modelData.label || qsTr("Window"))
                    color: Kirigami.Theme.textColor
                    font.pixelSize: 10
                }

                QQC2.Label {
                    anchors.baseline: chartLabel.baseline
                    anchors.left: chartLabel.right
                    anchors.leftMargin: 8
                    anchors.right: parent.right
                    horizontalAlignment: Text.AlignRight
                    // The share left leads the caption; it is the part to keep.
                    elide: Text.ElideRight
                    text: {
                        if (!chart.ready) {
                            return qsTr("Collecting history");
                        }
                        var displayShare = Math.round(row.showUsed ? 100 - chart.share : chart.share);
                        var displayPace = chart.pace >= 0 ? Math.round(row.showUsed ? 100 - chart.pace : chart.pace) : -1;
                        var text = displayPace >= 0
                            ? (row.showUsed
                                ? qsTr("%1% used · pace %2%").arg(displayShare).arg(displayPace)
                                : qsTr("%1% left · pace %2%").arg(displayShare).arg(displayPace))
                            : (row.showUsed
                                ? qsTr("%1% used").arg(displayShare)
                                : qsTr("%1% left").arg(displayShare));
                        return chart.mode === "zoom"
                            ? text + " · " + qsTr("last %1").arg(row.spanText(chart.viewEnd - chart.viewStart))
                            : text;
                    }
                    color: Kirigami.Theme.disabledTextColor
                    font.pixelSize: 10
                }

                Canvas {
                    id: burndownCanvas
                    visible: chart.ready
                    y: 24
                    width: parent.width
                    height: 32
                    property color ink: Kirigami.Theme.textColor
                    property bool showUsed: row.showUsed
                    onInkChanged: requestPaint()
                    onShowUsedChanged: requestPaint()
                    onWidthChanged: requestPaint()
                    Component.onCompleted: requestPaint()

                    onPaint: {
                        var context = getContext("2d");
                        context.reset();
                        var points = chart.points;
                        if (!chart.ready || points.length < 2 || width <= 0 || height <= 0) {
                            return;
                        }
                        var tint = function (alpha) {
                            return Qt.rgba(ink.r, ink.g, ink.b, alpha);
                        };
                        var duration = Math.max(1, chart.viewEnd - chart.viewStart);
                        var xAt = function (time) {
                            var x = (time - chart.viewStart) / duration * width;
                            return Math.max(1.5, Math.min(width - 3, x));
                        };
                        var shareAt = function (remaining) {
                            return showUsed ? 100 - remaining : remaining;
                        };
                        // The even-use share at a moment of the window.
                        var guideAt = function (time) {
                            var whole = Math.max(1, chart.span.end - chart.span.start);
                            var left = Math.max(0, Math.min(100, (chart.span.end - time) / whole * 100));
                            return shareAt(left);
                        };
                        var yAt = function (share) {
                            return 2 + (1 - share / 100) * (height - 4);
                        };
                        context.save();
                        context.beginPath();
                        context.roundedRect(0, 0, width, height, 3, 3);
                        context.clip();
                        // The tile.
                        context.fillStyle = tint(0.06);
                        context.fillRect(0, 0, width, height);
                        // The even-use wedge.
                        if (chart.span.guide) {
                            context.fillStyle = tint(0.10);
                            context.beginPath();
                            context.moveTo(0, yAt(guideAt(chart.viewStart)));
                            context.lineTo(width, yAt(guideAt(chart.viewEnd)));
                            context.lineTo(width, height);
                            context.lineTo(0, height);
                            context.closePath();
                            context.fill();
                        }
                        // What was left (or used, in used mode), carried flat to now.
                        var lastTime = points[points.length - 1][0] * 1000;
                        var nowX = xAt(Math.max(lastTime, Math.min(Date.now(), chart.span.end)));
                        var lastY = yAt(shareAt(points[points.length - 1][1]));
                        context.strokeStyle = ink;
                        context.lineWidth = 1.5;
                        context.lineJoin = "round";
                        context.lineCap = "round";
                        context.beginPath();
                        for (var index = 0; index < points.length; index++) {
                            var x = xAt(points[index][0] * 1000);
                            var y = yAt(shareAt(points[index][1]));
                            if (index === 0) {
                                context.moveTo(x, y);
                            } else {
                                context.lineTo(x, y);
                            }
                        }
                        context.lineTo(nowX, lastY);
                        context.stroke();
                        context.fillStyle = ink;
                        context.beginPath();
                        context.arc(nowX, lastY, 2.5, 0, 2 * Math.PI);
                        context.fill();
                        context.restore();
                    }
                }
            }
        }
    }
}
