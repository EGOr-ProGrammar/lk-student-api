# Контракт приложения и примеры

## Контракт для приложения

Актуальные исполняемые DTO и параметры — в OpenAPI, реализация — `app/dto.py` и
пакетах `app/api`, `app/schedule` и `app/journal`. Этот раздел содержит примеры, а не отдельную спецификацию.
ID — UUID учётной записи, JSON — camelCase, время — ISO 8601 со смещением.
`expiresAt` — срок access-токена; срок refresh — 30 дней от первоначального входа.
Access действует 15 минут; оба срока настраиваются в `.env`.

Пример входа и чтения профиля в PowerShell (токены остаются в переменных):

```powershell
$base = 'http://localhost:8000/api/v1'
$session = Invoke-RestMethod -Method Post -Uri "$base/auth/login" -ContentType 'application/json' -Body '{"identifier":"student.demo","password":"Student-demo-2026!"}'
$auth = @{ Authorization = "Bearer $($session.accessToken)" }
Invoke-RestMethod "$base/me" -Headers $auth
Invoke-RestMethod "$base/terms" -Headers $auth
Invoke-RestMethod "$base/me/courses?termId=00000000-0000-4000-8000-000000000006" -Headers $auth
Invoke-RestMethod "$base/me/lessons?from=2026-12-07&to=2026-12-07" -Headers $auth
$body = @{ refreshToken = $session.refreshToken } | ConvertTo-Json
$session = Invoke-RestMethod -Method Post -Uri "$base/auth/refresh" -ContentType 'application/json' -Body $body
$auth = @{ Authorization = "Bearer $($session.accessToken)" }
$body = @{ refreshToken = $session.refreshToken } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "$base/auth/logout" -ContentType 'application/json' -Headers $auth -Body $body
```

`POST /auth/login` возвращает HTTP 200:

```json
{"accessToken":"<access>","refreshToken":"<refresh>","expiresAt":"2026-12-07T10:15:00Z"}
```

`GET /me` для студента:

```json
{"id":"00000000-0000-4000-8000-000000000003","fullName":"Студент Демонстрационный","role":"student","group":{"id":"00000000-0000-4000-8000-000000000001","name":"ДЕМО-101"},"year":1}
```

Для staff и admin `group` и `year` равны `null`. Назначенные преподавателю дисциплины
читаются через `/me/courses?termId=...`, не через расширение Profile.
Студент получает назначения своей группы, staff — свои; admin получает 403 на
личные учебные маршруты. `/terms` и `/me` доступны всем трём ролям.

`GET /me/lessons?from=2026-12-07&to=2026-12-07` для студента или staff:

```json
[
  {
    "id":"00000000-0000-4000-8000-000000000008",
    "course":{
      "id":"00000000-0000-4000-8000-000000000007",
      "subject":{"id":"00000000-0000-4000-8000-000000000002","name":"Демонстрационные основы программирования"},
      "group":{"id":"00000000-0000-4000-8000-000000000001","name":"ДЕМО-101"},
      "teacher":{"id":"00000000-0000-4000-8000-000000000004","name":"Преподаватель Демонстрационный"},
      "termId":"00000000-0000-4000-8000-000000000006"
    },
    "startsAt":"2026-12-07T07:00:00Z",
    "endsAt":"2026-12-07T08:30:00Z",
    "place":"Демо-аудитория 101",
    "canCheckIn":false,
    "myAttendance":null
  }
]
```

Смещение ответа может быть `Z` или `+00:00`; это тот же момент, что `10:00+03:00`.
В примере занятие уже не идёт и отметки нет, поэтому `canCheckIn` равен `false`.
Пока пара идёт и своей отметки нет, студент получает `canCheckIn: true`.
У преподавателя `canCheckIn` всегда `false`, а `myAttendance` — `null`.
Query-даты относятся к `UNIVERSITY_TIMEZONE=Europe/Moscow`; обе границы включены
по дате **начала** занятия (от 00:00 `from` до 00:00 дня после `to`).
`from > to`, невалидные даты/UUID/JSON и отсутствующие параметры дают 422.
Неизвестный семестр даёт 404; существующий семестр без назначений — `[]`.

Общий формат ошибки, например HTTP 401 при неверном пароле:

```json
{"code":"UNAUTHENTICATED","message":"Неверные учётные данные или недействительная сессия","fieldErrors":{}}
```

HTTP 422, например отсутствующий `identifier`:

```json
{"code":"VALIDATION_ERROR","message":"Проверьте параметры запроса","fieldErrors":{"identifier":"Некорректное или отсутствующее значение"}}
```

Refresh не требует Bearer и принимает `{"refreshToken":"<refresh>"}`. Каждый успешный
refresh возвращает новую пару; прежний refresh сразу недействителен. Клиент должен
атомарно сохранить новую пару и сериализовать refresh-запросы. Logout требует Bearer
и текущий refresh в JSON, возвращает 204 без тела и отзывает указанную собственную
сессию. Другие сессии пользователя продолжают работать. Указание чужой сессии — 403.
Access JWT содержит ID пользователя и сессии, не пароль/роль; при каждом запросе
сервер заново читает пользователя, блокировку и состояние сессии из БД.
Блокировка даёт 403 и отзывает все сессии, разблокировка их не восстанавливает.
Невалидная, просроченная или отозванная сессия даёт 401.

## Шаг 4. Посещаемость и оценки

Сервер сверяет самостоятельную отметку со своим временем и опубликованной версией
занятия. Окно — от `startsAt` включительно до `endsAt` не включая его. Повторный
`PUT /lessons/{id}/attendance/me` возвращает уже сохранённую отметку и не создаёт
вторую. Вне окна новый запрос студента даёт 409 `CHECK_IN_CLOSED`.

`GET /lessons/{id}/attendance` видит только преподаватель этого занятия. В списке
все студенты группы: без записи статус `unmarked` и `updatedAt: null`. Уже
поставленная отметка остаётся в журнале, даже если студента потом перевели.
`PUT /lessons/{id}/attendance/{studentId}` принимает `present` или `absent` и
работает и во время пары, и после неё. Студент видит исправление в `myAttendance`,
пока занятие ещё относится к его группе.

`GET /courses/{id}/students` доступен только назначенному staff и возвращает студентов группы назначения. Студенту этот список недоступен (403).
`GET /courses/{id}/grades` для студента содержит только его оценки, для
преподавателя — все оценки назначения. `POST` создаёт оценку, `PUT
/courses/{id}/grades/{gradeId}` меняет текст, балл и дату, но не студента и не
курс. `GET /me/diary?termId` собирает дисциплины семестра и свои оценки. После
перевода в другую группу студент больше не отмечает старую пару и не видит её
список, но свою оценку в дневнике видит. Чужое назначение и чужой журнал дают
403, отсутствующее занятие — 404.

Переиспользуемые проверки в `app/auth.py`: `current_principal`, `require_roles`,
`course_scope` и `require_course`. В будущих маршрутах недостаточно проверки роли:
проверяйте назначение преподавателя либо группу студента. Перед записью блокируйте
нужные строки в транзакции. Авторизация входа/refresh блокирует сначала users,
затем sessions; придерживайтесь того же порядка при работе с сессиями.

## Права, canCheckIn и неизменность записей

| Операция | student | staff | admin |
| --- | --- | --- | --- |
| `/me`, `/terms` | свой профиль, семестры | свой профиль, семестры | свой профиль, семестры |
| `/me/courses`, `/me/lessons` | своя группа | текущее назначение | 403 |
| PUT `/lessons/{id}/attendance/me` | только себя в своей группе | 403 | 403 |
| GET/PUT журнала занятия | 403 | только своё занятие | 403 |
| `/courses/{id}/students` | 403 | только свой курс | 403 |
| GET `/courses/{id}/grades` | только собственные оценки | все оценки своего курса | 403 |
| POST/PUT оценок | 403 | только свой курс | 403 |
| `/me/diary` | свои оценки и курсы семестра | свои назначения, пустой current | 403 |

Без Bearer — 401, заблокированный аккаунт — 403. Роли не берутся из тела запроса
или утверждений клиента. Чужие журнал/курс — 403, отсутствующая оценка или её запрос
под другим courseId — 404. Студент никогда не получает оценки одногруппников.

`canCheckIn=true` только для student, если опубликованное занятие относится к его
текущей группе, сохранённой отметки нет и серверное время `startsAt <= now < endsAt`.
Сохранённая `present` или `absent` выключает флаг. У staff флаг false, myAttendance null.
Флаг — состояние на момент ответа; сервер заново проверяет условия при PUT.
Клиент не должен запрещать обновление данных после 409: сначала обновите расписание.

Первый PUT создаёт present. Повтор возвращает ту же сохранённую отметку, в том числе
absent после исправления staff и после окончания пары. Он не меняет updatedAt/updated_by.
Первый запрос в момент endsAt уже закрыт. Пять конкурентных запросов сохраняют одну
строку благодаря блокировкам и PK `(lesson_id, student_id)`.

В журнале unmarked с updatedAt=null формируется без записи в БД. Staff исправляет
present/absent на той же строке с новым автором и серверным временем. При замене
преподавателя доступ сразу проверяется по новому назначению, включая записи прошлых пар.

Grade.id стабилен. При PUT меняются только title, value и date, обновляются автор и
время. StudentId заменить нельзя (409), перенести grade под другой courseId нельзя (404).
Последующий GET дневника возвращает последнее сохранённое значение. Курсы фильтруются
по termId, даты отдельных работ остаются данными GradeInput и не заменяют семестр курса.

## Строковое значение и шкала

В PDF и истории нет согласованного списка оценок. По умолчанию value — непустой текст
до 100 символов после удаления пробелов по краям. Это проверка формата, **не проверка
университетской шкалы**. Нет автоматического преобразования в число или добавления
пятибалльной/стобалльной шкалы.

После согласования список допустимых строк задаётся `GRADE_VALUES` в `.env` как
JSON-массив. Настройка необязательна; конкретный список в `.env.example` намеренно
не указан. Пустой список, пустые строки, дубликаты и значения длиннее 100 символов
не допускаются. После изменения настройки пересоздайте контейнер API:

```sh
docker compose up -d --force-recreate api
```

При настроенной шкале и POST, и PUT отклоняют значение вне списка с 422 и
`fieldErrors.value`. Чтение старых оценок не ограничивается новой шкалой; данные
не переписываются автоматически. Решение команды о конкретной шкале ещё требуется.

## Воспроизводимый сценарий отметки и оценки

Seed-занятия имеют фиксированные даты 7 и 8 декабря 2026 года. После этих дат новый
самостоятельный PUT на них закономерно получает 409. Для проверки успешной отметки
создайте **новое вымышленное занятие** через существующий административный API;
seed и старые занятия изменять не нужно. Пример PowerShell для локальной зоны Europe/Moscow:

```powershell
$base = 'http://localhost:8000/api/v1'
function Demo-Login($identifier, $password) {
    $body = @{ identifier = $identifier; password = $password } | ConvertTo-Json
    Invoke-RestMethod -Method Post "$base/auth/login" -ContentType 'application/json' -Body $body
}
$admin = Demo-Login 'admin.demo' 'Admin-demo-2026!'
$student = Demo-Login 'student.demo' 'Student-demo-2026!'
$staff = Demo-Login 'staff.demo' 'Staff-demo-2026!'
$ah = @{ Authorization = "Bearer $($admin.accessToken)" }
$sh = @{ Authorization = "Bearer $($student.accessToken)" }
$th = @{ Authorization = "Bearer $($staff.accessToken)" }
$courseId = '00000000-0000-4000-8000-000000000007'
$studentId = '00000000-0000-4000-8000-000000000003'
$termId = '00000000-0000-4000-8000-000000000006'
$now = [DateTimeOffset]::UtcNow.ToOffset([TimeSpan]::FromHours(3))
$day = $now.ToString('yyyy-MM-dd')
$body = @{
    courseId = $courseId
    startsAt = $now.AddMinutes(-5).ToString('o')
    endsAt = $now.AddMinutes(55).ToString('o')
    place = 'Вымышленная тестовая аудитория'
} | ConvertTo-Json
$draft = Invoke-RestMethod -Method Post "$base/admin/lessons" -Headers $ah -ContentType 'application/json' -Body $body
$lessonId = $draft.id
$published = Invoke-RestMethod -Method Put "$base/admin/lessons/$lessonId/publication" -Headers $ah
Invoke-RestMethod "$base/me/lessons?from=$day&to=$day" -Headers $sh
$mark = Invoke-RestMethod -Method Put "$base/lessons/$lessonId/attendance/me" -Headers $sh
Invoke-RestMethod "$base/lessons/$lessonId/attendance" -Headers $th
$corrected = Invoke-RestMethod -Method Put "$base/lessons/$lessonId/attendance/$studentId" -Headers $th -ContentType 'application/json' -Body '{"status":"absent"}'
$again = Invoke-RestMethod -Method Put "$base/lessons/$lessonId/attendance/me" -Headers $sh
# $again возвращает absent, не перезаписывая исправление преподавателя.
$body = @{ studentId=$studentId; title='Демонстрационная работа'; value='демо: выполнено'; date=$day } | ConvertTo-Json
$grade = Invoke-RestMethod -Method Post "$base/courses/$courseId/grades" -Headers $th -ContentType 'application/json' -Body $body
$body = @{ studentId=$studentId; title='Демонстрационная работа'; value='демо: исправлено'; date=$day } | ConvertTo-Json
$grade = Invoke-RestMethod -Method Put "$base/courses/$courseId/grades/$($grade.id)" -Headers $th -ContentType 'application/json' -Body $body
Invoke-RestMethod "$base/me/diary?termId=$termId" -Headers $sh
```

Пример предполагает исходные локальные назначения и ненастроенную шкалу; при явной
GRADE_VALUES используйте согласованную допустимую строку. При смене преподавателя
войдите соответствующим аккаунтом. Скрипт создаёт новые учебные записи, они сохраняются
в локальной БД. Пароли здесь только общие вымышленные локальные данные.

День и неделя используют один маршрут: для дня `from` равен `to`, для недели
передаются её первая и последняя даты. Не переводите query-даты в UTC; смещение
применяется к ISO-времени занятий. Новые опубликованные версии видны при следующем GET.

## Примеры ответов журнала и дневника

Attendance (серверное время приведено для примера):

```json
{"person":{"id":"00000000-0000-4000-8000-000000000003","name":"Студент Демонстрационный"},"status":"absent","updatedAt":"2026-12-17T06:10:00Z"}
```

Журнал до отметки возвращает массив Attendance:

```json
[{"person":{"id":"00000000-0000-4000-8000-000000000003","name":"Студент Демонстрационный"},"status":"unmarked","updatedAt":null}]
```

Grade (UUID id создаётся при POST, PUT сохраняет его):

```json
{"id":"10000000-0000-4000-8000-000000000001","courseId":"00000000-0000-4000-8000-000000000007","data":{"studentId":"00000000-0000-4000-8000-000000000003","title":"Демонстрационная работа","value":"демо: исправлено","date":"2026-12-17"}}
```

Diary без оценок и назначений в выбранном семестре:

```json
{"term":{"id":"10000000-0000-4000-8000-000000000002","name":"Тестовый семестр","start":"2027-02-01","end":"2027-06-30"},"courses":[],"current":[]}
```

У семестра с оценками courses содержит Course из примера расписания выше, а current —
массив Grade, например приведённую запись с последним сохранённым value. Контракт
не содержит отдельного списка «старых версий оценок» или поля teacherId внутри GradeInput.

## Ошибки учебных операций

Все ответы ошибок — `Error(code, message, fieldErrors)`, без токенов, хешей и SQL.

| HTTP | code | Пример причины |
| --- | --- | --- |
| 401 | UNAUTHENTICATED | Нет Bearer, истёк access/refresh, отозванная сессия |
| 403 | FORBIDDEN | Блокировка, не та роль, чужой журнал/курс |
| 404 | NOT_FOUND | Нет опубликованного занятия, оценки или семестра |
| 409 | CHECK_IN_CLOSED | Первая отметка до startsAt или начиная с endsAt |
| 409 | CONFLICT | Замена studentId оценки, изменение фиксированного назначения |
| 422 | VALIDATION_ERROR | Некорректный UUID/дата, пустое значение, чужая группа при POST оценки, значение вне настроенной шкалы |

```json
{"code":"CHECK_IN_CLOSED","message":"Самостоятельная отметка доступна только во время занятия","fieldErrors":{}}
```

```json
{"code":"FORBIDDEN","message":"Нет доступа к занятию","fieldErrors":{}}
```

```json
{"code":"NOT_FOUND","message":"Оценка не найдена","fieldErrors":{}}
```

```json
{"code":"CONFLICT","message":"Студента и назначение у оценки менять нельзя","fieldErrors":{}}
```

```json
{"code":"VALIDATION_ERROR","message":"Проверьте параметры запроса","fieldErrors":{"value":"Оценка не входит в настроенную шкалу"}}
```

## Влияние на приложение

Новые DTO не введены сверх PDF: GradeInput, Grade, Diary и Attendance теперь имеют
работающие маршруты. Session, Profile, Course и Lesson сохраняют форму JSON.
`canCheckIn` и `myAttendance` теперь отражают реальные данные вместо ограничения шага 1.
Список студентов ограничен staff; для student используйте /me, собственный дневник и
myAttendance в расписании. Bearer и ротация refresh не изменены. Клиенту нужны
обработка 409 CHECK_IN_CLOSED, nullable updatedAt у unmarked и строковый value.
Репозиторий приложения не менялся: в нём ещё нет моделей и запросов для переноса.
