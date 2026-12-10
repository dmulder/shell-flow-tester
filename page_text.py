"""Read visible text, controls, and focused-field feedback from WebKit."""

PAGE_TEXT = r"""
(() => {
  if (!document.body) return "[]";
  const items = [];
  const clean = text => (text || "").replace(/\s+/g, " ").trim();
  const add = (role, text, focused = false, value = "", target = null, placement = null, appearance = [0, 0, ""]) => {
    text = clean(text).slice(0, 400);
    if (text && !items.some(item => item[0] === role && item[1] === text && role !== "field") && items.length < 240)
      items.push([role, text, focused, value, target, placement, ...appearance]);
  };
  const control = 'input:not([type=hidden]), button, a[href], select, textarea, [role=button], [role=link]';
  const inputButton = 'input:is([type=submit], [type=button], [type=reset])';
  const onScreen = rect => rect.width > 0 && rect.height > 0 && rect.right > 0 &&
    rect.bottom > 0 && rect.left < innerWidth && rect.top < innerHeight;
  const range = document.createRange();
  const hasSize = rect => rect.width > 1 && rect.height > 1;
  const rendered = element => {
    if (element.closest("[hidden]") || element.type === "hidden") return false;
    const style = getComputedStyle(element);
    if (style.visibility !== "visible") return false;
    for (let parent = element; parent; parent = parent.parentElement) {
      const css = getComputedStyle(parent);
      if (css.display === "none" || css.opacity === "0" || css.contentVisibility === "hidden" ||
          css.clip === "rect(0px, 0px, 0px, 0px)" || css.clipPath === "inset(50%)") return false;
      if (parent !== element && parent.matches("details:not([open])") &&
          !parent.querySelector(":scope > summary")?.contains(element)) return false;
    }
    let rect = element.getBoundingClientRect();
    if (style.display === 'contents') {
      range.selectNodeContents(element);
      rect = range.getBoundingClientRect();
    }
    const root = document.documentElement;
    return hasSize(rect) && rect.right + scrollX > 0 && rect.bottom + scrollY > 0 &&
      rect.left + scrollX < root.scrollWidth && rect.top + scrollY < root.scrollHeight;
  };
  const renderedText = element => {
    if (!element || !rendered(element)) return "";
    const words = [];
    const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
    for (let i = 0, node; i < 120 && (node = walker.nextNode()); i++) {
      if (!clean(node.data) || !rendered(node.parentElement) ||
          node.parentElement.closest('script, style, noscript, template, input, textarea, select')) continue;
      range.selectNodeContents(node);
      if (hasSize(range.getBoundingClientRect())) words.push(node.data);
    }
    return words.join(" ");
  };
  const name = element => {
    const labelled = (element.getAttribute("aria-labelledby") || "").split(/\s+/)
      .map(id => renderedText(document.getElementById(id))).join(" ");
    const label = [...(element.labels || [])].map(renderedText).join(" ");
    const content = element.matches(inputButton) ? element.value :
      element.matches("button, a, [role=button], [role=link]") ? renderedText(element) : "";
    return [element.getAttribute("aria-label"), labelled, label, content,
            element.getAttribute("placeholder"), element.getAttribute("title")]
      .map(clean).find(Boolean) || "";
  };
  const describe = element => {
    const kind = element.matches("input, textarea") && !element.matches(inputButton) ?
      (element.type === "password" ? "password field" : "input field") :
      element.matches("a[href], [role=link]") ? "link" :
      element.matches("select") ? "select" : "button";
    const label = name(element);
    return label ? label + " (" + kind + ")" : kind;
  };
  const fieldRole = element => {
    const cssMask = getComputedStyle(element).webkitTextSecurity;
    if (element.type === "password" || (cssMask && cssMask !== "none")) return "password";
    return "field";
  };
  const active = document.activeElement;
  const focused = active?.matches(control) && rendered(active);
  if (location.protocol === "https:") add("site", location.host);
  add("focus", focused ? describe(active) : "press Tab");
  const bodyStyle = getComputedStyle(document.body);
  const rootStyle = getComputedStyle(document.documentElement);
  const accent = Array.from(document.querySelectorAll('button, input[type=submit], [role=button]'))
    .filter(rendered).map(element => getComputedStyle(element).backgroundColor)
    .find(color => color.startsWith('rgb('));
  const background = bodyStyle.backgroundColor.startsWith('rgb(') ? bodyStyle.backgroundColor : rootStyle.backgroundColor;
  add("theme", JSON.stringify([bodyStyle.color, background, accent || bodyStyle.color]));

  const placement = rect => onScreen(rect) ? [
    Math.floor(Math.max(0, rect.left) * 1000 / innerWidth),
    Math.floor(Math.max(0, rect.top) * 1000 / innerHeight)
  ] : null;
  const appearance = (element, rect) => {
    const style = getComputedStyle(element);
    return [Math.min(1000, Math.round((parseFloat(style.fontSize) || 0) * 1000 / innerHeight)),
            Math.min(1000, Math.round(rect.width * 1000 / innerWidth)), style.color];
  };

  const clickTarget = element => {
    const rect = element.getBoundingClientRect();
    const x = (Math.max(0, rect.left) + Math.min(innerWidth, rect.right)) / 2;
    const y = (Math.max(0, rect.top) + Math.min(innerHeight, rect.bottom)) / 2;
    if (!element.contains(document.elementFromPoint(x, y))) return null;
    // Send viewport-relative coordinates so page zoom does not affect terminal hit-testing.
    return [Math.floor(x * 1000 / innerWidth), Math.floor(y * 1000 / innerHeight)];
  };
  const addControl = element => {
    const focused = element === active;
    const rect = element.getBoundingClientRect();
    const geometry = [clickTarget(element), placement(rect), appearance(element, rect)];
    if (element.matches("input, textarea") && !element.matches(inputButton)) {
      const role = fieldRole(element);
      const showsText = element.localName === "textarea" ||
        ["text", "search", "email", "url", "tel", "number", "password"].includes(element.type);
      let value = "";
      if (showsText) {
        value = role === "field" ? element.value.slice(0, 180) : "*".repeat(Math.min(element.value.length, 24));
      }
      add(role, name(element) || "Input", focused, value, ...geometry);
    } else {
      const role = element.matches('a[href], [role=link]') ? "link" : "button";
      add(role, name(element) || describe(element), focused, "", ...geometry);
    }
  };
  if (focused) addControl(active);

  for (const element of document.querySelectorAll('[role=alert], [role=status], output, h1, h2, [role=heading]')) {
    if (rendered(element)) {
      const role = element.matches('h1, h2, [role=heading]') ? "heading" : "status";
      const text = renderedText(element);
      range.selectNodeContents(element);
      const rect = range.getBoundingClientRect();
      add(role, text, false, "", null, placement(rect), appearance(element, rect));
    }
    if (items.length >= 7) break;
  }
  let controls = 0;
  for (const element of document.querySelectorAll(control)) {
    if (element === active || !rendered(element) || element.closest('[inert]')) continue;
    addControl(element);
    if (++controls === 32) break;
  }

  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let i = 0, node; items.length < 240 && i < 1800 && (node = walker.nextNode()); i++) {
    const element = node.parentElement;
    if (!clean(node.data) || element.closest('script, style, noscript, template, input, textarea, select, [contenteditable]') ||
        !rendered(element)) continue;
    range.selectNodeContents(node);
    const rect = range.getBoundingClientRect();
    const text = clean(node.data);
    if (hasSize(rect) && !items.some(item => item[1] === text)) {
      for (let start = 0; start < text.length && items.length < 240; start += 400)
        add("text", text.slice(start, start + 400), false, "", null, placement(rect), appearance(element, rect));
    }
  }
  return JSON.stringify(items);
})()
"""
