import { call, clearSession, savedSession, showLogin, state, storeSession } from "./api.js";
import { renderNamed, renderTerms } from "./catalog.js";
import { renderCourses } from "./courses.js";
import { el, panel, say } from "./dom.js";
import { renderLessons } from "./lessons.js";
import { renderUsers } from "./users.js";

const tabs = [
  ["users", "Аккаунты"],
  ["groups", "Группы"],
  ["subjects", "Дисциплины"],
  ["terms", "Семестры"],
  ["courses", "Назначения"],
  ["lessons", "Занятия"],
];

async function openApp() {
  await call("/admin/users", { query: { role: "admin" } });
  document.querySelector("#login-view").hidden = true;
  document.querySelector("#app-view").hidden = false;
  document.querySelector("#logout").hidden = false;
  renderTabs();
  await renderPanel();
}

function renderTabs() {
  const nav = document.querySelector("#tabs");
  nav.replaceChildren();
  tabs.forEach(([id, label]) => {
    nav.append(el("button", {
      type: "button",
      text: label,
      "aria-current": state.current === id ? "true" : "false",
      onclick: async () => { state.current = id; renderTabs(); await renderPanel(); },
    }));
  });
}

async function renderPanel() {
  say("");
  panel().replaceChildren(el("p", { text: "Загрузка…", class: "muted" }));
  try {
    const view = {
      users: renderUsers,
      groups: () => renderNamed("/admin/groups", "Группа", "Новая группа"),
      subjects: () => renderNamed("/admin/subjects", "Дисциплина", "Новая дисциплина"),
      terms: renderTerms,
      courses: renderCourses,
      lessons: renderLessons,
    }[state.current];
    panel().replaceChildren(await view());
  } catch (error) {
    panel().replaceChildren();
    say(error.message, true);
  }
}

document.querySelector("#login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const data = new FormData(event.currentTarget);
  try {
    storeSession(await call("/auth/login", {
      method: "POST",
      body: { identifier: data.get("identifier").trim(), password: data.get("password") },
    }));
    await openApp();
    say("Панель открыта. Черновик расписания не виден в приложении, пока занятие не опубликовано.");
  } catch (error) {
    clearSession();
    say(error.status === 403 ? "Эта панель доступна только администратору." : error.message, true);
  }
});

document.querySelector("#logout").addEventListener("click", async () => {
  try {
    if (state.session) await call("/auth/logout", { method: "POST", body: { refreshToken: state.session.refreshToken } });
  } catch (error) { /* вход всё равно закрываем локально */ }
  showLogin();
  say("Сессия закрыта.");
});

const saved = savedSession();
if (saved) {
  state.session = JSON.parse(saved);
  openApp().catch(() => showLogin());
} else {
  showLogin();
}
