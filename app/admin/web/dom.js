export function el(tag, attrs, children) {
  const node = document.createElement(tag);
  Object.entries(attrs || {}).forEach(([key, value]) => {
    if (key === "text") node.textContent = value;
    else if (key.startsWith("on") && typeof value === "function") node.addEventListener(key.slice(2), value);
    else if (value !== null && value !== undefined) node.setAttribute(key, value);
  });
  (children || []).forEach((child) => node.append(child));
  return node;
}

export function say(text, failed) {
  const notice = document.querySelector("#notice");
  notice.textContent = text || "";
  notice.classList.toggle("error", Boolean(failed));
}

export function field(title, control) {
  return el("label", { text: title }, [control]);
}

export function textInput(name, value, type) {
  return el("input", { name, value: value || "", type: type || "text", required: "required" });
}

export function selectInput(name, options, selected) {
  const node = el("select", { name, required: "required" });
  options.forEach((option) => node.append(el("option", {
    value: option.id,
    text: option.name,
    selected: option.id === selected ? "selected" : null,
  })));
  if (!options.length) node.append(el("option", { value: "", text: "Нет данных" }));
  return node;
}

export function table(headers, rows) {
  const head = el("tr", {}, headers.map((header) => el("th", { text: header })));
  return el("table", {}, [el("thead", {}, [head]), el("tbody", {}, rows)]);
}

export function panel() {
  return document.querySelector("#panel");
}
