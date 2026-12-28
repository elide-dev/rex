// One viewport for reports and traces. All guest content arrives as escaped markup.
async () => {
  const scheme = matchMedia("(prefers-color-scheme: dark)");
  const theme = () =>
    (document.documentElement.dataset.theme = scheme.matches
      ? "dark"
      : "light");
  theme();
  scheme.addEventListener("change", theme);
  await Promise.all(Array.from(document.fonts, (font) => font.load()));

  const find = (selector) => document.querySelector(selector);
  const all = (selector) => Array.from(document.querySelectorAll(selector));
  const nearest = { block: "nearest", container: "nearest" };
  const page = () =>
    all("[data-page]")
      .map((el) => el.dataset.page)
      .join("\n");
  const regions = () => all("main, .scroll");
  const selected = () => all("[data-reveal]").map((el) => el.dataset.reveal);
  const center = () => find("[data-center]");

  function mount(html, focus) {
    const previous = page();
    const selection = selected();
    const marker = center()?.textContent;
    const scroll = regions().map((el) => ({
      source: el.dataset.source,
      top: el.scrollTop,
    }));
    document.body.innerHTML = html;
    for (const el of all("[data-fraction]")) {
      const mark = coverageMark(Number(el.dataset.fraction), {
        low: 0.5,
        high: 0.8,
      });
      for (const [key, value] of Object.entries(mark))
        el.style.setProperty(key, value);
    }
    const same = previous === page();
    if (same)
      regions().forEach((el, i) => {
        if (scroll[i]?.source === el.dataset.source)
          el.scrollTop = scroll[i]?.top || 0;
      });
    let changed = !same;
    all("[data-reveal]").forEach((el, i) => {
      if (!same || selection[i] !== el.dataset.reveal) {
        changed = true;
        el.scrollIntoView(nearest);
      }
    });
    const mark = center();
    if (focus === null && mark && (changed || marker !== mark.textContent))
      mark.scrollIntoView({ block: "center", container: "nearest" });
  }

  // Return CSS-pixel ranges. null means the layout itself may have changed.
  function damage(el) {
    return Array.from(el?.getClientRects() || [], (r) => [
      r.top - 1,
      r.bottom + 1,
    ]);
  }
  function hover([x, y]) {
    const prev = find("[data-hover]");
    const next =
      document.elementFromPoint(x, y)?.closest("[data-id],.line") || null;
    if (prev === next) return [];
    prev?.removeAttribute("data-hover");
    next?.setAttribute("data-hover", "");
    const dirty = [...damage(prev), ...damage(next)];
    const caption = find("[data-caption]");
    if (caption) {
      const label = next?.dataset.summary || caption.dataset.caption;
      if (label !== caption.textContent) {
        const height = caption.offsetHeight;
        dirty.push(...damage(caption));
        caption.textContent = label;
        if (height !== caption.offsetHeight) return null;
        dirty.push(...damage(caption));
      }
    }
    return dirty;
  }
  function update([html, focus, delta, pointer, commands]) {
    const dirty = [];
    if (html !== null) mount(html, focus);
    const prev = find("[data-focus]");
    const next = focus === null ? null : find('[data-id="' + focus + '"]');
    if (prev !== next) {
      prev?.removeAttribute("data-focus");
      next?.setAttribute("data-focus", "");
      dirty.push(...damage(prev), ...damage(next));
      if (next) {
        const parents = regions().map((el) => [
          el,
          el.scrollTop,
          el.scrollLeft,
        ]);
        next.scrollIntoView({ block: "nearest", inline: "nearest" });
        for (const [el, top, left] of parents)
          if (top !== el.scrollTop || left !== el.scrollLeft)
            dirty.push(...damage(el));
      }
    }
    function scroll(el, amount) {
      if (!el) return false;
      const top = el.scrollTop;
      el.scrollTop += amount;
      if (top === el.scrollTop) return false;
      dirty.push(...damage(el));
      return true;
    }
    const doc = find("[data-document]");
    if (doc)
      for (const cmd of commands) {
        const amount = {
          start: -doc.scrollHeight,
          end: doc.scrollHeight,
          "page-down": doc.clientHeight * 0.9,
          "page-up": -doc.clientHeight * 0.9,
          "line-up": -30,
          "line-down": 30,
        };
        scroll(doc, amount[cmd] || 0);
      }
    if (delta) {
      const region = pointer
        ? document.elementFromPoint(...pointer)?.closest(".scroll")
        : doc;
      if (!scroll(region, delta)) scroll(find("main"), delta);
    }
    return html === null ? dirty : null;
  }
  globalThis.viewport = { update, hover };
};
