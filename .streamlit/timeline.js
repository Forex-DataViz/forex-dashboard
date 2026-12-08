(() => {
    const stage = document.querySelector(".st-key-history_stage");
    const track = document.querySelector(".st-key-timeline_controls");
    const chart = document.getElementById("history-viewport");
    if (!stage || !track) return;
    if (window.pesoTimeline?.stage === stage && window.pesoTimeline.track === track &&
        window.pesoTimeline.chart === chart) {
        window.pesoTimeline.refresh();
        return;
    }
    window.pesoTimeline?.dispose();

    const easing = "cubic-bezier(0.22, 1, 0.36, 1)";
    const motion = matchMedia("(prefers-reduced-motion: reduce)");
    const lifetime = new AbortController();
    const listener = {signal: lifetime.signal};
    const tooltip = () => document.getElementById("timeline-tooltip");
    const titles = () => JSON.parse(tooltip()?.dataset.titles || "[]");
    const eventPanel = () => stage.querySelector(".timeline-event");
    const buttons = () => [...track.querySelectorAll("button")];
    const yearOf = button => button?.textContent.trim();
    const status = () => document.getElementById("timeline-navigation-status");
    const showStatus = year => {
        const element = status();
        const title = titles().find(text => text.startsWith(year + " ·"));
        if (element) element.textContent = title ? `Moving to ${title}` : "";
    };
    const updateOverflow = () => {
        track.dataset.moreYears = String(track.scrollLeft + track.clientWidth < track.scrollWidth - 2);
    };
    const yearButton = year => buttons().find(button => yearOf(button) === year);
    const rateFormat = new Intl.NumberFormat("en-US", {minimumFractionDigits: 3, maximumFractionDigits: 3});
    const percentFormat = new Intl.NumberFormat("en-US", {minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: "always"});
    const animations = new Set();
    let display;
    let pending;
    let activeYear;
    let countFrame = 0;
    let chartTarget;
    let cameraYear;
    let movingChart = false;
    let refreshFrame = 0;
    let timeout = 0;
    const transitionDuration = years => Math.min(1850, 640 + 49 * years);

    function animate(element, frames, duration, options = {}) {
        if (!element || motion.matches) return;
        const animation = element.animate(frames, {duration, easing, ...options});
        animations.add(animation);
        animation.finished.then(() => animations.delete(animation), () => animations.delete(animation));
        return animation;
    }

    function cancelAnimations() {
        cancelAnimationFrame(countFrame);
        animations.forEach(animation => animation.cancel());
        animations.clear();
    }

    function positionIndicator(year, reveal = false) {
        const button = yearButton(year);
        if (!button) return;
        const rect = button.getBoundingClientRect();
        const trackRect = track.getBoundingClientRect();
        track.style.setProperty("--timeline-x", `${rect.left - trackRect.left + track.scrollLeft}px`);
        track.style.setProperty("--timeline-width", `${rect.width}px`);
        track.style.setProperty("--timeline-y", `${rect.top - trackRect.top}px`);
        track.style.setProperty("--timeline-height", `${rect.height}px`);
        track.dataset.ready = "true";
        const labels = titles();
        buttons().forEach((item, index) => {
            item.setAttribute("aria-pressed", String(yearOf(item) === activeYear));
            if (labels[index]) item.setAttribute("aria-label", labels[index]);
        });
        updateOverflow();
        if (reveal && track.scrollWidth > track.clientWidth && (rect.left < trackRect.left || rect.right > trackRect.right)) {
            const offset = rect.left - trackRect.left + track.scrollLeft;
            track.scrollTo({left: offset - (track.clientWidth - rect.width) / 2,
                            behavior: motion.matches ? "instant" : "smooth"});
        }
    }

    function snapshot(panel) {
        const summary = panel.querySelector(".timeline-summary");
        const cards = [...panel.querySelectorAll(".timeline-kpi")];
        return {
            year: panel.dataset.year,
            summary: summary.cloneNode(true),
            metrics: cards.map(card => {
                const value = card.querySelector("[data-number]");
                const number = card.querySelector(".timeline-number");
                return {
                    value, number, target: value.dataset.number === "" ? null : Number(value.dataset.number),
                    exact: number.textContent, current: value.dataset.number === "" ? null : Number(value.dataset.number),
                    color: getComputedStyle(value).color, detail: card.querySelector("small"),
                    arrow: card.querySelector(".timeline-direction"),
                };
            }),
        };
    }

    function crossfade(current, previous, moving = false) {
        if (!previous || motion.matches) return;
        const ghost = previous.cloneNode(true);
        ghost.classList.add("timeline-ghost");
        ghost.setAttribute("aria-hidden", "true");
        current.after(ghost);
        const offset = moving ? "translateY(5px)" : "none";
        animate(current, [{opacity: 0, transform: offset}, {opacity: 1, transform: "none"}], 200);
        const fading = animate(ghost, [{opacity: 1}, {opacity: 0}], 200);
        fading.finished.then(() => ghost.remove(), () => ghost.remove());
    }

    function animateEvent(panel) {
        const previous = display;
        display = snapshot(panel);
        if (!previous || motion.matches) return;
        crossfade(panel.querySelector(".timeline-summary"), previous.summary, true);
        const metrics = display.metrics;
        metrics.forEach((metric, index) => {
            const prior = previous.metrics[index];
            crossfade(metric.detail, prior.detail);
            crossfade(metric.arrow, prior.arrow);
            animate(metric.value, [{color: prior.color}, {color: metric.color}], 250);
        });
        const start = performance.now();
        const tick = now => {
            const progress = Math.min(Math.max((now - start) / 500, 0), 1);
            const eased = 1 - (1 - progress) ** 3;
            metrics.forEach((metric, index) => {
                const from = previous.metrics[index].current;
                if (metric.target === null || from === null || progress === 1) {
                    metric.current = metric.target;
                    metric.number.textContent = metric.exact;
                    return;
                }
                metric.current = from + (metric.target - from) * eased;
                metric.number.textContent = index === 4
                    ? `${percentFormat.format(metric.current)}%` : `₱${rateFormat.format(metric.current)}`;
            });
            if (progress < 1) countFrame = requestAnimationFrame(tick);
        };
        tick(start);
    }

    const views = chart ? JSON.parse(chart.dataset.views) : {};
    const utc = value => Date.parse(value + "Z");
    const toPose = view => ({x: view.x.map(utc), y: view.y, window: view.window.map(utc)});
    const dateString = value => new Date(value).toISOString();
    let pose;

    function moveChart(year) {
        if (!views[year] || chartTarget === year) return;
        chart.dataset.targetYear = year;
        if (!movingChart && chart.dataset.year === year) {
            cameraYear = year;
            if (!pending) showStatus();
            return;
        }
        chartTarget = year;
        if (movingChart) return;
        movingChart = true;
        animateViewport().catch(error => console.error("Historical chart transition failed", error))
            .finally(() => {
                movingChart = false;
                if (!pending && (cameraYear === activeYear || !chart.classList.contains("js-plotly-plot"))) showStatus();
            });
    }

    async function animateViewport() {
        const plotly = await chart.plotReady;
        if (!plotly || lifetime.signal.aborted) return;
        pose ||= toPose(views[chart.dataset.year]);
        if (chartTarget === chart.dataset.year) {
            cameraYear = chartTarget;
            chartTarget = undefined;
        }
        while (chartTarget && !lifetime.signal.aborted) {
            const destination = chartTarget;
            const view = views[destination];
            const from = pose;
            const to = toPose(view);
            const years = Math.abs(to.window[0] - from.window[0]) / (365.25 * 86400000);
            const duration = transitionDuration(years);
            const start = performance.now();
            if (!motion.matches) {
                await plotly.restyle(chart, {visible: false}, [1]);
            }
            let progress;
            do {
                const now = motion.matches ? start + duration : await new Promise(requestAnimationFrame);
                if (chartTarget !== destination || lifetime.signal.aborted) break;
                progress = Math.min(1, (now - start) / duration);
                const fraction = progress * progress * (3 - 2 * progress);
                const lerp = (values, targets) => values.map((value, i) => value + (targets[i] - value) * fraction);
                pose = {x: lerp(from.x, to.x), y: lerp(from.y, to.y), window: lerp(from.window, to.window)};
                const [left, right] = pose.window.map(dateString);
                await plotly.relayout(chart, {
                    "xaxis.range": pose.x.map(dateString),
                    "yaxis.range": pose.y,
                    "yaxis.tickmode": progress === 1 ? "linear" : "auto",
                    "yaxis.dtick": view.dtick,
                    "shapes[0].x0": left, "shapes[0].x1": right,
                    "shapes[1].x0": left, "shapes[1].x1": left,
                    "shapes[2].x0": right, "shapes[2].x1": right,
                    annotations: progress === 1 ? view.annotations : [],
                });
            } while (progress < 1 && chartTarget === destination && !lifetime.signal.aborted);
            if (progress !== 1 || chartTarget !== destination || lifetime.signal.aborted) continue;
            await plotly.restyle(chart, {
                x: [view.markers.map(row => row[1])], y: [view.markers.map(row => row[2])],
                text: [view.markers.map(row => row[0])], visible: true,
            }, [1]);
            if (chartTarget === destination) {
                chart.dataset.year = destination;
                cameraYear = destination;
                chartTarget = undefined;
            }
        }
    }

    function refresh() {
        const panel = eventPanel();
        if (!panel) return;
        const year = panel.dataset.year;
        if (pending && pending !== year) return;
        if (!activeYear) {
            activeYear = year;
            display = snapshot(panel);
            positionIndicator(year, true);
            return;
        }
        if (activeYear === year && !pending) {
            positionIndicator(year, true);
            return;
        }
        cancelAnimations();
        clearTimeout(timeout);
        pending = undefined;
        activeYear = year;
        positionIndicator(year, true);
        if (display.year !== year) animateEvent(panel);
        else {
            display.metrics.forEach(metric => { metric.number.textContent = metric.exact; metric.current = metric.target; });
        }
        moveChart(year);
    }

    function schedule() {
        cancelAnimationFrame(refreshFrame);
        refreshFrame = requestAnimationFrame(refresh);
    }

    function select(year) {
        if (!year || year === (pending || activeYear)) return;
        cancelAnimations();
        track.style.setProperty("--timeline-duration", `${transitionDuration(Math.abs(Number(year) - Number(pending || activeYear)))}ms`);
        pending = year;
        showStatus(year);
        positionIndicator(year, true);
        moveChart(year);
        clearTimeout(timeout);
        timeout = setTimeout(() => {
            pending = undefined;
            const actual = eventPanel()?.dataset.year;
            if (actual) moveChart(actual);
            refresh();
        }, 5000);
    }

    function hideTooltip() {
        tooltip()?.classList.remove("is-visible");
    }

    function showTooltip(target) {
        const button = target.closest("button");
        const tip = tooltip();
        if (!button || !tip) return;
        const title = titles().find(text => text.startsWith(yearOf(button) + " ·"));
        if (!title) return;
        tip.textContent = title;
        const rect = button.getBoundingClientRect();
        const half = tip.offsetWidth / 2;
        tip.style.left = Math.min(innerWidth - half - 8, Math.max(half + 8, rect.left + rect.width / 2)) + "px";
        tip.style.top = rect.top - 8 + "px";
        tip.classList.add("is-visible");
    }

    track.addEventListener("click", event => {
        const button = event.target.closest("button");
        if (button) select(yearOf(button));
    }, {...listener, capture: true});
    track.addEventListener("pointerover", event => showTooltip(event.target), listener);
    track.addEventListener("focusin", event => showTooltip(event.target), listener);
    track.addEventListener("pointerout", event => {
        if (!event.target.closest("button")?.contains(event.relatedTarget)) hideTooltip();
    }, listener);
    track.addEventListener("focusout", hideTooltip, listener);
    track.addEventListener("scroll", () => { hideTooltip(); updateOverflow(); }, {...listener, passive: true});
    const resize = new ResizeObserver(() => positionIndicator(pending || activeYear, true));
    resize.observe(track);
    const observer = new MutationObserver(records => {
        if (records.some(record => !record.target.closest?.(".timeline-number, .timeline-ghost"))) schedule();
    });
    observer.observe(stage, {childList: true, subtree: true, attributes: true, attributeFilter: ["data-year"]});
    observer.observe(track, {childList: true, subtree: true});
    window.addEventListener("peso-theme-changed", async event => {
        if (!chart) return;
        const plotly = await chart.plotReady;
        if (!plotly || lifetime.signal.aborted) return;
        const dark = event.detail === "dark";
        plotly.relayout(chart, {
            "font.color": dark ? "#f8fafc" : "#0f172a",
            "hoverlabel.font.color": dark ? "#f8fafc" : "#0f172a",
        });
    }, listener);
    motion.addEventListener("change", () => {
        if (!motion.matches) return;
        cancelAnimations();
        const panel = eventPanel();
        if (!panel || !display) return;
        if (display.year === panel.dataset.year) {
            display.metrics.forEach(metric => { metric.number.textContent = metric.exact; metric.current = metric.target; });
        }
    }, listener);
    window.pesoTimeline = {
        stage, track, chart, refresh: schedule,
        dispose() {
            lifetime.abort();
            observer.disconnect();
            resize.disconnect();
            cancelAnimations();
            cancelAnimationFrame(refreshFrame);
            clearTimeout(timeout);
        },
    };
    schedule();
})();
