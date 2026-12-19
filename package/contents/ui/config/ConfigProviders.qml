// SPDX-FileCopyrightText: 2026 SLASHLogin
// SPDX-License-Identifier: GPL-3.0-or-later

pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts

import org.kde.kirigami as Kirigami
import org.kde.kcmutils as KCM
import org.kde.plasma.plasma5support as Plasma5Support
import org.kde.plasma.plasmoid

// Every provider the collector supports and how to set each one up. A
// provider with nothing set up has no row in the widget at all, so this is
// where they can be found. It only reads: credentials stay in
// ~/.config/limit-widget/providers.json and never pass through Plasma.
KCM.SimpleKCM {
    id: page

    readonly property string catalogCommand: {
        var path = Qt.resolvedUrl("../../tools/limit-widget-helper").toString();
        path = decodeURIComponent(path.replace(/^file:\/\//, ""));
        return "python3 '" + path.replace(/'/g, "'\\''") + "' --list-providers --json";
    }
    property var catalog: []
    property string failure: ""
    // Ids the widget reported on its last refresh: the providers in use.
    readonly property var active: {
        var result = Object.create(null);
        String(Plasmoid.configuration.lastProviderList || "").split(",").forEach(function (pair) {
            var id = pair.split("=")[0].trim();
            if (id.length > 0) {
                result[id] = true;
            }
        });
        return result;
    }
    readonly property var shown: {
        var query = search.text.trim().toLowerCase();
        var indexed = [];
        for (var i = 0; i < page.catalog.length; i++) {
            var item = page.catalog[i];
            if (!item || typeof item !== "object" || Array.isArray(item)) {
                continue;
            }
            var name = String(item.name || "").toLowerCase();
            var id = String(item.id || "").toLowerCase();
            var setup = String(item.setup || "").toLowerCase();
            var values = String(item.values || "").toLowerCase();
            if (query.length === 0
                || name.indexOf(query) !== -1
                || id.indexOf(query) !== -1
                || setup.indexOf(query) !== -1
                || values.indexOf(query) !== -1) {
                indexed.push({ item: item, order: i });
            }
        }
        indexed.sort(function (a, b) {
            var aActive = page.isActive(a.item.id) ? 0 : 1;
            var bActive = page.isActive(b.item.id) ? 0 : 1;
            if (aActive !== bActive) {
                return aActive - bActive;
            }
            var aName = String(a.item.name || a.item.id || "");
            var bName = String(b.item.name || b.item.id || "");
            var byName = aName.localeCompare(bName);
            if (byName !== 0) {
                return byName;
            }
            var byId = String(a.item.id || "").localeCompare(String(b.item.id || ""));
            return byId !== 0 ? byId : (a.order - b.order);
        });
        return indexed.map(function (entry) { return entry.item; });
    }

    function isActive(id) {
        return typeof id === "string" && id.length > 0 && page.active[id] === true;
    }

    function authLabel(auth) {
        switch (auth) {
        case "api": return i18n("API key");
        case "oauth": return i18n("Sign-in");
        case "cli": return i18n("CLI");
        case "local": return i18n("Local files");
        case "web": return i18n("Browser session");
        default: return "";
        }
    }

    function iconFile(symbol) {
        if (typeof symbol === "string" && /^[a-z0-9._-]+\.svg$/i.test(symbol) && symbol.indexOf("..") === -1) {
            return symbol;
        }
        return "codex-generic-symbolic.svg";
    }

    function isWebUrl(url) {
        return typeof url === "string" && /^https?:\/\/[^\s/]+[^\s]*$/i.test(url);
    }

    Plasma5Support.DataSource {
        id: catalogSource
        engine: "executable"
        connectedSources: [page.catalogCommand]
        onNewData: function (sourceName, data) {
            disconnectSource(sourceName);
            try {
                if (!data || (typeof data["exit code"] === "number" && data["exit code"] !== 0)) {
                    throw new Error("Catalog command failed");
                }
                const parsed = JSON.parse(String(data["stdout"] || ""));
                if (!parsed || !Array.isArray(parsed.providers)) {
                    throw new Error("Invalid provider catalog");
                }
                page.catalog = parsed.providers;
                page.failure = "";
            } catch (error) {
                page.catalog = [];
                page.failure = i18n("Could not list the supported providers.");
            }
        }
    }

    header: ColumnLayout {
        spacing: Kirigami.Units.smallSpacing

        QQC2.Label {
            Layout.fillWidth: true
            Layout.margins: Kirigami.Units.largeSpacing
            Layout.bottomMargin: 0
            wrapMode: Text.WordWrap
            text: i18n("A provider appears in the widget once it is set up. Keys and cookies go in ~/.config/limit-widget/providers.json under the provider's id — for example {\"providers\": {\"openrouter\": {\"apiKey\": \"…\"}}} — or in the environment variable named below. Keep that file private (chmod 600).")
        }

        Kirigami.SearchField {
            id: search
            Layout.fillWidth: true
            Layout.margins: Kirigami.Units.largeSpacing
        }
    }

    ColumnLayout {
        spacing: Kirigami.Units.smallSpacing

        QQC2.Label {
            visible: page.failure.length > 0
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            text: page.failure
            color: Kirigami.Theme.negativeTextColor
        }

        QQC2.Label {
            visible: page.failure.length === 0 && page.catalog.length > 0 && page.shown.length === 0
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            text: i18n("No providers match your search.")
            color: Kirigami.Theme.disabledTextColor
        }

        Repeater {
            model: page.shown

            delegate: RowLayout {
                id: entry
                required property var modelData
                Layout.fillWidth: true
                spacing: Kirigami.Units.largeSpacing

                Kirigami.Icon {
                    Layout.preferredWidth: 22
                    Layout.preferredHeight: 22
                    Layout.alignment: Qt.AlignTop
                    source: Qt.resolvedUrl("../../icons/" + page.iconFile(entry.modelData.symbol))
                    isMask: true
                    color: Kirigami.Theme.textColor
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 0

                    RowLayout {
                        spacing: Kirigami.Units.smallSpacing
                        QQC2.Label {
                            text: String(entry.modelData.name || entry.modelData.id || "")
                            font.bold: true
                        }
                        QQC2.Label {
                            readonly property string label: page.authLabel(entry.modelData.auth)
                            visible: label.length > 0
                            text: label
                            color: Kirigami.Theme.disabledTextColor
                        }
                        QQC2.Label {
                            visible: page.isActive(entry.modelData.id)
                            text: i18n("· in use")
                            color: Kirigami.Theme.positiveTextColor
                        }
                    }

                    QQC2.Label {
                        visible: String(entry.modelData.values || "").length > 0
                        Layout.fillWidth: true
                        text: String(entry.modelData.values || "")
                        wrapMode: Text.WordWrap
                        color: Kirigami.Theme.disabledTextColor
                    }

                    // Selectable, so an environment variable or path can be
                    // copied straight into a terminal.
                    QQC2.TextArea {
                        Layout.fillWidth: true
                        readOnly: true
                        selectByMouse: true
                        wrapMode: Text.WordWrap
                        background: null
                        padding: 0
                        text: String(entry.modelData.setup || "")
                    }
                }

                QQC2.ToolButton {
                    Layout.alignment: Qt.AlignTop
                    visible: page.isWebUrl(entry.modelData.url)
                    icon.name: "globe"
                    display: QQC2.AbstractButton.IconOnly
                    text: i18n("Open %1", String(entry.modelData.name || entry.modelData.id || ""))
                    Accessible.name: text
                    onClicked: {
                        if (page.isWebUrl(entry.modelData.url)) {
                            Qt.openUrlExternally(entry.modelData.url);
                        }
                    }
                    QQC2.ToolTip.visible: hovered || activeFocus
                    QQC2.ToolTip.text: text
                }
            }
        }
    }
}
