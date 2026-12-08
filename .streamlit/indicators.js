const ease = t => t < .5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2;
const frame = () => new Promise(requestAnimationFrame);
const parseDate = value => Date.parse(value + "T00:00:00Z");
const dateString = value => new Date(value).toISOString();
const number = new Intl.NumberFormat("en-US", {minimumFractionDigits: 2, maximumFractionDigits: 2});
const signed = new Intl.NumberFormat("en-US", {minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: "always"});
const close = (range, target) => {
    const span = range[1] - range[0];
    return Math.max(...range.map((value, index) => Math.abs(value - target[index]))) <= span * .35;
};
const compatible = (a, b) => a?.unit === b.unit && a?.compatibility === b.compatibility;
const fxKey = data => JSON.stringify([data.frequency, data.dates, data.fx]);
const displayValue = (value, unit) => {
    if (value == null) return "Unavailable";
    if (unit === "%") return `${number.format(value)}%`;
    if (unit === "US$ billions") return `$${number.format(value)}B`;
    return `${number.format(value)} ${unit}`;
};

function createComparison(root) {
    const plot = root.querySelector(".indicator-plot");
    const fields = [...root.querySelectorAll(".indicator-kpis strong")];
    const details = [...root.querySelectorAll(".indicator-kpis small")];
    const gauge = root.querySelector(".indicator-correlation-gauge i");
    const description = root.querySelector(".indicator-description");
    const association = root.querySelector(".indicator-association");
    const sources = root.querySelector(".indicator-sources");
    const note = root.querySelector(".indicator-data-note");
    const empty = root.querySelector(".indicator-empty");
    const motion = matchMedia("(prefers-reduced-motion: reduce)");
    const lifetime = new AbortController();
    let wanted;
    let drawn;
    let settled;
    let pose;
    let kpis;
    let kpiData;
    let running = false;
    let initialized = false;
    let plotly;

    function text(element, value, animate) {
        if (element.textContent === value) return;
        element.getAnimations().forEach(animation => animation.cancel());
        element.textContent = value;
        if (animate && !motion.matches) {
            element.animate([{opacity: .68, transform: "translateY(2px)"}, {opacity: 1, transform: "none"}],
                {duration: 180, easing: "ease-out"});
        }
    }

    function showMetadata(data, animate) {
        text(description, data.description, animate);
        text(details[2], data.sparse ? "Sparse year-end and monthly observations" : data.frequency === "Y" ? "Annual" : "Monthly", animate);
        text(association, data.association ?? "", animate);
        const missing = data.series?.some(value => value == null) ? " Gaps indicate missing observations." : "";
        text(sources, `Sources: Frankfurter and ${data.source}. Both series are compared over the same periods.${missing}`, animate);
        note.hidden = !data.dataNote;
        text(note, data.dataNote ?? "", animate);
        empty.hidden = Boolean(data.dates);
    }

    function renderKpis(values, latestData, replaceLatest = false) {
        text(fields[0], displayValue(values.latest, latestData.unit), replaceLatest);
        text(details[0], latestData.latestPeriod ?? "Unavailable", replaceLatest);
        fields[0].title = latestData.latest == null ? "" : `${latestData.latest} ${latestData.unit} · ${latestData.latestPeriod}`;
        fields[1].textContent = values.correlation == null ? "Unavailable" : signed.format(values.correlation);
        fields[2].textContent = String(Math.round(values.count));
        const value = values.correlation ?? 0;
        const sign = value < 0 ? "negative" : value > 0 ? "positive" : "zero";
        fields[1].dataset.sign = sign;
        gauge.dataset.sign = sign;
        gauge.style.left = `${50 + Math.min(value, 0) * 50}%`;
        gauge.style.width = `${Math.abs(value) * 50}%`;
        kpiData = latestData;
    }

    function theme() {
        const dark = root.closest('[data-testid="stApp"]')?.dataset.pesoTheme === "dark";
        return dark
            ? {color: "#f8fafc", hoverlabel: {bgcolor: "#1e293b", bordercolor: "#334155", font: {color: "#f8fafc"}}}
            : {color: "#0f172a", hoverlabel: {bgcolor: "#fff", bordercolor: "#cbd5e1", font: {color: "#0f172a"}}};
    }

    function charts(data) {
        const dates = data.dates ?? [];
        const period = data.sparse ? "Sparse year-end and monthly observations" : data.frequency === "Y" ? "Annual" : "Monthly";
        return [
            {x: dates, y: data.fx ?? [], yaxis: "y", name: "Average USD/PHP", mode: "lines",
                line: {color: "#14b8a6", width: 2.5}, connectgaps: false,
                hovertemplate: `₱%{y:.2f} per US dollar · ${period}<extra>Average USD/PHP</extra>`},
            {x: dates, y: data.series ?? [], yaxis: "y2", name: data.name, mode: data.sparse ? "lines+markers" : "lines",
                marker: {size: 5}, line: {color: "#f59e0b", width: 2.5}, connectgaps: false,
                hovertemplate: `%{y:,.2f}${data.unit === "%" ? "%" : " " + data.unit} · ${period}<extra>${data.name}</extra>`},
        ];
    }

    function targetPose(data) {
        return {x: data.coverage?.map(parseDate) ?? pose?.x ?? [Date.UTC(2000, 0, 1), Date.UTC(2001, 0, 1)],
            fx: data.fxRange ?? pose?.fx ?? [0, 1], series: data.seriesRange ?? pose?.series ?? [0, 1]};
    }

    function ranges(view, moveX, moveFx, moveSeries) {
        return {
            ...(moveX && {"xaxis.range": view.x.map(dateString)}),
            ...(moveFx && {"yaxis.range": view.fx}),
            ...(moveSeries && {"yaxis2.range": view.series}),
        };
    }

    async function init(data) {
        pose = targetPose(data);
        kpis = {latest: data.latest ?? null, correlation: data.correlation ?? null, count: data.count};
        const {color, hoverlabel} = theme();
        const grid = {fixedrange: true, zeroline: false, gridcolor: "rgba(148,163,184,.17)"};
        const dateFormat = data.frequency === "Y" ? "%Y" : "%b %Y";
        await plotly.newPlot(plot, charts(data), {
            height: 380, margin: {l: 88, r: 18, t: 28, b: 36},
            paper_bgcolor: "transparent", plot_bgcolor: "transparent",
            font: {family: "Inter, system-ui, sans-serif", size: 12, color},
            hoverlabel, hovermode: "x unified", hoversubplots: "axis", dragmode: false,
            legend: {orientation: "h", y: 1.13},
            xaxis: {type: "date", anchor: "y2", range: pose.x.map(dateString),
                hoverformat: dateFormat, fixedrange: true, showgrid: false,
                showspikes: true, spikemode: "across", spikesnap: "cursor"},
            yaxis: {...grid, domain: [.56, 1], title: {text: "PHP per USD"}, range: pose.fx},
            yaxis2: {...grid, domain: [0, .44], title: {text: data.unit}, range: pose.series},
        }, {displayModeBar: false, responsive: true});
        drawn = settled = data;
        initialized = true;
        showMetadata(data, false);
        renderKpis(kpis, data);
    }

    async function transition(data) {
        const previous = drawn;
        const from = pose;
        const to = targetPose(data);
        const changedUnit = previous.unit !== data.unit;
        const moveX = from.x.some((value, index) => value !== to.x[index]);
        const moveFx = from.fx.some((value, index) => value !== to.fx[index]);
        const moveSeries = !changedUnit && from.series.some((value, index) => value !== to.series[index]);
        const updateFx = fxKey(previous) !== fxKey(data);
        const previousKpiData = kpiData;
        const keepLatest = compatible(previousKpiData, data);
        const fromKpis = {...kpis};
        const duration = previous.frequency !== data.frequency
            ? (changedUnit && moveX ? 1350 : 1120)
            : changedUnit ? 1020 : close(from.series, to.series) && !moveX ? 780 : 980;
        const nextCharts = charts(data);
        const indices = updateFx ? [0, 1] : [1];
        const dataPatch = Object.fromEntries(["x", "y", "name", "hovertemplate", "mode", "marker"].map(key =>
            [key, indices.map(index => nextCharts[index][key])]));
        const start = performance.now();
        let switched = false;
        showMetadata(data, true);
        // Hover resumes when the selected series, unit and viewport all agree.
        plotly.Fx.unhover(plot);
        plot.classList.add("indicator-transitioning");
        while (!lifetime.signal.aborted && wanted === data) {
            const time = motion.matches ? start + duration : await frame();
            if (lifetime.signal.aborted || wanted !== data) break;
            const progress = Math.min(1, (time - start) / duration);
            const fraction = ease(progress);
            const lerp = (a, b) => a.map((v, i) => v + (b[i] - v) * fraction);
            const handover = !switched && (progress >= .48 || !data.dates);
            const view = {
                x: lerp(from.x, to.x), fx: lerp(from.fx, to.fx),
                series: changedUnit ? (switched || handover ? to.series : from.series) : lerp(from.series, to.series),
            };
            const layout = ranges(view, moveX, moveFx, moveSeries);
            if (handover) {
                layout["yaxis2.title.text"] = data.unit;
                if (changedUnit) layout["yaxis2.range"] = to.series;
                layout["xaxis.hoverformat"] = data.frequency === "Y" ? "%Y" : "%b %Y";
                await plotly.update(plot, dataPatch, layout, indices);
                drawn = data;
                switched = true;
                if (!motion.matches) {
                    plot.querySelectorAll(".scatterlayer .trace").forEach((node, index) => {
                        if (index === 1 || updateFx) node.animate([{opacity: .65}, {opacity: 1}], {duration: 180});
                    });
                }
            } else if (Object.keys(layout).length) {
                await plotly.relayout(plot, layout);
            }
            pose = view;
            if (lifetime.signal.aborted || wanted !== data) break;
            const sample = (a, b) => a == null || b == null ? b : progress === 1 ? b : a + (b - a) * fraction;
            const latestData = keepLatest || switched ? data : previousKpiData;
            kpis = {
                latest: keepLatest ? sample(fromKpis.latest, data.latest ?? null) : latestData.latest ?? null,
                correlation: sample(fromKpis.correlation, data.correlation ?? null),
                count: sample(fromKpis.count, data.count),
            };
            renderKpis(kpis, latestData, !keepLatest && kpiData !== latestData);
            if (progress === 1) { settled = data; break; }
        }
    }

    async function pump() {
        if (running) return;
        running = true;
        try {
            if (!plotly) {
                plotly = await (window.pesoPlotlyReady || new Promise(resolve => {
                    window.addEventListener("peso-plotly-ready", () => resolve(window.pesoPlotlyReady),
                        {once: true, signal: lifetime.signal});
                    lifetime.signal.addEventListener("abort", () => resolve(null), {once: true});
                }));
                if (!plotly || lifetime.signal.aborted) return;
            }
            if (!initialized) await init(wanted);
            while (settled !== wanted && !lifetime.signal.aborted) await transition(wanted);
        } catch (error) {
            console.error("Economic indicator chart:", error);
            empty.textContent = "The comparison chart could not be loaded.";
            empty.hidden = false;
        } finally {
            plot.classList.remove("indicator-transitioning");
            running = false;
        }
    }

    window.addEventListener("peso-theme-changed", () => {
        if (!initialized) return;
        const {color, hoverlabel} = theme();
        plotly.relayout(plot, {"font.color": color, hoverlabel});
    }, {signal: lifetime.signal});

    return {
        update(data) {
            if (JSON.stringify(data) === JSON.stringify(wanted)) return;
            wanted = data;
            void pump();
        },
        dispose() {
            lifetime.abort();
            if (initialized) plotly.purge(plot);
        },
    };
}

export default function({parentElement, data}) {
    const root = parentElement.querySelector(".indicator-comparison");
    if (!root) return;
    root.comparison ||= createComparison(root);
    root.comparison.update(data);
    return () => requestAnimationFrame(() => {
        if (!root.isConnected) root.comparison.dispose();
    });
}
