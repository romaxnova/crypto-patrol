/* Wallet screening UI.
 *
 * Every value coming back from the API is written with textContent or as a
 * DOM property — never by assigning a built HTML string. The previous version
 * had the server interpolate the user's address into an HTML fragment which
 * jQuery's .append() then evaluated, so `0x"><script>` was executable. Building
 * nodes instead of markup removes that class of bug rather than escaping around it.
 */
(function () {
    "use strict";

    var form = document.getElementById("scan-form");
    var input = document.getElementById("address");
    var button = document.getElementById("scan-button");
    var errorBox = document.getElementById("form-error");
    var results = document.getElementById("results");
    var cyInstance = null;

    var RATING_TEXT = {
        CRITICAL: "Critical — do not proceed without escalation.",
        HIGH: "High — enhanced due diligence required.",
        MEDIUM: "Medium — review the flagged counterparties.",
        LOW: "Low — nothing significant surfaced.",
        MINIMAL: "Minimal — no listed exposure found."
    };

    function showError(message) {
        errorBox.textContent = message;
        errorBox.hidden = false;
    }

    function clearError() {
        errorBox.textContent = "";
        errorBox.hidden = true;
    }

    function cell(row, text, className) {
        var td = document.createElement("td");
        td.textContent = text;
        if (className) { td.className = className; }
        row.appendChild(td);
        return td;
    }

    function formatVolume(volumes) {
        return Object.keys(volumes).map(function (asset) {
            return volumes[asset].total.toFixed(4) + " " + asset;
        }).join(", ") || "—";
    }

    function renderFindings(findings) {
        var list = document.getElementById("findings");
        list.replaceChildren();
        findings.forEach(function (finding) {
            var li = document.createElement("li");
            li.className = "finding finding-" + finding.severity;

            var title = document.createElement("strong");
            title.textContent = finding.title;

            var detail = document.createElement("span");
            detail.textContent = finding.detail;

            li.append(title, detail);
            list.appendChild(li);
        });
    }

    function renderCounterparties(counterparties) {
        var body = document.getElementById("counterparties");
        body.replaceChildren();

        if (!counterparties.length) {
            var empty = document.createElement("tr");
            var td = cell(empty, "No counterparties with non-zero value transfers.");
            td.colSpan = 6;
            td.className = "muted";
            body.appendChild(empty);
            return;
        }

        counterparties.forEach(function (cp) {
            var row = document.createElement("tr");
            if (cp.sanctioned) { row.className = "row-flagged"; }

            cell(row, cp.address, "mono");

            var nameCell = cell(row, cp.name);
            if (cp.sanctioned) {
                var badge = document.createElement("span");
                badge.className = "badge badge-critical";
                badge.textContent = "LISTED";
                nameCell.appendChild(badge);
            }

            cell(row, cp.category.replace(/_/g, " "));
            cell(row, String(cp.tx_count), "num");
            cell(row, cp.exposure_share.toFixed(1) + "%", "num");
            cell(row, formatVolume(cp.volumes));
            body.appendChild(row);
        });
    }

    function renderGraph(elements) {
        var container = document.getElementById("cy");
        if (typeof cytoscape !== "function") {
            container.textContent =
                "Graph unavailable — the visualisation library could not be loaded. " +
                "The counterparty table above has the same data.";
            return;
        }
        if (cyInstance) { cyInstance.destroy(); }

        cyInstance = cytoscape({
            container: container,
            elements: elements,
            style: [
                {
                    selector: "node",
                    style: {
                        "background-color": "#4d7cfe",
                        label: "data(label)",
                        color: "#12203d",
                        "font-size": "10px",
                        "text-valign": "bottom",
                        "text-margin-y": 6,
                        "text-background-color": "#ffffff",
                        "text-background-opacity": 0.75,
                        "text-background-padding": 2,
                        width: 22,
                        height: 22
                    }
                },
                {
                    selector: 'node[kind = "subject"]',
                    style: { "background-color": "#f5a524", width: 40, height: 40, "font-size": "12px" }
                },
                {
                    selector: "node[?sanctioned]",
                    style: { "background-color": "#e5484d", width: 30, height: 30 }
                },
                {
                    selector: "edge",
                    style: {
                        width: 1.5,
                        "line-color": "#c2ccdd",
                        "target-arrow-color": "#c2ccdd",
                        "target-arrow-shape": "triangle",
                        "curve-style": "bezier",
                        label: "data(label)",
                        "font-size": "8px",
                        color: "#7a8699",
                        "text-rotation": "autorotate"
                    }
                },
                {
                    selector: "edge[?sanctioned]",
                    style: { "line-color": "#e5484d", "target-arrow-color": "#e5484d", width: 2.5 }
                }
            ],
            layout: { name: "cose", padding: 24, animate: false },
            wheelSensitivity: 0.2,
            minZoom: 0.2,
            maxZoom: 3
        });
        cyInstance.fit(undefined, 30);
    }

    function render(report) {
        document.getElementById("result-address").textContent = report.address;

        var meta = [
            report.activity.transfers_analysed + " transfers analysed",
            report.activity.unique_counterparties + " counterparties",
            "balance " + report.balance_eth.toFixed(4) + " ETH"
        ];
        if (report.activity.reverted_excluded) {
            meta.push(report.activity.reverted_excluded + " reverted excluded");
        }
        if (report.demo_data) { meta.push("synthetic demo data"); }
        if (report.cached) { meta.push("cached result"); }
        document.getElementById("result-meta").textContent = meta.join(" · ");

        var rating = report.risk.rating;
        var ring = document.getElementById("score-ring");
        ring.dataset.rating = rating;
        document.getElementById("score-value").textContent = String(Math.round(report.risk.score));
        document.getElementById("result-rating").textContent =
            RATING_TEXT[rating] || rating;

        renderFindings(report.findings);
        renderCounterparties(report.counterparties);
        renderGraph(report.graph || []);

        results.hidden = false;
    }

    form.addEventListener("submit", function (event) {
        event.preventDefault();
        clearError();

        var address = input.value.trim();
        if (!address) {
            showError("Enter an Ethereum address.");
            return;
        }

        button.disabled = true;
        button.textContent = "Screening…";

        fetch("/api/scan", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ address: address })
        })
            .then(function (response) {
                return response.json().then(function (body) {
                    if (!response.ok) { throw new Error(body.error || "Screening failed."); }
                    return body;
                });
            })
            .then(render)
            .catch(function (error) {
                results.hidden = true;
                showError(error.message || "Could not reach the screening service.");
            })
            .finally(function () {
                button.disabled = false;
                button.textContent = "Screen";
            });
    });

    // Let /scan?address=0x… screen immediately, so the homepage form can hand off.
    var prefill = new URLSearchParams(window.location.search).get("address");
    if (prefill) {
        input.value = prefill;
        form.requestSubmit();
    }
})();
