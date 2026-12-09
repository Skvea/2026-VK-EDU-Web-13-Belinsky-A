# BezBazara

Сайт вопросов и ответов на Django (VK Education, курс по вебу).
Домашнее задание 5: Redis, Celery + Celery Beat (RedBeat), кэширование, real-time обновления через Centrifugo, email-уведомления (SMTP / MailDev), полнотекстовый поиск PostgreSQL (GIN-индекс).

## Запуск через Docker Compose

Нужен установленный Docker.

```bash
docker compose up --build
```

Сервисы:
- Сайт: http://localhost:8000/
- Панель администратора: http://localhost:8000/admin/ (логин `admin`, пароль `admin`)
- MailDev (веб-интерфейс писем): http://localhost:1080/
- Centrifugo (WebSocket / Admin UI): http://localhost:8001/
- PostgreSQL 16 (`db`), Redis 7 (`redis`), Celery Worker (`celery`), Celery Beat (`celerybeat`)

Остановить: `Ctrl+C`, затем `docker compose down`.

Данные базы сохраняются в volume `pg_data`. Загруженные аватарки хранятся в volume `media_data`.

Создать нового суперпользователя:
```bash
docker compose exec web python manage.py createsuperuser
```

## Запуск локально

Нужен Python 3.12+ и запущенные сервисы окружения (например, `docker compose up -d db redis centrifugo maildev`).

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python manage.py migrate
python manage.py runserver
```

Отдельные терминалы для фоновых задач (при локальном запуске):
```bash
celery -A application worker -l info
celery -A application beat -l info
```

## Наполнение данными (fill_db)

Команда наполняет базу тестовыми данными без N+1 запросов:

```bash
python manage.py fill_db [ratio]
```

Через Docker:
```bash
docker compose exec web python manage.py fill_db 100
```

Пропорции:
- Пользователи: `ratio`
- Вопросы: `ratio * 10`
- Ответы: `ratio * 100`
- Теги: `ratio`
- Оценки: `ratio * 200`

Генератор тестовых данных (Faker) настроен на английский язык (`en_US`).

## Страницы и API

| URL | Имя маршрута | Описание |
|-----|--------------|----------|
| `/` | `index` | Список новых вопросов с пагинацией и фильтрацией `?q=` |
| `/hot/` | `hot` | Список лучших вопросов |
| `/tag/<tag_name>/` | `tag` | Список вопросов по тегу (404, если тег не найден) |
| `/question/<question_id>/` | `question` | Вопрос, список ответов, форма добавления ответа (`ModelForm`) и real-time обновления через Centrifugo |
| `/ask/` | `ask` | Форма создания вопроса (`ModelForm`), доступна авторизованным |
| `/login/` | `login` | Форма входа с поддержкой и валидацией `?next=` |
| `/logout/` | `logout` | Выход из аккаунта с возвратом на текущую страницу |
| `/signup/` | `signup` | Форма регистрации с валидацией паролей и созданием Profile |
| `/profile/` | `profile` | Редактирование профиля и загрузка аватарок (`login_required`) |
| `/admin/` | `admin` | Панель администратора (локализована на русский язык) |
| `/api/vote/question/` | `vote_question` | AJAX лайк / дизлайк вопроса |
| `/api/vote/answer/` | `vote_answer` | AJAX лайк / дизлайк ответа |
| `/api/answer/correct/` | `mark_correct` | AJAX отметка правильного ответа (только автор вопроса) |
| `/api/search/` | `search_suggestions` | Полнотекстовые поисковые подсказки (GIN + `SearchVector`) |

## Запуск тестов

```bash
python manage.py test
```

## Структура

```
application/            настройки проекта, celery.py, wsgi/asgi и корневой urls.py
centrifugo/             конфигурация Centrifugo (config.json)
core/                   пользовательский функционал (профиль, вход, выход, регистрация), базовый шаблон
  forms.py              LoginForm, BaseUserProfileForm, SignupForm, ProfileEditForm
  templates/core/       base.html и подшаблоны (includes/)
  static/core/          стили, скрипты (app.js), картинки
  utils.py              функция пагинации paginate()
questions/              вопросы, ответы, теги, оценки
  forms.py              QuestionForm, AnswerForm, VoteForm, MarkCorrectForm
  services.py           расчёт и кэширование тегов/пользователей, генерация JWT для Centrifugo
  tasks.py              Celery-таски (кэш, Centrifugo, email)
  templates/questions/  шаблоны страниц вопросов и ответов
  management/commands/  команда fill_db
docker-compose.yml      сервисы db, redis, centrifugo, maildev, web, celery, celerybeat
Dockerfile              сборка образа python:3.12-slim
requirements.txt        зависимости проекта
.env.example            пример переменных окружения
```
