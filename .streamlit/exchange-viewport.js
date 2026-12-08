const chart = document.getElementById("exchange-viewport");
const toolbar = document.querySelector(".st-key-exchange_toolbar");
if (!chart || !toolbar || chart.viewportMounted) return;
chart.viewportMounted = true;
const views = JSON.parse(chart.dataset.views);
const motion = matchMedia("(prefers-reduced-motion: reduce)");
const selection = () => toolbar.querySelector('[role="radio"][aria-checked="true"]')?.textContent.trim() || "3M";
const axisRange = (range, dates) => range.map(value => dates
    ? (typeof value === "number" ? value : Date.parse(String(value).replace(" ", "T").replace(/Z?$/, "Z")))
    : Number(value));
const xRange = values => values.map(value => new Date(value).toISOString());
const ready = window.pesoPlotlyReady || new Promise(resolve => {
    window.addEventListener("peso-plotly-ready", () => resolve(window.pesoPlotlyReady), {once: true});
});

ready.then(async plotly => {
    if (!chart.isConnected) return;
    let settled = selection();
    const initial = views[settled];
    figure.layout.xaxis.range = initial.x;
    figure.layout.yaxis.range = initial.y;
    chart.replaceChildren();
    await plotly.newPlot(chart, figure.data, figure.layout, {
        responsive: true, displaylogo: false, scrollZoom: false, displayModeBar: true,
        modeBarButtons: [["pan2d", "zoom2d", "resetScale2d", "toImage"]],
        toImageButtonOptions: {filename: "usd-php-chart", scale: 2},
    });
    let running = false;

    async function update() {
        if (running) return;
        running = true;
        try {
            while (chart.isConnected && settled !== selection()) {
                const target = selection();
                const next = views[target];
                const fromX = axisRange(chart.layout.xaxis.range, true);
                const fromY = axisRange(chart.layout.yaxis.range, false);
                const toX = axisRange(next.x, true);
                const magnitude = Math.abs(Math.log((toX[1] - toX[0]) / (fromX[1] - fromX[0])));
                const duration = Math.min(1550, 420 + magnitude * 220);
                const start = performance.now();
                let fraction = 0;
                do {
                    const now = motion.matches ? start + duration : await new Promise(requestAnimationFrame);
                    if (!chart.isConnected || target !== selection()) break;
                    fraction = Math.min(1, (now - start) / duration);
                    const eased = fraction * fraction * (3 - 2 * fraction);
                    const tween = (from, to) => from.map((value, i) => value + (to[i] - value) * eased);
                    await plotly.relayout(chart, {
                        "xaxis.range": xRange(tween(fromX, toX)),
                        "xaxis.autorange": false,
                        "yaxis.range": tween(fromY, next.y),
                        "yaxis.autorange": false,
                    });
                } while (fraction < 1);
                if (fraction === 1) settled = target;
                else settled = undefined;
            }
        } catch (error) {
            console.error("Exchange-rate viewport transition:", error);
        } finally {
            running = false;
        }
    }

    const observer = new MutationObserver(update);
    observer.observe(toolbar, {subtree: true, childList: true, attributes: true, attributeFilter: ["aria-checked"]});
    const resize = new ResizeObserver(() => {
        if (chart.isConnected && chart.clientWidth) plotly.Plots.resize(chart);
    });
    resize.observe(chart);
    const lifecycle = new MutationObserver(() => {
        if (chart.isConnected) return;
        lifecycle.disconnect();
        observer.disconnect();
        resize.disconnect();
        plotly.purge(chart);
    });
    lifecycle.observe(chart.closest('[data-testid="stMain"]') || document.body, {subtree: true, childList: true});
    update();
}).catch(error => {
    console.error("Exchange-rate chart initialization:", error);
    if (!chart.isConnected) return;
    const status = document.createElement("p");
    status.className = "plot-status";
    status.setAttribute("role", "status");
    status.textContent = "Exchange-rate chart unavailable. Reload to retry, or open the data table.";
    chart.replaceChildren(status);
});
