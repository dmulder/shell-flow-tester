"""Read visible text, controls, and focused-field feedback from WebKit."""

PAGE_TEXT = r"""
(() => {
  if (!document.body) return "[]";
  const items = [];
  const clean = text => (text || "").replace(/\s+/g, " ").trim();
  const add = (role, text, focused = false, value = "", target = null, placement = null) => {
    text = clean(text).slice(0, 400);
    if (text && !items.some(item => item[0] === role && item[1] === text && role !== "field") && items.length < 240)
      items.push([role, text, focused, value, target, placement]);
  };
  const control = 'input:not([type=hidden]), button, a[href], select, textarea, [role=button], [role=link]';
  const inputButton = 'input:is([type=submit], [type=button], [type=reset])';
  const onScreen = rect => rect.width > 0 && rect.height > 0 && rect.right > 0 &&
    rect.bottom > 0 && rect.left < innerWidth && rect.top < innerHeight;
  const rendered = element => {
    const style = getComputedStyle(element);
    let rect = element.getBoundingClientRect();
    if (style.display === 'contents') {
      const range = document.createRange();
      range.selectNodeContents(element);
      rect = range.getBoundingClientRect();
    }
    return rect.width > 0 && rect.height > 0 && style.visibility === "visible" && style.opacity !== "0";
  };
  const name = element => {
    const labelled = (element.getAttribute("aria-labelledby") || "").split(/\s+/)
      .map(id => document.getElementById(id)?.textContent || "").join(" ");
    const label = [...(element.labels || [])].map(item => item.textContent).join(" ");
    const content = element.matches(inputButton) ? element.value :
      element.matches("button, a, [role=button], [role=link]") ? element.innerText : "";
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
    const purpose = element.autocomplete?.toLowerCase().split(/\s+/) || [];
    const fieldName = element.name?.toLowerCase();
    const cssMask = getComputedStyle(element).webkitTextSecurity;
    if (element.type === "password" || (cssMask && cssMask !== "none")) return "password";
    if (purpose.includes("one-time-code") || ["otp", "otc"].includes(fieldName)) return "code";
    return "field";
  };
  const active = document.activeElement;
  if (location.protocol === "https:") add("site", location.host);
  add("focus", active?.matches(control) ? describe(active) : "press Tab");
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
    if (element.matches("input, textarea") && !element.matches(inputButton)) {
      const role = fieldRole(element);
      const editable = !element.readOnly && !element.disabled &&
        (element.localName === "textarea" || ["text", "search", "email", "url", "tel", "number", "password"].includes(element.type));
      let value = "";
      if (focused && editable) {
        value = role === "field" ? element.value.slice(0, 180) : "*".repeat(Math.min(element.value.length, 24));
      }
      add(role, name(element) || "Input", focused, value, clickTarget(element), placement(element.getBoundingClientRect()));
    } else {
      const role = element.matches('a[href], [role=link]') ? "link" : "button";
      add(role, name(element) || describe(element), focused, "", clickTarget(element), placement(element.getBoundingClientRect()));
    }
  };
  if (active?.matches(control) && rendered(active)) addControl(active);

  for (const element of document.querySelectorAll('[role=alert], [role=status], output, h1, h2, [role=heading]')) {
    if (rendered(element)) {
      const role = element.matches('h1, h2, [role=heading]') ? "heading" : "status";
      add(role, element.innerText, false, "", null, placement(element.getBoundingClientRect()));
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
  const range = document.createRange();
  for (let i = 0, node; items.length < 240 && i < 1800 && (node = walker.nextNode()); i++) {
    const element = node.parentElement;
    if (!clean(node.data) || element.closest('script, style, noscript, template, input, textarea, select, [contenteditable]') ||
        !rendered(element)) continue;
    range.selectNodeContents(node);
    const rect = range.getBoundingClientRect();
    const text = clean(node.data);
    if (rect.width > 0 && rect.height > 0 && !items.some(item => item[1] === text)) {
      for (let start = 0; start < text.length && items.length < 240; start += 400)
        add("text", text.slice(start, start + 400), false, "", null, placement(rect));
    }
  }
  return JSON.stringify(items);
})()
"""
