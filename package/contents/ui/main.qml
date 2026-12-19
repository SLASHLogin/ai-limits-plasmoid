// SPDX-FileCopyrightText: 2026 SLASHLogin
// SPDX-License-Identifier: GPL-3.0-or-later

pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts

import org.kde.kirigami as Kirigami
import org.kde.notification
import org.kde.plasma.components as PlasmaComponents3
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.plasma5support as Plasma5Support
import org.kde.plasma.plasmoid

PlasmoidItem {
    id: root

    // The collector ships inside the package so a KDE Store install works without
    // anything on PATH. It is run through python3 rather than executed directly,
    // because KPackage installs do not reliably preserve the executable bit.
    readonly property string helperCommand: {
        var path = Qt.resolvedUrl("../tools/limit-widget-helper").toString();
        path = decodeURIComponent(path.replace(/^file:\/\//, ""));
        return "python3 '" + path.replace(/'/g, "'\\''") + "' --json";
    }
    readonly property bool horizontalPanel: Plasmoid.formFactor === PlasmaCore.Types.Horizontal
    readonly property int refreshSeconds: Math.max(60, Number(Plasmoid.configuration.refreshInterval) || 300)
    readonly property bool showUnsupported: Plasmoid.configuration.showUnsupported !== false
    readonly property bool hideEmptyProviders: Plasmoid.configuration.hideEmptyProviders === true
    // Show what was consumed instead of what is left, in the panel, tooltip,
    // popup, and notifications alike, so one provider never reads two ways at once.
    readonly property bool showUsed: Plasmoid.configuration.showUsed === true
    readonly property bool showExhaustedReset: Plasmoid.configuration.showExhaustedReset !== false
    readonly property bool exhaustedShowsPercent: Plasmoid.configuration.exhaustedShowsPercent === true
    readonly property bool showPace: Plasmoid.configuration.showPace !== false
    // What the panel draws: every provider's values ("all"), only the
    // provider closest to running out ("tightest"), each provider's icon
    // with a single level bar ("bars"), or each provider's icon with
    // LCD-style segment meter columns ("segments").
    readonly property string panelMode: {
        var mode = String(Plasmoid.configuration.panelMode || "");
        return mode === "tightest" || mode === "bars" || mode === "segments" ? mode : "all";
    }
    // Segment meter geometry. The horizontal panel has the height for five
    // segments; the vertical one is 38 px wide, so its columns are narrower
    // and shorter. compactProviderWidth sums these, so they must match the
    // widths SegmentMeters lays out.
    readonly property int meterSegments: root.horizontalPanel ? 5 : 4
    readonly property int meterSegmentHeight: root.horizontalPanel ? 3 : 2
    readonly property int meterColumnWidth: root.horizontalPanel ? 6 : 5
    readonly property int meterColumnGap: 2
    readonly property int notifyThreshold: {
        var configured = Plasmoid.configuration.notifyThreshold;
        if (configured === undefined || configured === null) {
            return 10;
        }
        var value = Number(configured);
        return isFinite(value) ? Math.max(0, Math.min(100, Math.round(value))) : 0;
    }
    readonly property bool notifyExhausted: Plasmoid.configuration.notifyExhausted !== false
    // Each window's last remaining share, "provider/window" → percent, so a
    // refresh can tell a crossing from a value that was already low. Empty
    // until the first refresh: starting the widget announces nothing.
    property var lastShares: Object.create(null)
    property bool sharesBaseline: false
    // What the popup's reset hint contains: the short duration until the
    // reset, the absolute date, or both. Anything unknown falls back to the
    // absolute date, which is what the hint has always shown.
    readonly property string resetTextFormat: {
        var format = String(Plasmoid.configuration.resetTextFormat || "");
        return format === "short" || format === "both" ? format : "long";
    }
    // Ids the user has switched off, as a lookup rather than a repeated scan
    // of a comma-separated string for every provider on every repaint.
    readonly property var hiddenProviders: {
        var result = {};
        var raw = String(Plasmoid.configuration.hiddenProviders || "");
        raw.split(",").forEach(function (id) {
            var trimmed = id.trim();
            if (trimmed.length > 0) {
                result[trimmed] = true;
            }
        });
        return result;
    }

    function providerVisible(provider) {
        return !root.hiddenProviders[String(provider.id || "")];
    }

    // The user's pinned provider order, as an id→index lookup. Ids the pin
    // does not mention keep the collector's order, after the pinned ones.
    readonly property var providerOrder: {
        var result = {};
        var raw = String(Plasmoid.configuration.providerOrder || "");
        raw.split(",").forEach(function (id, index) {
            var trimmed = id.trim();
            if (trimmed.length > 0 && result[trimmed] === undefined) {
                result[trimmed] = index;
            }
        });
        return result;
    }
    // The sort carries the collector's index as a tie-breaker rather than
    // relying on Array.sort being stable: QML's is not, and an empty pin
    // would otherwise scramble the rows.
    readonly property var orderedProviders: {
        var order = root.providerOrder;
        return providers.map(function (provider, index) {
            return { provider: provider, collector: index };
        }).sort(function (a, b) {
            var aPin = order[String(a.provider.id || "")];
            var bPin = order[String(b.provider.id || "")];
            if (aPin !== undefined && bPin !== undefined && aPin !== bPin) {
                return aPin - bPin;
            }
            if (aPin !== undefined && bPin === undefined) {
                return -1;
            }
            if (aPin === undefined && bPin !== undefined) {
                return 1;
            }
            return a.collector - b.collector;
        }).map(function (entry) {
            return entry.provider;
        });
    }

    property bool loading: false
    // Rows whose burndown charts are open, by provider id.
    property var expandedRows: Object.create(null)
    property string lastUpdated: ""
    property string errorText: ""
    property var providers: [
        defaultProvider("codex", "ChatGPT", "C", "codex-symbolic.svg", "https://chatgpt.com/settings/usage"),
        defaultProvider("claude", "Claude Code", "A", "claude-symbolic.svg", "https://claude.ai/settings/usage"),
        defaultProvider("copilot", "GitHub Copilot", "G", "copilot-symbolic.svg", "https://github.com/settings/copilot"),
        defaultProvider("mistral", "Mistral Vibe", "M", "mistral-symbolic.svg", "https://admin.mistral.ai/subscriptions")
    ]

    // A provider with nothing to show: no live sign-in, a plan without any
    // allowance, or an allowance nothing was consumed from yet — an untouched
    // window (100% left, or 0% used) says as little as an absent one ("—").
    // A transient failure is a started provider that could not be read, not
    // an empty one, so error rows stay visible.
    function providerIsEmpty(provider) {
        if (provider.state === "error" || provider.state === "rateLimited") {
            return false;
        }
        // An unlimited plan reads "—" in used mode, but it is not empty.
        if (root.compactValue(provider) === "—" && !root.isUnlimited(provider)) {
            return true;
        }
        // Every reported window untouched means no usage this period. A window
        // without numbers proves nothing — an unlimited plan's usage cannot be
        // measured, so one such window keeps the provider visible.
        var windows = provider.windows && typeof provider.windows.length === "number" ? provider.windows : [];
        var measurable = 0;
        for (var index = 0; index < windows.length; index++) {
            var windowPercent = root.remainingPercent(windows[index]);
            if (windowPercent !== null) {
                measurable++;
                if (windowPercent < 100) {
                    return false;
                }
            } else {
                return false;
            }
        }
        if (measurable === 0) {
            return root.remainingPercent(provider) === 100;
        }
        return true;
    }

    // What "Show unavailable providers" keeps when it is off. A failed read is
    // a started provider that could not be read, not an unavailable one, so it
    // stays — in the panel as "—", and in the popup, the only place its error
    // detail is shown.
    function providerAvailable(provider) {
        return root.showUnsupported || ["ok", "stale", "error", "rateLimited"].indexOf(provider.state) !== -1;
    }

    readonly property var displayedProviders: orderedProviders.filter(function (provider) {
        return root.providerVisible(provider) && root.providerAvailable(provider);
    })
    // The panel and the tooltip alone honor "hide providers with no usage yet":
    // the popup is the place to look a provider up in, so it keeps listing
    // every row.
    // Providers discovered through the optional CodexBar CLI are also shown in
    // the popup but kept out of the panel. There can be dozens of them, and
    // the panel representation grows with every row it draws, so including
    // them would push the rest of the panel off a normal-width screen.
    readonly property var panelCandidates: orderedProviders.filter(function (provider) {
        if (!root.providerVisible(provider) || String(provider.id || "").indexOf("codexbar:") === 0) {
            return false;
        }
        if (!root.providerAvailable(provider)) {
            return false;
        }
        return !root.hideEmptyProviders || !root.providerIsEmpty(provider);
    })
    readonly property var panelProviders: {
        if (root.panelMode !== "tightest" || root.panelCandidates.length < 2) {
            return root.panelCandidates;
        }
        var best = null;
        var bestShare = 101;
        root.panelCandidates.forEach(function (provider) {
            var share = root.tightestShare(provider);
            if (share !== null && share < bestShare) {
                best = provider;
                bestShare = share;
            }
        });
        return best ? [best] : root.panelCandidates.slice(0, 1);
    }
    readonly property string statusLine: {
        // "Available" means the provider reported a number to show: a share
        // of an allowance, or a prepaid balance when it has no allowance.
        var known = displayedProviders.filter(function (provider) {
            if (typeof provider.remaining === "number" && typeof provider.limit === "number") {
                return true;
            }
            var balances = provider.balances && typeof provider.balances.length === "number" ? provider.balances : [];
            return (provider.state === "ok" || provider.state === "stale") && balances.some(function (item) {
                return item && typeof item.amount === "number" && isFinite(item.amount);
            });
        }).length;
        if (root.loading) {
            return i18n("Updating limits…");
        }
        if (root.errorText) {
            return root.errorText;
        }
        return String(known) + " / " + String(displayedProviders.length) + " available";
    }
    // The one-line summary the tooltip shows. It starts from displayedProviders
    // so providers switched off in settings or hidden by "Show unavailable
    // providers" stay out, and also honors "hide providers with no usage yet".
    readonly property string compactSummary: displayedProviders.filter(function (provider) {
        return !root.hideEmptyProviders || !root.providerIsEmpty(provider);
    }).map(function (provider) {
        // As in the panel: an exhausted window makes the percentages
        // unusable, so the tooltip shows the time until the reset alone —
        // unless exhaustedShowsPercent keeps the percentages (panelReset).
        var reset = root.panelReset(provider);
        var body;
        if (reset) {
            body = reset;
        } else {
            var value = root.compactValue(provider);
            // The panel itself has no room for a word, so spell the direction out
            // for allowance shares: an unlabelled "99%" reads as consumption, while
            // a prepaid balance (or overdraft like "-$5.00") stands on its own.
            body = value.indexOf("%") !== -1 ? value + " " + (root.showUsed ? i18n("used") : i18n("left")) : value;
        }
        if (provider.status && typeof provider.status.indicator === "string"
                && provider.status.indicator.length > 0
                && provider.status.indicator !== "none"
                && provider.status.indicator !== "unknown"
                && provider.status.description) {
            body += " (" + provider.status.description + ")";
        }
        return provider.name + ": " + body;
    }).join("  ·  ")
    // The width of what the panel actually draws — panelProviders, not every
    // provider — so hidden rows shrink the widget instead of stretching the
    // remaining ones across space they no longer need. The base and the gap
    // mirror compactRepresentation's RowLayout: 4 px of margin on each side
    // and 10 px between rows, so the drawing ends as far from the right edge
    // as it starts from the left. With nothing to list, stay a 28 px square
    // around the fallback product mark instead of shrinking to an 8 px strip.
    readonly property int compactWidth: panelProviders.length === 0
        ? 28
        : 8 + panelProviders.reduce(function (width, provider) {
            return width + root.compactProviderWidth(provider);
        }, 0) + Math.max(0, panelProviders.length - 1) * 10;
    // The popup's fixed chrome around the provider rows: margins, header,
    // spacing, separator and footer. Keep in sync with fullRepresentation.
    readonly property int popupChromeHeight: 123;

    // Used in the widget picker and Plasma's generic applet UI. The custom
    // compact panel representation below intentionally does not render it.
    Plasmoid.icon: "view-statistics"
    toolTipMainText: i18n("AI limits")
    // With every provider hidden there is no summary to lead with.
    toolTipSubText: root.compactSummary ? root.compactSummary + " — " + root.statusLine : root.statusLine
    Plasmoid.status: root.loading ? PlasmaCore.Types.ActiveStatus : PlasmaCore.Types.PassiveStatus

    function defaultProvider(id, name, shortName, symbol, url) {
        return {
            "id": id,
            "name": name,
            "shortName": shortName,
            "symbol": symbol,
            "url": url,
            "state": "unsupported",
            "remaining": null,
            "limit": null,
            "detail": i18n("No local usage source configured")
        };
    }

    function formatTimestamp(value) {
        if (typeof value !== "string" || !value) {
            return "";
        }
        // The helper emits UTC with microsecond precision. ECMAScript's ISO
        // parser only defines three fractional digits, so trim before handing
        // it to Date; the result then renders in the local zone and locale.
        var parsed = new Date(value.replace(/(\.\d{3})\d+/, "$1"));
        if (isNaN(parsed.getTime())) {
            return value;
        }
        return parsed.toLocaleString(Qt.locale(), Locale.ShortFormat);
    }

    function remainingPercent(item) {
        if (!item) {
            return null;
        }
        // Claude and Codex report consumption as usedPercentage. Invert it
        // explicitly so every share here means allowance remaining; in used
        // mode displayPercent converts it back to consumption for display.
        if (typeof item.usedPercentage === "number") {
            return Math.max(0, Math.min(100, 100 - item.usedPercentage));
        }
        if (typeof item.remaining !== "number" || typeof item.limit !== "number" || item.limit <= 0) {
            return null;
        }
        return Math.max(0, Math.min(100, item.remaining / item.limit * 100));
    }

    // A remaining share in the direction the user chose to display. Callers
    // pick the tightest window from remaining values first, so in used mode
    // the panel still names the window closest to its limit: the most consumed one.
    function displayPercent(remaining) {
        return root.showUsed ? 100 - remaining : remaining;
    }

    function isUnlimited(provider) {
        return !!provider && typeof provider.detail === "string"
            && provider.detail.toLowerCase().indexOf("unlimited") !== -1;
    }

    // The percentages the panel shows for a provider, in the order it shows
    // them: the session window first, then the tightest weekly one, or the
    // second window of a provider with no weekly one. An empty list means no
    // percentage value (e.g. a prepaid balance or an unmeasured row).
    // compactValue's text and the segment meters both read this list, so the
    // two display modes can never disagree about a provider's numbers.
    function compactPercents(provider) {
        var entries = [];
        if (provider && provider.windows && typeof provider.windows.length === "number") {
            for (var index = 0; index < provider.windows.length; index++) {
                var windowPercent = root.remainingPercent(provider.windows[index]);
                if (windowPercent !== null) {
                    entries.push({ percent: windowPercent, label: String(provider.windows[index].label || "") });
                }
            }
        }
        if (entries.length === 0) {
            var providerPercent = root.remainingPercent(provider);
            if (providerPercent !== null) {
                entries.push({ percent: providerPercent, label: "" });
            }
        }
        if (entries.length > 0) {
            // The first window is the session window. Weekly windows are labelled
            // "7d", including per-model caps such as Claude's "Opus 7d" and Codex's
            // "Spark 7d". Show the session value and the tightest weekly one, so a
            // model cap cannot hide behind the combined total.
            var weekly = [];
            for (var pick = 1; pick < entries.length; pick++) {
                if (/7d$/.test(entries[pick].label)) {
                    weekly.push(entries[pick].percent);
                }
            }
            if (weekly.length > 0) {
                return [root.displayPercent(entries[0].percent), root.displayPercent(Math.min.apply(null, weekly))];
            }
            // With no weekly window, a second window is a separate budget of
            // the same length — Mistral's Vibe Code allowance next to its API
            // allowance. Show both values, as the session/weekly pair does,
            // rather than only the tighter one.
            if (entries.length > 1) {
                var rest = entries.slice(1).map(function (entry) { return entry.percent; });
                return [root.displayPercent(entries[0].percent), root.displayPercent(Math.min.apply(null, rest))];
            }
            return [root.displayPercent(entries[0].percent)];
        }
        // A prepaid balance has no allowance to take a share of, so leave it
        // to compactValue's text formatting rather than turning it into a meter.
        var balances = provider && provider.balances && typeof provider.balances.length === "number" ? provider.balances : [];
        for (var bIndex = 0; bIndex < balances.length; bIndex++) {
            if (root.formatAmount(balances[bIndex]) !== "—") {
                return [];
            }
        }
        if (root.isUnlimited(provider)) {
            // Consumption of an unlimited plan is unknown, and an unknown
            // value stays "—" rather than reading as 0% or 100% used.
            return root.showUsed ? [] : [100];
        }
        return [];
    }

    function compactValue(provider) {
        var percents = root.compactPercents(provider);
        if (percents.length > 0) {
            return percents.map(function (percent) {
                return String(Math.round(percent)) + "%";
            }).join("/");
        }
        // A prepaid balance has no allowance to take a share of, so the
        // panel shows the amount itself: "$37.8".
        var balances = provider && provider.balances && typeof provider.balances.length === "number" ? provider.balances : [];
        for (var bIndex = 0; bIndex < balances.length; bIndex++) {
            var formattedBalance = root.formatAmount(balances[bIndex]);
            if (formattedBalance !== "—") {
                return formattedBalance;
            }
        }
        return "—";
    }

    // Whether the panel draws a provider's segment meters rather than its
    // text: only in "segments" mode and with a percentage to draw. An
    // exhausted window's reset or a prepaid balance stays text.
    function showsSegmentMeters(provider) {
        return root.panelMode === "segments" && root.panelReset(provider) === "" && root.compactPercents(provider).length > 0;
    }

    // A compact amount with its currency symbol, or with its unit when it
    // counts credits rather than money: "$37.8", "$1.2k", "-$5.00", "5 credits".
    function formatAmount(item) {
        if (!item || typeof item.amount !== "number" || !isFinite(item.amount)) {
            return "—";
        }
        var amount = Number(item.amount);
        var magnitude = Math.abs(amount);
        var text;
        if (magnitude >= 1000) {
            text = (amount / 1000).toFixed(1) + "k";
        } else if (magnitude >= 100) {
            text = amount.toFixed(0);
        } else if (item.currency) {
            text = magnitude >= 10 ? amount.toFixed(1) : amount.toFixed(2);
        } else {
            text = String(Math.round(amount * 100) / 100);
        }
        // Normalize rounded negative zero ("-0", "-0.0", "-0.00") to positive zero.
        if (/^-0(?:\.0+)?$/.test(text)) {
            text = text.slice(1);
        }
        var symbols = { "USD": "$", "EUR": "€", "GBP": "£", "CNY": "¥", "JPY": "¥", "INR": "₹" };
        if (item.currency) {
            if (symbols[item.currency] === undefined) {
                return text + " " + item.currency;
            }
            // An overdraft reads "-$5.00", with the sign ahead of the symbol.
            return text.charAt(0) === "-" ? "-" + symbols[item.currency] + text.slice(1) : symbols[item.currency] + text;
        }
        return item.unit ? text + " " + item.unit : text;
    }

    // Exactly what the panel draws per provider: the icon, the RowLayout's
    // 3 px spacing, and the text, level bar, or segment columns. No padding
    // beyond that — any slack inside a cell would land on the widget's right
    // edge and unbalance its margins.
    function compactProviderWidth(provider) {
        if (root.panelMode === "bars") {
            return 16 + 3 + 4;
        }
        var columns = root.showsSegmentMeters(provider) ? root.compactPercents(provider).length : 0;
        if (columns > 0) {
            return 16 + 3 + columns * root.meterColumnWidth + (columns - 1) * root.meterColumnGap;
        }
        return 16 + 3 + Math.ceil(compactFontMetrics.advanceWidth(root.panelValue(provider)));
    }

    // The lowest remaining share among a provider's windows, or null when
    // none is measurable: what "tightest" ranks and "bars" fills.
    function tightestShare(provider) {
        var lowest = null;
        var windows = provider && provider.windows && typeof provider.windows.length === "number" ? provider.windows : [];
        for (var index = 0; index < windows.length; index++) {
            var share = root.remainingPercent(windows[index]);
            if (share !== null && (lowest === null || share < lowest)) {
                lowest = share;
            }
        }
        return lowest === null ? root.remainingPercent(provider) : lowest;
    }

    // The value the panel draws for one provider: the compact share, or —
    // when a rolling window is exhausted and the allowance cannot be used
    // at all — the time until the closest reset alone, unless
    // exhaustedShowsPercent keeps the percentages (see panelReset).
    function panelValue(provider) {
        var reset = root.panelReset(provider);
        return reset ? reset : root.compactValue(provider);
    }

    // A major outage or worse on the provider's status page: the panel marks
    // its icon, since a degraded service explains numbers that stop moving.
    function seriousIncident(provider) {
        var status = provider && provider.status;
        return !!status && (status.indicator === "major" || status.indicator === "critical");
    }

    // The time until the closest reset of an exhausted rolling window, in
    // the biggest unit that expresses it: "30min", "3d". An exhausted window
    // blocks the provider outright — with Claude and ChatGPT, either period
    // at 0% stops all usage — so naming the window adds nothing, and the
    // panel has no room for a word besides. With exhaustedShowsPercent the
    // panel keeps the percentages instead, and the reset stays in the popup.
    function panelReset(provider) {
        if (root.exhaustedShowsPercent) {
            return "";
        }
        var found = root.closestExhaustedReset(provider);
        if (!found) {
            return "";
        }
        return root.formatResetIn(found.reset - Date.now());
    }

    // The time until a reset, in the biggest unit that expresses it:
    // "3d", "6h", "30min", "15s". An absolute clock time would be longer
    // than the percentage it replaces, and less readable besides.
    function formatResetIn(deltaMs) {
        var minutes = deltaMs / 60000;
        if (minutes >= 60 * 24) {
            return i18n("%1d", Math.round(deltaMs / 86400000));
        }
        if (minutes >= 60) {
            return i18n("%1h", Math.round(minutes / 60));
        }
        if (minutes >= 1) {
            return i18n("%1min", Math.round(minutes));
        }
        return i18n("%1s", Math.max(1, Math.round(deltaMs / 1000)));
    }

    // The rolling-period windows arrive labelled "5h" and "7d"; the popup
    // shows them capitalised: "5H", "7D", "Opus 7D".
    function periodLabel(label) {
        return String(label || "").replace(/5h$/, "5H").replace(/7d$/, "7D");
    }

    // The closest upcoming reset among a provider's exhausted session/weekly
    // windows: { reset: timestamp, label: window label }, or null when no
    // rolling window is exhausted. The reset display only makes sense for
    // rolling 5h/7d-style limits: monthly allowances (the collector marks
    // them period "month") already carry their reset in the row's reset
    // line, so an exhausted one keeps showing 0%.
    function closestExhaustedReset(provider) {
        if (!root.showExhaustedReset) {
            return null;
        }
        var windows = provider.windows || [];
        var now = Date.now();
        var closest = 0;
        var closestLabel = "";
        for (var index = 0; index < windows.length; index++) {
            var window = windows[index];
            if (window.unit !== "percent" || window.period === "month") {
                continue;
            }
            var remaining = root.remainingPercent(window);
            // Independent model pools (such as Antigravity's Gemini and Claude
            // pools): one pool running out leaves the others usable, so the
            // reset stands in for the values only once every pool is exhausted
            // — whether or not the usable pool reports a reset time of its own.
            if (provider.independentPools === true && remaining !== null && remaining > 0) {
                return null;
            }
            if (typeof window.resetAt !== "string" || !window.resetAt) {
                continue;
            }
            if (remaining === null || remaining > 0) {
                continue;
            }
            var reset = new Date(window.resetAt).getTime();
            if (isNaN(reset) || reset <= now) {
                continue;
            }
            if (closest === 0 || reset < closest) {
                closest = reset;
                closestLabel = String(window.label || "");
            }
        }
        if (closest === 0) {
            return null;
        }
        return { reset: closest, label: closestLabel };
    }

    // The popup's hint for an exhausted rolling window, e.g. "R 5H 14:30".
    // Whether it carries the short duration, the absolute date, or both is
    // the resetTextFormat setting; the taskbar shows the duration alone,
    // unless exhaustedShowsPercent keeps it on the percentage.
    function exhaustedReset(provider) {
        var found = root.closestExhaustedReset(provider);
        if (!found) {
            return "";
        }
        var delta = found.reset - Date.now();
        var resetDate = new Date(found.reset);
        var long = delta < 24 * 60 * 60 * 1000
            ? Qt.formatDateTime(resetDate, "HH:mm")
            : Qt.formatDateTime(resetDate, "d MMM HH:mm");
        var time = long;
        if (root.resetTextFormat === "short") {
            time = root.formatResetIn(delta);
        } else if (root.resetTextFormat === "both") {
            time = root.formatResetIn(delta) + " " + long;
        }
        var windows = provider.windows || [];
        var label = windows.length > 1 && found.label ? root.periodLabel(found.label) + " " : "";
        return i18n("R %1", label + time);
    }

    // Compare a refresh with the previous one and notify on crossings:
    // a window falling to the warning threshold, running out, and becoming
    // usable again. Hidden providers stay quiet; so does a provider whose
    // read failed, since a failure is not a change in the allowance.
    function announceChanges(next) {
        var first = !root.sharesBaseline;
        var shares = Object.create(null);
        for (var index = 0; index < next.length; index++) {
            var provider = next[index];
            var windows = provider && provider.windows && typeof provider.windows.length === "number" ? provider.windows : [];
            var measured = provider && (provider.state === "ok" || provider.state === "stale" || provider.state === "rateLimited");
            if (!measured) {
                windows = [];
            }
            var measuredAny = windows.some(function (candidate) {
                return root.remainingPercent(candidate) !== null;
            });
            // A read that measured nothing — a failure, or a rate limit
            // answered without numbers — says nothing about the allowance:
            // keep this provider's last shares, so a drop across it is still
            // announced on the next read with numbers. A successful read
            // replaces them, so a window that is gone does not linger.
            if (provider && (!measured || (provider.state === "rateLimited" && !measuredAny))) {
                var prefix = String(provider.id) + "/";
                for (var kept in root.lastShares) {
                    if (kept.indexOf(prefix) === 0) {
                        shares[kept] = root.lastShares[kept];
                    }
                }
            }
            for (var position = 0; position < windows.length; position++) {
                var item = windows[position];
                var share = root.remainingPercent(item);
                if (share === null) {
                    continue;
                }
                var key = String(provider.id) + "/" + String(item.id);
                shares[key] = share;
                var before = root.lastShares[key];
                if (first || before === undefined || !root.providerVisible(provider)) {
                    continue;
                }
                var name = provider.name + (windows.length > 1 ? " " + root.periodLabel(item.label) : "");
                var reset = typeof item.resetAt === "string" && item.resetAt
                    ? i18n("Resets %1.", root.formatTimestamp(item.resetAt)) : "";
                if (root.notifyExhausted && before > 0 && share <= 0) {
                    root.notify(i18n("%1 is used up", name), reset, "dialog-error-symbolic");
                } else if (root.notifyThreshold > 0 && before > root.notifyThreshold && share <= root.notifyThreshold && share > 0) {
                    root.notify(root.showUsed
                        ? i18n("%1: %2% used", name, Math.round(100 - share))
                        : i18n("%1: %2% left", name, Math.round(share)), reset, "dialog-warning-symbolic");
                } else if (root.notifyExhausted && before <= 0 && share > 0) {
                    root.notify(i18n("%1 is available again", name), root.showUsed
                        ? i18n("%1% used.", Math.round(100 - share))
                        : i18n("%1% left.", Math.round(share)), "view-refresh-symbolic");
                }
            }
        }
        root.lastShares = shares;
        root.sharesBaseline = true;
    }

    function notify(title, text, icon) {
        var notification = notificationComponent.createObject(root, { title: title, text: text, iconName: icon });
        if (notification) {
            notification.sendEvent();
        }
    }

    Component {
        id: notificationComponent
        Notification {
            componentName: "plasma_workspace"
            eventId: "notification"
            autoDelete: true
        }
    }

    FontMetrics {
        id: compactFontMetrics
        font.pixelSize: 10
    }

    function refresh() {
        root.loading = true;
        root.errorText = "";
        helperSource.disconnectSource(root.helperCommand);
        helperSource.connectSource(root.helperCommand);
    }

    function acceptData(sourceName, data) {
        if (sourceName !== root.helperCommand) {
            return;
        }

        var stdout = data["stdout"] || "";
        if (!stdout) {
            root.loading = false;
            root.errorText = data["stderr"] || i18n("Helper is unavailable");
            return;
        }

        try {
            var payload = JSON.parse(String(stdout));
            if (!payload.providers || !Array.isArray(payload.providers)) {
                throw new Error("Invalid provider payload");
            }
            root.providers = payload.providers;
            root.announceChanges(payload.providers);
            // Record what exists so the settings page can offer a checkbox for
            // providers it could not otherwise enumerate, such as any that only
            // appear through CodexBar.
            // "," separates entries and "=" separates id from name, so strip
            // both from the name rather than let a vendor label corrupt the list.
            Plasmoid.configuration.lastProviderList = payload.providers.map(function (provider) {
                var label = String(provider.name || provider.id).replace(/[,=]/g, " ").trim();
                return String(provider.id) + "=" + label;
            }).join(",");
            root.lastUpdated = payload.fetchedAt || "";
            root.loading = false;
            root.errorText = "";
        } catch (error) {
            root.loading = false;
            root.errorText = i18n("Could not read usage data");
        }
    }

    Plasma5Support.DataSource {
        id: helperSource
        engine: "executable"
        connectedSources: []
        onNewData: function (sourceName, data) {
            root.acceptData(sourceName, data);
            disconnectSource(sourceName);
        }
    }

    Timer {
        id: refreshTimer
        interval: root.refreshSeconds * 1000
        repeat: true
        running: true
        onTriggered: root.refresh()
    }

    Component.onCompleted: root.refresh()

    compactRepresentation: Item {
        id: compact
        implicitWidth: root.horizontalPanel ? root.compactWidth : 38
        implicitHeight: root.horizontalPanel ? 28 : (root.panelProviders.length === 0 ? 38 : 94)
        Layout.minimumWidth: implicitWidth
        Layout.preferredWidth: implicitWidth
        Layout.maximumWidth: implicitWidth
        Layout.minimumHeight: implicitHeight
        Accessible.name: root.compactSummary
            ? i18n("AI limits: %1", root.compactSummary)
            : (root.statusLine ? i18n("AI limits: %1", root.statusLine) : i18n("AI limits"))

        Rectangle {
            anchors.fill: parent
            radius: 5
            color: Kirigami.Theme.textColor
            opacity: compactMouse.containsMouse ? 0.12 : 0.06
        }

        // When no provider qualifies for the panel (e.g. at startup with
        // unavailable providers hidden, or with every provider hidden or
        // untouched), show the product mark so the widget stays clickable
        // instead of shrinking to an empty 8 px strip.
        Kirigami.Icon {
            visible: root.panelProviders.length === 0
            anchors.centerIn: parent
            width: 16
            height: 16
            source: Qt.resolvedUrl("../icons/ailimits-symbolic.svg")
            isMask: true
            color: Kirigami.Theme.textColor
            Accessible.name: i18n("AI limits")
        }

        RowLayout {
            visible: root.horizontalPanel && root.panelProviders.length > 0
            anchors.fill: parent
            anchors.leftMargin: 4
            anchors.rightMargin: 4
            spacing: 10

            Repeater {
                model: root.panelProviders
                delegate: RowLayout {
                    id: horizontalProvider
                    required property var modelData
                    readonly property var percents: root.compactPercents(horizontalProvider.modelData)
                    // Read once, so the label and the meter can never both
                    // show, or both hide, for the same provider.
                    readonly property bool useMeters: root.showsSegmentMeters(horizontalProvider.modelData)
                    Layout.preferredWidth: root.compactProviderWidth(horizontalProvider.modelData)
                    Layout.fillHeight: true
                    spacing: 3

                    Kirigami.Icon {
                        Layout.preferredWidth: 16
                        Layout.preferredHeight: 16
                        source: Qt.resolvedUrl("../icons/" + horizontalProvider.modelData.symbol)
                        isMask: true
                        color: Kirigami.Theme.textColor
                        Accessible.name: horizontalProvider.modelData.name

                        // An outage on the provider's status page.
                        Rectangle {
                            visible: root.seriousIncident(horizontalProvider.modelData)
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.rightMargin: -2
                            anchors.topMargin: -2
                            width: 6
                            height: 6
                            radius: 3
                            color: Kirigami.Theme.textColor
                            border.width: 1
                            border.color: Kirigami.Theme.backgroundColor
                        }
                    }

                    QQC2.Label {
                        // In "segments" mode a meter stands in for percentages,
                        // except where there is no percentage or an exhausted
                        // window's reset.
                        visible: root.panelMode !== "bars" && !horizontalProvider.useMeters
                        text: root.panelValue(horizontalProvider.modelData)
                        font.pixelSize: 10
                        color: Kirigami.Theme.textColor
                    }

                    SegmentMeters {
                        visible: horizontalProvider.useMeters
                        Layout.alignment: Qt.AlignVCenter
                        // No columns are built while the meter is hidden or in the unused orientation.
                        percents: horizontalProvider.useMeters && root.horizontalPanel ? horizontalProvider.percents : []
                        segments: root.meterSegments
                        segmentHeight: root.meterSegmentHeight
                        columnWidth: root.meterColumnWidth
                        columnGap: root.meterColumnGap
                    }

                    // "bars": the tightest window's share (remaining, or used in
                    // used mode) as a level, filled from the bottom; hollow when unknown.
                    Rectangle {
                        visible: root.panelMode === "bars"
                        Layout.preferredWidth: 4
                        Layout.preferredHeight: 16
                        radius: 1
                        color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.3)
                        Rectangle {
                            readonly property var share: root.tightestShare(horizontalProvider.modelData)
                            anchors.bottom: parent.bottom
                            width: parent.width
                            height: share === null ? 0 : Math.round(parent.height * root.displayPercent(share) / 100)
                            radius: 1
                            color: Kirigami.Theme.textColor
                        }
                    }
                }
            }
        }

        ColumnLayout {
            visible: !root.horizontalPanel && root.panelProviders.length > 0
            anchors.fill: parent
            anchors.margins: 4
            spacing: 2

            Repeater {
                model: root.panelProviders
                delegate: RowLayout {
                    id: verticalProvider
                    required property var modelData
                    readonly property var percents: root.compactPercents(verticalProvider.modelData)
                    // Read once, so the label and the meter can never both
                    // show, or both hide, for the same provider.
                    readonly property bool useMeters: root.showsSegmentMeters(verticalProvider.modelData)
                    Layout.alignment: Qt.AlignHCenter
                    spacing: 3

                    Kirigami.Icon {
                        Layout.preferredWidth: 15
                        Layout.preferredHeight: 15
                        source: Qt.resolvedUrl("../icons/" + verticalProvider.modelData.symbol)
                        isMask: true
                        color: Kirigami.Theme.textColor
                        Accessible.name: verticalProvider.modelData.name

                        // An outage on the provider's status page.
                        Rectangle {
                            visible: root.seriousIncident(verticalProvider.modelData)
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.rightMargin: -2
                            anchors.topMargin: -2
                            width: 6
                            height: 6
                            radius: 3
                            color: Kirigami.Theme.textColor
                            border.width: 1
                            border.color: Kirigami.Theme.backgroundColor
                        }
                    }

                    QQC2.Label {
                        // In "segments" mode a meter stands in for percentages,
                        // except where there is no percentage or an exhausted
                        // window's reset.
                        visible: root.panelMode !== "bars" && !verticalProvider.useMeters
                        text: root.panelValue(verticalProvider.modelData)
                        font.pixelSize: 9
                        color: Kirigami.Theme.textColor
                    }

                    SegmentMeters {
                        visible: verticalProvider.useMeters
                        Layout.alignment: Qt.AlignVCenter
                        // No columns are built while the meter is hidden or in the unused orientation.
                        percents: verticalProvider.useMeters && !root.horizontalPanel ? verticalProvider.percents : []
                        segments: root.meterSegments
                        segmentHeight: root.meterSegmentHeight
                        columnWidth: root.meterColumnWidth
                        columnGap: root.meterColumnGap
                    }

                    // "bars": the tightest window's share (remaining, or used in
                    // used mode) as a level, filled from the bottom; hollow when unknown.
                    Rectangle {
                        visible: root.panelMode === "bars"
                        Layout.preferredWidth: 4
                        Layout.preferredHeight: 15
                        radius: 1
                        color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.3)
                        Rectangle {
                            readonly property var share: root.tightestShare(verticalProvider.modelData)
                            anchors.bottom: parent.bottom
                            width: parent.width
                            height: share === null ? 0 : Math.round(parent.height * root.displayPercent(share) / 100)
                            radius: 1
                            color: Kirigami.Theme.textColor
                        }
                    }
                }
            }
        }

        MouseArea {
            id: compactMouse
            anchors.fill: parent
            hoverEnabled: true
            onClicked: root.expanded = !root.expanded
        }
    }

    fullRepresentation: Item {
        id: popup
        // Wide enough for the longest value a row carries — Antigravity with
        // both pools exhausted and a long reset reads "Gemini 0%  ·  Claude 0%
        // · R Gemini 1d 16 Dec 03:52", which elided from the left at 470. The
        // scrollbar has a gutter of its own on the right, so its handle keeps
        // clear of the Usage buttons.
        implicitWidth: 530 + popup.barGutter
        // The gutter is always reserved, scrolling or not: a gutter that came
        // and went with the bar reflowed every row narrower or wider whenever
        // a row opened or closed.
        readonly property int barGutter: 12
        // Tall enough for five rows (the built-in four plus Antigravity, even
        // with Claude's per-model weekly windows), so the last row's Usage
        // button is not cut off; opening a row scrolls within the popup rather
        // than growing it.
        implicitHeight: Math.min(root.popupChromeHeight + popup.closedRowsHeight, 560)
        // Bumped whenever a row is added, removed, or changes its summary
        // height, so the sum re-evaluates; Repeater.itemAt() is not itself
        // a binding.
        property int rowsRevision: 0
        readonly property real closedRowsHeight: {
            popup.rowsRevision;
            var total = 0;
            var count = 0;
            for (var index = 0; index < rowsRepeater.count; index++) {
                var item = rowsRepeater.itemAt(index);
                if (item) {
                    total += item.summaryHeight;
                    count++;
                }
            }
            return total + Math.max(0, count - 1) * rowsColumn.spacing;
        }
        Layout.minimumWidth: implicitWidth
        Layout.minimumHeight: implicitHeight

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 16
            anchors.rightMargin: 16 + popup.barGutter
            spacing: 12

            RowLayout {
                Layout.fillWidth: true
                spacing: 10

                Kirigami.Icon {
                    Layout.preferredWidth: 28
                    Layout.preferredHeight: 28
                    // The product mark: the bars over the gauge track, the
                    // same shapes the store logo and hero carry.
                    source: Qt.resolvedUrl("../icons/ailimits-symbolic.svg")
                    isMask: true
                    color: Kirigami.Theme.textColor
                    Accessible.name: i18n("AI limits")
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 1
                    QQC2.Label {
                        text: i18n("AI limits")
                        font.bold: true
                        font.pixelSize: 17
                    }
                    QQC2.Label {
                        text: root.statusLine
                        color: Kirigami.Theme.disabledTextColor
                        font.pixelSize: 11
                        elide: Text.ElideRight
                        Layout.fillWidth: true
                    }
                }

                QQC2.Button {
                    id: refreshButton
                    text: i18n("Refresh")
                    // 28×28, so it sits on the same centre line and at the
                    // same size as the provider rows' Usage buttons. A
                    // RowLayout sizes its children from the attached Layout
                    // properties — width and height are ignored in here.
                    Layout.preferredWidth: 28
                    Layout.preferredHeight: 28
                    icon.name: "view-refresh"
                    display: QQC2.AbstractButton.IconOnly
                    enabled: !root.loading
                    Accessible.name: i18n("Refresh AI limits")
                    onClicked: root.refresh()
                }
            }

            QQC2.ScrollView {
                id: rowsView
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                // The rows' width is bound to the popup's width, so horizontal
                // scrolling is never meaningful; keeping the bar off also
                // reclaims the height it would otherwise take from the rows.
                QQC2.ScrollBar.horizontal.policy: QQC2.ScrollBar.AlwaysOff
                // The vertical bar lives in the popup's reserved right gutter
                // rather than over the rows: the rows' Usage buttons keep the
                // Refresh button's right edge, and the handle sits as far from
                // them as from the popup's edge.
                rightPadding: 0
                leftPadding: 0
                QQC2.ScrollBar.vertical: PlasmaComponents3.ScrollBar {
                    parent: popup
                    x: popup.width - Math.round((16 + popup.barGutter - 4 + width) / 2)
                    y: 16 + rowsView.y
                    height: rowsView.height
                }

                ColumnLayout {
                    id: rowsColumn
                    width: popup.width - 32 - popup.barGutter
                    spacing: 5

                    Repeater {
                        id: rowsRepeater
                        model: root.displayedProviders
                        onItemAdded: popup.rowsRevision++
                        onItemRemoved: popup.rowsRevision++
                        delegate: ProviderRow {
                            required property var modelData
                            provider: modelData
                            showPace: root.showPace
                            showUsed: root.showUsed
                            onSummaryHeightChanged: popup.rowsRevision++
                            expanded: root.expandedRows[String(modelData.id || "")] === true
                            onToggled: {
                                var next = Object.assign(Object.create(null), root.expandedRows);
                                var id = String(modelData.id || "");
                                next[id] = !next[id];
                                root.expandedRows = next;
                            }
                            resetHint: root.exhaustedReset(modelData)
                        }
                    }

                    QQC2.Label {
                        visible: root.displayedProviders.length === 0
                        Layout.fillWidth: true
                        text: i18n("No providers are enabled for display.")
                        color: Kirigami.Theme.disabledTextColor
                        wrapMode: Text.WordWrap
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 1
                color: Kirigami.Theme.textColor
                opacity: 0.12
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8

                QQC2.Label {
                    Layout.fillWidth: true
                    text: root.lastUpdated
                        ? i18n("Updated %1", root.formatTimestamp(root.lastUpdated))
                        : i18n("Waiting for usage data")
                    color: Kirigami.Theme.disabledTextColor
                    font.pixelSize: 10
                    elide: Text.ElideRight
                }
            }
        }
    }
}
