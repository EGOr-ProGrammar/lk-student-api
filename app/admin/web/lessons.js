import { call } from "./api.js";
import { el, field, say, selectInput, table, textInput } from "./dom.js";
import { formatRange, moscowDate, moscowInput, moscowStamp } from "./time.js";

export async function renderLessons() {
  const today = new Date();
  const from = new Date(today.getTime() - 7 * 86400000);
  const to = new Date(today.getTime() + 7 * 86400000);
  const courses = await allCourses();
  const courseName = Object.fromEntries(courses.map((course) => [course.id, course.subject.name + " · " + course.group.name]));
  const filter = el("form", {}, [
    field("С", textInput("from", moscowDate(from), "date")),
    field("По", textInput("to", moscowDate(to), "date")),
    el("button", { type: "submit", text: "Показать" }),
  ]);
  const form = el("form", { id: "lesson-form" }, [
    field("Назначение", selectInput("courseId", courses.map((course) => ({ id: course.id, name: courseName[course.id] })), courses[0] && courses[0].id)),
    field("Начало, Москва", textInput("startsAt", "", "datetime-local")),
    field("Окончание, Москва", textInput("endsAt", "", "datetime-local")),
    field("Аудитория", textInput("place")),
    el("input", { name: "id", type: "hidden" }),
    el("button", { type: "submit", text: "Сохранить черновик" }),
    el("button", {
      type: "button", class: "secondary", text: "Новый черновик",
      onclick: () => { form.reset(); form.elements.id.value = ""; say("Будет создано новое занятие, а не правка выбранного."); },
    }),
  ]);
  const list = el("div");
  filter.addEventListener("submit", async (event) => {
    event.preventDefault();
    await loadLessons(filter, list, form, courseName);
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const data = new FormData(form);
    const body = {
      courseId: data.get("courseId"),
      startsAt: moscowStamp(data.get("startsAt")),
      endsAt: moscowStamp(data.get("endsAt")),
      place: data.get("place").trim(),
    };
    const id = data.get("id");
    try {
      await call(id ? "/admin/lessons/" + id : "/admin/lessons", { method: id ? "PUT" : "POST", body });
      say(id ? "Черновик сохранён. В приложении он появится после публикации." : "Черновик создан. Опубликуйте его, чтобы занятие увидели студент и преподаватель.");
      form.elements.id.value = "";
      await loadLessons(filter, list, form, courseName);
    } catch (error) { say(error.message, true); }
  });
  const wrap = el("div", {}, [
    el("div", { class: "card" }, [el("h2", { text: "Период" }), filter]),
    el("div", { class: "card" }, [el("h2", { text: "Занятие" }), el("p", { class: "muted", text: "До публикации занятие скрыто. Повторная публикация без нового черновика оставляет текущую версию." }), form]),
    el("div", { class: "card" }, [el("h2", { text: "Расписание" }), list]),
  ]);
  await loadLessons(filter, list, form, courseName);
  return wrap;
}

async function allCourses() {
  const terms = await call("/terms");
  const lists = await Promise.all(terms.map((term) => call("/admin/courses", { query: { termId: term.id } })));
  return lists.flat();
}

async function loadLessons(filter, list, form, courseName) {
  const data = new FormData(filter);
  const lessons = await call("/admin/lessons", { query: { from: data.get("from"), to: data.get("to") } });
  const rows = lessons.map((lesson) => {
    const source = lesson.draft || lesson.published;
    return el("tr", {}, [
      el("td", { text: courseName[source.courseId] || "Назначение" }),
      el("td", { text: lesson.published ? formatRange(lesson.published.startsAt, lesson.published.endsAt) + ", " + lesson.published.place : "Не опубликовано" }),
      el("td", { text: lesson.draft ? formatRange(lesson.draft.startsAt, lesson.draft.endsAt) + ", " + lesson.draft.place : "Нет черновика" }),
      el("td", {}, [el("div", { class: "row-actions" }, [
        el("button", { type: "button", class: "secondary", text: "Править черновик", onclick: () => fillLesson(form, lesson) }),
        el("button", { type: "button", text: "Опубликовать", onclick: () => publishLesson(lesson.id, filter, list, form, courseName) }),
      ])]),
    ]);
  });
  list.replaceChildren(table(["Назначение", "Опубликовано", "Черновик", ""], rows));
}

function fillLesson(form, lesson) {
  const source = lesson.draft || lesson.published;
  form.elements.id.value = lesson.id;
  form.elements.courseId.value = source.courseId;
  form.elements.startsAt.value = moscowInput(source.startsAt);
  form.elements.endsAt.value = moscowInput(source.endsAt);
  form.elements.place.value = source.place;
  if (lesson.published) form.elements.courseId.value = lesson.published.courseId;
  say(lesson.published ? "Назначение опубликованного занятия фиксируется." : "Черновик ещё не опубликован.");
}

async function publishLesson(id, filter, list, form, courseName) {
  try {
    await call("/admin/lessons/" + id + "/publication", { method: "PUT" });
    say("Занятие опубликовано. Студент группы и преподаватель увидят его при обновлении.");
    await loadLessons(filter, list, form, courseName);
  } catch (error) { say(error.message, true); }
}
