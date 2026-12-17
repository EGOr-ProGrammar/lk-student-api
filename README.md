# API личного кабинета СПбГУТ

Python 3.12, FastAPI, SQLAlchemy, Alembic и PostgreSQL 17. Базовый путь — `/api/v1`.
В пилоте работают вход и профиль, веб-админка и публикация расписания,
чтение опубликованных занятий, посещаемость, журнал преподавателя и оценки.

## Запуск

Нужны Git и Docker Desktop/Engine с Compose v2+ (Linux containers).
В каталоге API:

```powershell
Copy-Item .env.example .env
docker compose up --build
```

В Linux/macOS: `cp .env.example .env`. Откройте [Swagger UI](http://localhost:8000/docs)
или [веб-админку](http://localhost:8000/admin). OpenAPI — `/openapi.json`.

PostgreSQL хранится в именованном томе. Обычный `docker compose down` сохраняет
данные. Миграции и локальный идемпотентный seed запускаются до API; ошибка прерывает
запуск. Рабочий `.env`, файлы БД и дампы в Git не входят.

## Документация

- [Настройка, аккаунты, seed и сброс локальной БД](docs/setup.md).
- [Контракт, HTTP-примеры и правила посещаемости/оценок](docs/api.md).
- [Схема и транзакционные правила для бэкенда](docs/schema.md).
- [Веб-админка и публикация](docs/admin.md).
- [Интеграционные тесты и проверка Compose](docs/testing.md).
- [Изученное состояние, основание изменений и совместимость приложения](docs/project-state.md).
- [Совместная работа и изменения контрактов](docs/contributing.md).

Источник исполняемого контракта — OpenAPI, схемы БД — миграции. Документация
содержит пояснения и примеры. DTO используют camelCase, роли student/staff/admin.
Согласованной учебной шкалы пока нет; `value` сохраняется строкой. Настройка
явной серверной шкалы описана в документации контракта.

## Проверка

```sh
docker compose --profile test run --build --rm tests
docker compose exec api alembic check
```

Тесты используют отдельные временные PostgreSQL-БД и не очищают данные разработчика.
Подробности и воспроизводимые сценарии находятся в `docs/testing.md`.
