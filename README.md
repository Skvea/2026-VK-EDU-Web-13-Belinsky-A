# BezBazara

Сайт вопросов и ответов на Django (VK Education, курс по вебу).
Домашнее задание 6: Nginx (статика, `/uploads/`, gzip, кэширование, `upstream`, `proxy_cache`), Gunicorn, отдельный WSGI-скрипт, нагрузочное тестирование (`ab`).

## Запуск через Docker Compose

Нужен установленный Docker.

```bash
docker compose up --build
```

Сервисы:
- Сайт (через Nginx): http://localhost/
- Статика (проверка Nginx): http://localhost/sample.html
- Загрузки (`/uploads/`): http://localhost/uploads/sample.txt
- Django (Gunicorn, 2 воркера): http://localhost:8000/
- Отдельный WSGI-скрипт (GET/POST параметры, без Django): http://localhost:8081/
- Панель администратора: http://localhost/admin/ (логин `admin`, пароль `admin`)
- MailDev (веб-интерфейс писем): http://localhost:1080/
- Centrifugo (WebSocket / Admin UI): http://localhost:8001/
- PostgreSQL 16 (`db`), Redis 7 (`redis`), Celery Worker (`celery`), Celery Beat (`celerybeat`), Nginx (`nginx`), WSGI (`wsgi`)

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
| `/tag/<tag_id>/` | `tag` | Список вопросов по тегу (404, если тег не найден) |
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

## Нагрузочное тестирование (`ab`)

Полный вывод сохранён в `benchmarks.txt`. Замеры проводились для документов сопоставимого размера (~3.9–4.5 КБ, `ab -c 10`):

| Тест | URL | Размер | Req/sec | Mean time (ms) |
|------|-----|--------|---------|----------------|
| 1. Статика через Nginx | `http://127.0.0.1/sample.html` | 3981 B | 2703.18 | 3.699 |
| 2. Статика через Gunicorn | `http://127.0.0.1:8081/sample.html` | 3981 B | 964.98 | 10.363 |
| 3. Динамика через Gunicorn | `http://127.0.0.1:8081/?a=1` | 4586 B | 1498.28 | 6.674 |
| 4. Динамика Nginx → Gunicorn (без кэша) | `http://127.0.0.1/login/` (`X-No-Cache: 1`) | 3909 B | 521.10 | 19.190 |
| 5. Динамика Nginx → Gunicorn (`proxy_cache`) | `http://127.0.0.1/login/` | 3909 B | 3915.53 | 2.554 |

Выводы:
- Отдача статики через Nginx быстрее отдачи статики через Gunicorn примерно в **2.8 раза** (и быстрее проксированного Django без кэша в **5.2 раза**).
- `proxy_cache` в Nginx ускоряет отдачу динамической страницы с **521.10** до **3915.53 req/sec** — примерно в **7.5 раза**.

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
nginx/                  конфигурация Nginx (nginx.conf, 45 строк)
uploads/                директория загружаемых файлов (/uploads/)
gunicorn.conf.py        конфигурация Gunicorn (2 воркера)
wsgi_app.py             отдельный WSGI-скрипт без Django (порт 8081)
benchmarks.txt          результаты нагрузочного тестирования (ab)
docker-compose.yml      сервисы db, redis, centrifugo, maildev, web, wsgi, nginx, celery, celerybeat
Dockerfile              сборка образа python:3.12-slim
requirements.txt        зависимости проекта
.env.example            пример переменных окружения
```
