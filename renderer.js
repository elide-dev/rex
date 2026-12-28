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

  // Reconcile stable trees in place. Structural changes take the mount path.
  // Read layout before and after the writes, never between sibling mutations.
  function reconcile(tree) {
    const edits = [];
    const touched = new Set();
    function visit(a, b) {
      if (a.isEqualNode(b)) return true;
      if (
        a.nodeName !== b.nodeName ||
        a.childNodes.length !== b.childNodes.length
      )
        return false;
      if (a.nodeType === Node.TEXT_NODE) {
        touched.add(a.parentElement);
        edits.push(() => (a.data = b.data));
        return true;
      }
      for (const name of new Set([
        ...a.getAttributeNames(),
        ...b.getAttributeNames(),
      ])) {
        if (
          name === "data-hover" ||
          name === "data-focus" ||
          a.getAttribute(name) === b.getAttribute(name)
        )
          continue;
        touched.add(a);
        edits.push(() =>
          b.hasAttribute(name)
            ? a.setAttribute(name, b.getAttribute(name))
            : a.removeAttribute(name),
        );
      }
      return Array.from(a.childNodes).every((child, i) =>
        visit(child, b.childNodes[i]),
      );
    }
    if (
      tree.childNodes.length !== document.body.childNodes.length ||
      !Array.from(tree.childNodes).every((child, i) =>
        visit(document.body.childNodes[i], child),
      )
    )
      return null;
    const boxes = Array.from(touched, (el) => [el, el.getBoundingClientRect()]);
    for (const apply of edits) apply();
    return boxes;
  }

  function mount(html, focus, reset) {
    const previous = page();
    const selection = selected();
    const marker = center()?.textContent;
    const scroll = regions().map((el) => ({
      source: el.dataset.source,
      top: el.scrollTop,
    }));
    const template = document.createElement("template");
    template.innerHTML = html;
    const tree = template.content;
    for (const el of tree.querySelectorAll("[data-fraction]")) {
      const mark = coverageMark(Number(el.dataset.fraction), {
        low: 0.5,
        high: 0.8,
      });
      for (const [key, value] of Object.entries(mark))
        el.style.setProperty(key, value);
    }
    const boxes = reset ? null : reconcile(tree);
    if (!boxes) document.body.replaceChildren(tree);
    const same = previous === page();
    regions().forEach((el, i) => {
      el.scrollTop =
        same && scroll[i]?.source === el.dataset.source
          ? scroll[i]?.top || 0
          : 0;
    });
    const summary = find("[data-hover]")?.dataset.summary;
    const caption = find("[data-caption]");
    if (caption && summary) caption.textContent = summary;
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
    if (!boxes || !same) return null;
    const dirty = [];
    for (const [el, before] of boxes) {
      const after = el.getBoundingClientRect();
      // A line wrap or a vertical shift can move unrelated siblings.
      if (after.top !== before.top || after.height !== before.height)
        return null;
      dirty.push(...damage(el));
      if (before.width !== after.width || before.left !== after.left)
        dirty.push(...damage(el.parentElement));
    }
    regions().forEach((el, i) => {
      if (el.scrollTop !== scroll[i]?.top) dirty.push(...damage(el));
    });
    return dirty;
  }

  // Return CSS-pixel ranges. null means the layout itself may have changed.
  function damage(el) {
    return Array.from(el?.getClientRects() || [], (r) => [
      r.left - 1,
      r.top - 1,
      r.right + 1,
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
  function update([html, focus, delta, pointer, commands, reset]) {
    const changes = html === null ? [] : mount(html, focus, reset);
    const dirty = changes || [];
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
    // The viewport owns scroll geometry. No report-specific placement rules.
    const region =
      changes === null
        ? all(".scroll")
            .filter(
              (el) =>
                el.scrollHeight > el.clientHeight &&
                el.clientHeight >= innerHeight / 3,
            )
            .sort(
              (a, b) =>
                b.clientWidth * b.clientHeight - a.clientWidth * a.clientHeight,
            )[0]
        : null;
    return [changes, damage(region)[0] || null];
  }
  globalThis.viewport = { update, hover };
};
