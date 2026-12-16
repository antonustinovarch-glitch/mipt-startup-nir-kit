# Подключение языковых моделей

LLM нужна только для команд `review` и `assist`. Команды `init`, `check`, `build`, `similar`, `list` и `prompt` работают без ключей.

Сведения о провайдерах проверены 14.12.2026. Модели, лимиты и цены меняются — сверяйтесь с документацией по ссылкам.

## Как задать настройки

Скопируйте `.env.example` в `.env` и заполните нужные переменные:

```bash
cp .env.example .env
```

nirkit читает `.env` из текущей папки, то есть из той, откуда вы запускаете `python -m nirkit`. Переменные окружения, заданные в оболочке, важнее значений из `.env`.

Не коммитьте `.env`. Если вы держите его рядом с материалами проекта, `check` сообщит о нём как о секрете (P18).

### Ключи в связке ключей macOS (вместо .env)

На macOS ключи можно не хранить в файле. Скрипт спросит их скрыто и запишет в Keychain, nirkit прочитает их сам:

```bash
scripts/nirkit-keychain.sh set yandex     # YANDEX_API_KEY и YANDEX_FOLDER_ID
scripts/nirkit-keychain.sh set gigachat   # GIGACHAT_AUTH_KEY
scripts/nirkit-keychain.sh list           # что записано, без значений
scripts/nirkit-keychain.sh delete yandex  # удалить
```

Порядок: переменная окружения → `.env` → связка ключей. Пустая строка в `.env` не мешает ключу из связки.

Проверьте настройку:

```bash
python -m nirkit providers
```

Провайдер выбирается флагом `--provider` (по умолчанию `yandex`), модель — флагом `--model` или переменной `<ПРОВАЙДЕР>_MODEL`:

```bash
python -m nirkit review my-project --provider gigachat
python -m nirkit assist slide-text --provider cloudru --model zai-org/GLM-5.1 --input text.md
```

## Yandex AI Studio

Пошаговая инструкция для новичков — [yandex-setup.md](yandex-setup.md).

Провайдер `yandex`. OpenAI-совместимый API.

- Адрес: `https://ai.api.cloud.yandex.net/v1`
- Заголовки: `Authorization: Api-Key <секретный ключ>` и `OpenAI-Project: <folder_id>`
- Модель указывается как `gpt://<folder_id>/<модель>`. nirkit добавляет префикс сам, достаточно имени модели.
- API-ключу нужна роль `ai.languageModels.user`.
- Оплата за токены.

Переменные:

| Переменная | Обязательна | Значение |
|---|---|---|
| `YANDEX_API_KEY` | да | секретный API-ключ сервисного аккаунта |
| `YANDEX_FOLDER_ID` | да | идентификатор каталога |
| `YANDEX_MODEL` | нет | имя модели, по умолчанию `aliceai-llm-flash` |

Модели:

| Модель | Контекст |
|---|---|
| `aliceai-llm` | 128 тыс. токенов, временно ограничен 65 536 |
| `aliceai-llm-flash` | см. документацию |
| `yandexgpt-5.1` | 32 тыс. |
| `yandexgpt-5-pro` | 32 тыс. |
| `glm-5.4` | 256 тыс. |
| `deepseek-v4.1-flash` | 1 млн, временно ограничен 524 288. **Не рекомендуется** — см. ниже |
| `qwen3.6-35b-a3b` | 256 тыс. |

Документация: https://aistudio.yandex.ru/ru/docs/ai-studio/concepts/generation/models

## GigaChat

Провайдер `gigachat`.

Физическим лицам доступен freemium: 365 млн токенов на 12 месяцев, один поток. Из них:

- 250 млн — Lite (`GigaChat-2`);
- 40 млн — `GigaChat-2-Pro`;
- 25 млн — `GigaChat-2-Max`;
- 50 млн — `GigaChat-3-Ultra`.

Как работает доступ:

1. В личном кабинете получите ключ авторизации.
2. nirkit получает токен доступа: `POST https://ngw.devices.sberbank.ru:9443/api/v2/oauth` с заголовками `Authorization: Basic <ключ авторизации>` и `RqUID` (случайный uuid4), в теле формы `scope=GIGACHAT_API_PERS`. Токен живёт 30 минут, nirkit обновляет его сам.
3. Запросы идут на `https://api.giga.chat/v1/chat/completions`.

Старый адрес `gigachat.devices.sberbank.ru` работает только до 24.12.2026. Не используйте его.

**Сертификат.** Серверы GigaChat используют корневой сертификат НУЦ Минцифры. Скачайте его с https://www.gosuslugi.ru/crt и укажите путь в `GIGACHAT_CA_BUNDLE`. Никогда не отключайте проверку TLS: так ключ и ваши материалы может перехватить кто угодно в сети.

Переменные:

| Переменная | Обязательна | Значение |
|---|---|---|
| `GIGACHAT_AUTH_KEY` | да | ключ авторизации из личного кабинета, без изменений: nirkit подставляет его после `Basic` |
| `GIGACHAT_SCOPE` | нет | по умолчанию `GIGACHAT_API_PERS` (физические лица) |
| `GIGACHAT_CA_BUNDLE` | обычно да | путь к файлу сертификата НУЦ Минцифры |
| `GIGACHAT_MODEL` | нет | по умолчанию `GigaChat-2-Max` |
| `GIGACHAT_BASE_URL` | нет | другой адрес API, по умолчанию `https://api.giga.chat/v1` |

Документация: https://developers.sber.ru/docs/ru/gigachat/api/reference/rest/gigachat-api

## Cloud.ru Evolution Foundation Models

Провайдер `cloudru`. OpenAI-совместимый API.

- Адрес: `https://foundation-models.api.cloud.ru/v1`
- nirkit отправляет ключ в заголовке `Authorization: Bearer <ключ>`, как это делает OpenAI SDK. Мы не проверяли этот формат на реальном ключе — сверьте его с документацией.

Модели делятся на две группы:

- **внутренние** — работают внутри Cloud.ru, рекомендуем их;
- **внешние** — данные уходят за пределы Cloud.ru.

Внутренние модели:

- `Qwen/Qwen3.5-397B-A17B` (по умолчанию в nirkit)
- `Qwen/Qwen3.6-35B-A3B`
- `Qwen/Qwen3-Coder-Next`
- `deepseek-ai/DeepSeek-V4-Pro`
- `zai-org/GLM-5.1`
- `zai-org/GLM-4.7`
- `moonshotai/Kimi-K2.6`
- `MiniMaxAI/MiniMax-M3`
- `GigaChat/GigaChat-2-Max`

Переменные:

| Переменная | Обязательна | Значение |
|---|---|---|
| `CLOUDRU_API_KEY` | да | API-ключ |
| `CLOUDRU_MODEL` | нет | по умолчанию `Qwen/Qwen3.5-397B-A17B` |

Документация: https://cloud.ru/docs/foundation-models/ug/topics/overview__available__models

## Любой OpenAI-совместимый сервер

Провайдер `openai`. Подходит для локальных моделей: Ollama, LM Studio, vLLM. Материалы не покидают ваш компьютер.

| Переменная | Обязательна | Значение |
|---|---|---|
| `NIRKIT_BASE_URL` | да | адрес API, например `http://localhost:11434/v1` для Ollama |
| `NIRKIT_MODEL` | да | имя модели на сервере |
| `NIRKIT_API_KEY` | нет | ключ, если сервер его требует |

```bash
python -m nirkit review my-project --provider openai
```

## Веб-чат без API

Если ключа нет, соберите промпт в файл и вставьте его в чат GigaChat, Алисы или DeepSeek:

```bash
python -m nirkit prompt qg-hypothesis my-project --out p.txt
```

Файл содержит инструкцию эксперта и ваши материалы. Строки, похожие на секреты, уже удалены. Остальное проверьте сами перед вставкой.

## Что уходит провайдеру

- Текст системного промпта и промпта проверки.
- Файлы проекта, указанные в поле `files` промпта, и файлы из `--extra`. Общий объём материалов — до 60 000 символов, остальное обрезается.
- Строки, похожие на секреты (ключи API, токены, пароли, приватные ключи), заменяются на `[строка удалена: похоже на секрет]` до отправки.

Не отправляйте персональные данные респондентов: ФИО, телефоны, почту, названия компаний без согласия. Обезличьте расшифровки интервью заранее.

Блоки рассуждений `<think>…</think>` из ответа модели удаляются.

## Какую модель выбрать

Сравнение моделей Yandex по качеству и цене на реальном проекте — [model-comparison.md](model-comparison.md). Коротко: `aliceai-llm-flash` для регулярной самопроверки (6–30 ₽ за полную проверку), `aliceai-llm` перед защитой. Flash стоит по умолчанию.

- Для `review` с промптами, которые читают все файлы (`qg-claims`, `qg-economics`), нужен длинный контекст: `aliceai-llm`. Контекста 32 тыс. токенов у YandexGPT может не хватить.
- **Рассуждающие модели `deepseek-v4.1-flash`, `qwen3.6-35b-a3b`, `glm-5.4` не используйте.** На прогоне 16.12.2026 по реальному проекту они тратили лимит ответа на рассуждения и чаще всего возвращали пустой ответ (DeepSeek — 9 пустых из 15, Qwen — 13, GLM — 12), а токены списывались, причём в 1,5 раза больше, чем у моделей Яндекса. На проектах с большим объёмом первички они не справляются. Алиса и YandexGPT прошли все 15 проверок.
- Для коротких помощников (`slide-text`, `hypothesis-builder`) подойдёт любая модель.
- Если материалы чувствительные — локальная модель через провайдер `openai` или внутренние модели Cloud.ru.

Ответ модели — подсказка для самопроверки. Модель может ошибаться и выдумывать. Перепроверяйте каждое утверждение по своим материалам.
