import { call } from "./api.js";
import { el, field, panel, say, selectInput, table, textInput } from "./dom.js";

const roleLabel = { student: "Студент", staff: "Преподаватель", admin: "Администратор" };

export async function renderUsers() {
  const [users, groups] = await Promise.all([call("/admin/users"), call("/admin/groups")]);
  const groupName = Object.fromEntries(groups.map((group) => [group.id, group.name]));
  const form = el("form", { id: "user-form" });
  form.append(
    field("Логин", textInput("login")),
    field("ФИО", textInput("fullName")),
    field("Роль", selectInput("role", [
      { id: "student", name: "Студент" },
      { id: "staff", name: "Преподаватель" },
      { id: "admin", name: "Администратор" },
    ], "student")),
    field("Группа", selectInput("groupId", groups, groups[0] && groups[0].id)),
    field("Курс", textInput("year", "1", "number")),
    el("label", { class: "check" }, [el("input", { name: "blocked", type: "checkbox" }), "Заблокирован"]),
    field("Пароль для нового аккаунта", el("input", { name: "initialPassword", type: "password", autocomplete: "new-password" })),
    el("input", { name: "id", type: "hidden" }),
    el("button", { type: "submit", text: "Сохранить аккаунт" }),
    el("button", {
      type: "button", class: "secondary", text: "Новый аккаунт",
      onclick: () => {
        form.reset();
        form.elements.id.value = "";
        form.elements.year.value = "1";
        say("Форма очищена. Для нового аккаунта укажите пароль.");
      },
    }),
  );
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const data = new FormData(form);
    const role = data.get("role");
    const body = {
      login: data.get("login").trim(),
      fullName: data.get("fullName").trim(),
      role,
      blocked: data.get("blocked") === "on",
      groupId: role === "student" ? data.get("groupId") : null,
      year: role === "student" ? Number(data.get("year")) : null,
    };
    try {
      const id = data.get("id");
      if (id) {
        await call("/admin/users/" + id, { method: "PUT", body });
        say("Аккаунт обновлён. Пароль при правке не меняется.");
      } else {
        body.initialPassword = data.get("initialPassword");
        await call("/admin/users", { method: "POST", body });
        say("Аккаунт создан. Передайте пользователю логин " + body.login + " и введённый пароль.");
      }
      panel().replaceChildren(await renderUsers());
    } catch (error) { say(error.message, true); }
  });
  const rows = users.map((user) => el("tr", {}, [
    el("td", { text: user.data.fullName }),
    el("td", { text: user.data.login }),
    el("td", { text: roleLabel[user.data.role] || user.data.role }),
    el("td", { text: user.data.groupId ? (groupName[user.data.groupId] || "Группа") : "—" }),
    el("td", { text: user.data.year ? String(user.data.year) : "—" }),
    el("td", { text: user.data.blocked ? "Заблокирован" : "Активен" }),
    el("td", {}, [el("button", { type: "button", class: "secondary", text: "Изменить", onclick: () => fillUser(form, user) })]),
  ]));
  return el("div", { class: "split" }, [
    el("div", { class: "card" }, [el("h2", { text: "Аккаунт" }), form]),
    el("div", { class: "card" }, [el("h2", { text: "Пользователи" }), table(["ФИО", "Логин", "Роль", "Группа", "Курс", "Статус", ""], rows)]),
  ]);
}

function fillUser(form, user) {
  form.elements.id.value = user.id;
  form.elements.login.value = user.data.login;
  form.elements.fullName.value = user.data.fullName;
  form.elements.role.value = user.data.role;
  form.elements.groupId.value = user.data.groupId || form.elements.groupId.value;
  form.elements.year.value = user.data.year || "";
  form.elements.blocked.checked = user.data.blocked;
  form.elements.initialPassword.required = false;
  say("Правка не меняет пароль. Очистите скрытое поле, чтобы создать новый аккаунт.");
}
