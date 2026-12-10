"""Read visible text and control labels in WebKit's isolated script world."""

PAGE_TEXT = r"""
(() => {
  if (!document.body) return "[]";
  const items = [];
  const clean = text => (text || "").replace(/\s+/g, " ").trim().slice(0, 180);
  const add = (role, text, focused = false) => {
    text = clean(text);
    if (text && !items.some(item => item[0] === role && item[1] === text) && items.length < 26)
      items.push([role, text, focused]);
  };
  const control = 'input:not([type=hidden]), button, a[href], select, textarea, [role=button], [role=link]';
  const onScreen = rect => rect.width > 0 && rect.height > 0 && rect.right > 0 &&
    rect.bottom > 0 && rect.left < innerWidth && rect.top < innerHeight;
  const visible = element => {
    if (element.closest('[hidden], [inert], [aria-hidden=true]')) return false;
    const style = getComputedStyle(element);
    let rect = element.getBoundingClientRect();
    if (style.display === 'contents') {
      const range = document.createRange();
      range.selectNodeContents(element);
      rect = range.getBoundingClientRect();
    }
    return onScreen(rect) && style.visibility === "visible" && style.opacity !== "0";
  };
  const name = element => {
    const labelled = (element.getAttribute("aria-labelledby") || "").split(/\s+/)
      .map(id => document.getElementById(id)?.textContent || "").join(" ");
    const label = [...(element.labels || [])].map(item => item.textContent).join(" ");
    const content = element.matches("button, a, [role=button], [role=link]") ? element.innerText : "";
    return [element.getAttribute("aria-label"), labelled, label, content,
            element.getAttribute("placeholder"), element.getAttribute("title")]
      .map(clean).find(Boolean) || "";
  };
  const describe = element => {
    const kind = element.matches("input, textarea") ?
      (element.type === "password" ? "password field" : "input field") :
      element.matches("a[href], [role=link]") ? "link" :
      element.matches("select") ? "select" : "button";
    const label = name(element);
    return label ? label + " (" + kind + ")" : kind;
  };
  const active = document.activeElement;
  add("focus", active?.matches(control) ? describe(active) : "press Tab");

  for (const element of document.querySelectorAll('[role=alert], [role=status], output, h1, h2, [role=heading]')) {
    if (visible(element)) {
      const role = element.matches('h1, h2, [role=heading]') ? "heading" : "status";
      add(role, element.innerText);
    }
    if (items.length === 7) break;
  }
  let controls = 0;
  for (const element of document.querySelectorAll(control)) {
    if (!visible(element)) continue;
    if (element.matches("input:not([type=submit], [type=button]), textarea")) {
      const role = element.type === "password" ? "password" : "field";
      add(role, name(element) || "Input", element === active);
    } else {
      const role = element.matches('a[href], [role=link]') ? "link" : "button";
      add(role, name(element) || describe(element), element === active);
    }
    if (++controls === 5) break;
  }

  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const range = document.createRange();
  for (let i = 0, node; items.length < 26 && i < 1800 && (node = walker.nextNode()); i++) {
    const element = node.parentElement;
    if (!clean(node.data) || element.closest('script, style, noscript, template, input, textarea, select, [contenteditable]') ||
        !visible(element)) continue;
    range.selectNodeContents(node);
    if (onScreen(range.getBoundingClientRect()) && !items.some(item => item[1] === clean(node.data)))
      add("text", node.data);
  }
  return JSON.stringify(items);
})()
"""
