const ROW = 43;
const EMPTY_HEIGHT = 62;
const ease = progress => progress < .5 ? 4 * progress ** 3 : 1 - (-2 * progress + 2) ** 3 / 2;
const interpolate = (from, to, time, duration) =>
    from + (to - from) * ease(Math.min(1, time / duration));

function createRanking(root) {
    const body = root.querySelector(".correlation-ranking-body");
    const list = root.querySelector(".correlation-rows");
    const empty = root.querySelector(".correlation-empty");
    const tooltip = root.querySelector(".correlation-tooltip");
    const motion = matchMedia("(prefers-reduced-motion: reduce)");
    const rendered = new Map();
    let height = 0;
    let frame = 0;
    let previous;
    let hovered;
    let focused;
    let select;
    let finish;

    function syncTooltip() {
        const id = hovered || focused;
        const row = rendered.get(id);
        tooltip.hidden = !row || !row.included;
        if (tooltip.hidden) return;
        const {name, formatted, frequency, matched, coverage} = row.data;
        tooltip.replaceChildren();
        const title = document.createElement("strong");
        title.textContent = name;
        tooltip.append(title, `Correlation ${formatted} · ${frequency}`, document.createElement("br"),
            `${matched} matched periods · ${coverage}`);
        positionTooltip(row);
    }

    function positionTooltip(row = rendered.get(hovered || focused)) {
        if (tooltip.hidden || !row) return;
        const bottom = row.y + ROW + tooltip.offsetHeight <= body.clientHeight;
        tooltip.style.top = `${bottom ? row.y + ROW - 3 : Math.max(0, row.y - tooltip.offsetHeight + 3)}px`;
    }

    function rowElement(data) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "correlation-row";
        button.innerHTML = '<span class="correlation-name"></span><span class="correlation-row-plot correlation-plot-area"><span class="correlation-bar"></span><span class="correlation-value"></span></span>';
        button.addEventListener("pointerenter", () => { hovered = data.id; syncTooltip(); });
        button.addEventListener("pointerleave", () => { hovered = undefined; syncTooltip(); });
        button.addEventListener("focus", () => { focused = data.id; syncTooltip(); });
        button.addEventListener("blur", () => { focused = undefined; syncTooltip(); });
        button.addEventListener("click", () => { if (rendered.get(data.id)?.included) select(data.id); });
        list.append(button);
        return button;
    }

    function setData(row, data) {
        row.data = data;
        row.element.querySelector(".correlation-name").textContent = data.name;
        row.element.querySelector(".correlation-value").textContent = data.formatted;
        row.element.setAttribute("aria-label",
            `${data.name}, correlation ${data.formatted}, ${data.frequency}, ${data.matched} matched periods, ${data.coverage}`);
    }

    function paint(row) {
        const element = row.element;
        const endpoint = 50 + row.value * 50;
        element.dataset.sign = row.value < 0 ? "negative" : row.value > 0 ? "positive" : "zero";
        element.style.transform = `translateY(${row.y}px)`;
        element.style.setProperty("--bar-start", `${Math.min(50, endpoint)}%`);
        element.style.setProperty("--bar-width", `${Math.abs(endpoint - 50)}%`);
        element.style.setProperty("--value-position", `${endpoint}%`);
        element.style.setProperty("--row-prominence", row.opacity);
    }

    function update(rows, onSelect) {
        select = onSelect;
        const signature = JSON.stringify(rows);
        if (signature === previous) return;
        const first = previous === undefined;
        previous = signature;
        cancelAnimationFrame(frame);
        const targetHeight = rows.length ? rows.length * ROW : EMPTY_HEIGHT;
        const fromHeight = height;
        const targets = new Map(rows.map((data, index) => [data.id, index * ROW]));
        rows.forEach(data => {
            if (!rendered.has(data.id)) {
                rendered.set(data.id, {
                    element: rowElement(data), y: targets.get(data.id), value: 0, opacity: 0,
                });
            }
            setData(rendered.get(data.id), data);
        });
        const plans = [...rendered].map(([id, row]) => {
            const included = targets.has(id);
            row.included = included;
            row.element.tabIndex = included ? 0 : -1;
            row.element.disabled = !included;
            row.element.dataset.exiting = String(!included);
            const y = included ? targets.get(id) : row.y;
            return {id, row, included, y, value: included ? row.data.value : 0, opacity: included ? 1 : 0,
                fromY: row.y, fromValue: row.value, fromOpacity: row.opacity,
                movement: Math.min(1100, 450 + Math.abs(y - row.y) / ROW * 65),
                expansion: included ? 600 : 450};
        });
        empty.hidden = true;
        if (!targets.has(hovered)) hovered = undefined;
        if (!targets.has(focused)) focused = undefined;
        syncTooltip();
        const heightDelay = targetHeight < fromHeight ? 180 : 0;
        const heightDuration = 600;
        const duration = Math.max(heightDelay + heightDuration, ...plans.map(plan => plan.movement));
        const start = performance.now();

        function draw(time) {
            height = interpolate(fromHeight, targetHeight, Math.max(0, time - heightDelay), heightDuration);
            body.style.height = `${height}px`;
            for (const plan of plans) {
                if (!rendered.has(plan.id)) continue;
                plan.row.y = interpolate(plan.fromY, plan.y, time, plan.movement);
                plan.row.value = interpolate(plan.fromValue, plan.value, time, plan.expansion);
                plan.row.opacity = interpolate(plan.fromOpacity, plan.opacity, time, plan.expansion);
                paint(plan.row);
                if (!plan.included && time >= plan.expansion) {
                    plan.row.element.remove();
                    rendered.delete(plan.id);
                }
            }
            positionTooltip();
        }

        finish = () => {
            cancelAnimationFrame(frame);
            draw(duration);
            const active = document.activeElement;
            rows.forEach(data => list.append(rendered.get(data.id).element));
            if (active?.classList.contains("correlation-row") && list.contains(active)) {
                active.focus({preventScroll: true});
            }
            empty.hidden = rows.length !== 0;
        };

        if (motion.matches || first) {
            finish();
        } else {
            function tick(now) {
                if (!root.isConnected) return;
                const time = now - start;
                if (time >= duration) finish();
                else {
                    draw(time);
                    frame = requestAnimationFrame(tick);
                }
            }
            draw(0);
            frame = requestAnimationFrame(tick);
        }
    }

    const instant = event => { if (event.matches) finish?.(); };
    motion.addEventListener("change", instant);
    return {update, dispose() { cancelAnimationFrame(frame); motion.removeEventListener("change", instant); }};
}

export default function({parentElement, data, setTriggerValue}) {
    const root = parentElement.querySelector(".correlation-ranking");
    if (!root) return;
    root.correlationRanking ||= createRanking(root);
    root.correlationRanking.update(data.rows, id => setTriggerValue("selected", id));
    return () => requestAnimationFrame(() => {
        if (!root.isConnected) root.correlationRanking.dispose();
    });
}
