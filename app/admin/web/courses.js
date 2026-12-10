import { call } from "./api.js";
import { el, field, panel, say, selectInput, table } from "./dom.js";

export async function renderCourses(selectedTerm) {
  const [terms, groups, subjects, staff] = await Promise.all([
    call("/terms"), call("/admin/groups"), call("/admin/subjects"), call("/admin/users", { query: { role: "staff" } }),
  ]);
  const teachers = staff.map((user) => ({ id: user.id, name: user.data.fullName }));
  const termId = selectedTerm || (terms[0] && terms[0].id);
  const courses = termId ? await call("/admin/courses", { query: { termId } }) : [];
  const form = el("form", {}, [
    field("Семестр", selectInput("termId", terms.map((term) => ({ id: term.id, name: term.name })), termId)),
    field("Дисциплина", selectInput("subjectId", subjects, subjects[0] && subjects[0].id)),
    field("Группа", selectInput("groupId", groups, groups[0] && groups[0].id)),
    field("Преподаватель", selectInput("teacherId", teachers, teachers[0] && teachers[0].id)),
    el("input", { name: "id", type: "hidden" }),
    el("button", { type: "submit", text: "Сохранить назначение" }),
  ]);
  form.elements.termId.addEventListener("change", async () => {
    panel().replaceChildren(await renderCourses(form.elements.termId.value));
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const data = new FormData(form);
    const body = {
      termId: data.get("termId"), subjectId: data.get("subjectId"),
      groupId: data.get("groupId"), teacherId: data.get("teacherId"),
    };
    const id = data.get("id");
    try {
      await call(id ? "/admin/courses/" + id : "/admin/courses", { method: id ? "PUT" : "POST", body });
      say(id ? "Назначение обновлено." : "Назначение создано.");
      panel().replaceChildren(await renderCourses());
    } catch (error) { say(error.message, true); }
  });
  const rows = courses.map((course) => el("tr", {}, [
    el("td", { text: course.subject.name }),
    el("td", { text: course.group.name }),
    el("td", { text: course.teacher.name }),
    el("td", {}, [el("button", {
      type: "button", class: "secondary", text: "Изменить",
      onclick: () => {
        form.elements.id.value = course.id;
        form.elements.subjectId.value = course.subject.id;
        form.elements.groupId.value = course.group.id;
        form.elements.teacherId.value = course.teacher.id;
        say("Если по назначению уже есть опубликованные занятия, меняется только преподаватель.");
      },
    })]),
  ]));
  return el("div", { class: "split" }, [
    el("div", { class: "card" }, [el("h2", { text: "Назначение" }), form]),
    el("div", { class: "card" }, [table(["Дисциплина", "Группа", "Преподаватель", ""], rows)]),
  ]);
}
