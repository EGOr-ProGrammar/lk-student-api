import { call } from "./api.js";
import { el, field, panel, say, table, textInput } from "./dom.js";

export async function renderNamed(path, title, buttonText) {
  const items = await call(path);
  const form = el("form", {}, [
    field("Название", textInput("name")),
    el("input", { name: "id", type: "hidden" }),
    el("button", { type: "submit", text: buttonText }),
    el("button", {
      type: "button", class: "secondary", text: "Новая запись",
      onclick: () => { form.reset(); form.elements.id.value = ""; },
    }),
  ]);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const data = new FormData(form);
    const id = data.get("id");
    try {
      await call(id ? path + "/" + id : path, { method: id ? "PUT" : "POST", body: { name: data.get("name").trim() } });
      say(title + " сохранена.");
      panel().replaceChildren(await renderNamed(path, title, buttonText));
    } catch (error) { say(error.message, true); }
  });
  const rows = items.map((item) => el("tr", {}, [
    el("td", { text: item.name }),
    el("td", {}, [el("button", {
      type: "button", class: "secondary", text: "Переименовать",
      onclick: () => { form.elements.id.value = item.id; form.elements.name.value = item.name; },
    })]),
  ]));
  return el("div", { class: "split" }, [
    el("div", { class: "card" }, [el("h2", { text: title }), form]),
    el("div", { class: "card" }, [table(["Название", ""], rows)]),
  ]);
}

export async function renderTerms() {
  const terms = await call("/terms");
  const form = el("form", {}, [
    field("Название", textInput("name")),
    field("Начало", textInput("start", "", "date")),
    field("Окончание", textInput("end", "", "date")),
    el("button", { type: "submit", text: "Добавить семестр" }),
  ]);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const data = new FormData(form);
    try {
      await call("/admin/terms", {
        method: "POST",
        body: { name: data.get("name").trim(), start: data.get("start"), end: data.get("end") },
      });
      say("Семестр добавлен. Список для всех ролей — GET /terms.");
      panel().replaceChildren(await renderTerms());
    } catch (error) { say(error.message, true); }
  });
  const rows = terms.map((term) => el("tr", {}, [
    el("td", { text: term.name }),
    el("td", { text: term.start }),
    el("td", { text: term.end }),
  ]));
  return el("div", { class: "split" }, [
    el("div", { class: "card" }, [el("h2", { text: "Новый семестр" }), form]),
    el("div", { class: "card" }, [table(["Название", "Начало", "Окончание"], rows)]),
  ]);
}
