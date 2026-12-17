# Публикация расписания

## Шаг 2. Веб-админка

Панель: [http://localhost:8000/admin](http://localhost:8000/admin). Код разложен по зонам
`app/admin/users.py`, `catalog.py`, `courses.py`, `lessons.py`; сервисы собираются в
`app/admin/__init__.py` и передаются в маршруты вручную. Страница и скрипты лежат в
`app/admin/web`. Вход тот же
`POST /auth/login`; маршруты ниже требуют роль `admin`. Токен панели хранится в
`sessionStorage` браузера и уходит заголовком `Authorization`. Время в формах — московское,
на сервер уходит ISO 8601 со смещением `+03:00`.

Черновик не попадает в `GET /me/lessons`. После `PUT /admin/lessons/{id}/publication`
его видят студент группы и назначенный преподаватель. Повтор без нового черновика
не создаёт версию. Повтор с черновиком заменяет опубликованные время и аудиторию.

Пример от администратора:

```powershell
$base = 'http://localhost:8000/api/v1'
$admin = Invoke-RestMethod -Method Post -Uri "$base/auth/login" -ContentType 'application/json' -Body '{"identifier":"admin.demo","password":"Admin-demo-2026!"}'
$auth = @{ Authorization = "Bearer $($admin.accessToken)" }
Invoke-RestMethod "$base/admin/groups" -Headers $auth
Invoke-RestMethod "$base/admin/lessons?from=2026-12-07&to=2026-12-08" -Headers $auth
```

Новые модели: `UserInput`, `UserCreate` (`UserInput` и `initialPassword`), `User`,
`NameInput`, `TermInput`, `CourseInput`, `LessonInput`, `AdminLesson`.
`GET /admin/users` принимает необязательные `role` и `q` (фрагмент ФИО или логина).
`GET /admin/lessons` требует `from` и `to`, `GET /admin/courses` требует `termId`.
Ошибки те же: 401, 403, 404, 409 `CONFLICT`, 422 `VALIDATION_ERROR`.
