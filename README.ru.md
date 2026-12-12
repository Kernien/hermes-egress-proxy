# Hermes Egress Proxy

![Hermes Egress Proxy](docs/banner.png)

[English](README.md) | **Русский**

Опциональный плагин для Hermes, который направляет поддерживаемый модельный трафик через именованные профили HTTP(S)/SOCKS5-прокси и добавляет индикатор состояния в Hermes Desktop (с автоматическим переключением языка интерфейса English / Русский).

Плагин не заменяет `Hermes.exe`, не патчит ядро Hermes и не меняет системный прокси Windows.

## Что входит в плагин

- **Транспорт провайдера** — отдельный HTTP-клиент с привязкой к прокси для всех зарегистрированных провайдеров Hermes с режимами `chat_completions` и `codex_responses` (40+ провайдеров: `openai-codex`, `gemini`, `openrouter`, `deepseek`, `xai`, `alibaba`, `fireworks`, `deepinfra`, `huggingface`, `kimi-coding`, `qwen-oauth`, `nvidia`, `nous`, `vertex`, `custom` и др.; локальный `lmstudio` и loopback-адреса автоматически исключаются).
- **Интерфейс в Desktop** — индикатор в статус-баре, поповер с переключением профилей, кнопкой **Отключить прокси** (`Disable proxy`), проверкой доступности, страны выхода и задержки, а также страница управления профилями (`/hermes-egress-proxy-settings`).
- **Опциональный Windows-помощник (`hermes-redirect`)** — отдельно включаемый helper с подтверждением UAC для дерева процессов Hermes.

Область действия Windows-помощника ограничена **IPv4/TCP**. Это не системный VPN и он не заявляет универсальное покрытие всего сетевого трафика.

## Установка

Установка напрямую с GitHub:

```bash
hermes plugins install Kernien/hermes-egress-proxy --enable
```

После добавления в официальный каталог Hermes:

```bash
hermes plugins install hermes-egress-proxy
```

Без флага `--enable` плагин устанавливается неактивным. Опциональный Windows-помощник загружается и запускается только по явному действию пользователя и требует прав администратора (UAC).

## Настройка

Откройте **Управление прокси** из поповера в статус-баре (`/hermes-egress-proxy-settings`) или перейдите в **Настройки → Плагины → Hermes Egress Proxy → Настройки агента**.
Изменения профилей (добавление, выбор, отключение, удаление) сохраняются в `config.yaml` без изменения защищённых учётных данных и применяются после контролируемого перезапуска Gateway.

В `config.yaml` хранятся только адреса прокси **без логина и пароля**:

```yaml
plugins:
  entries:
    hermes-egress-proxy:
      settings:
        enabled: true
        active_profile: default
        profiles:
          - id: default
            name: Default
            url: socks5://proxy-host:11743
```

Устаревший одиночный формат (`model_proxy.url`) также поддерживается, если профили плагина не заданы.

Защищённые учётные данные прокси задаются через скрытое поле `credentials` (секрет `MODEL_PROXY_CREDENTIALS`). Для одного прокси:

```json
{"url":"socks5://proxy-host:11743","username":"...","password":"..."}
```

Для нескольких именованных профилей:

```json
{"profiles":{"home":{"url":"socks5://home.example:1080","username":"...","password":"..."}}}
```

Никогда не добавляйте логин и пароль в `config.yaml`, URL прокси, аргументы командной строки, ответы статуса, логи или сообщения об ошибках.

## Работа с Windows-помощником

1. Установите плагин и настройте профиль прокси провайдера.
2. Откройте карточку **Windows-помощник** в поповере плагина.
3. Нажмите **Скачать помощник** (или **Обновить помощник**, если установленная версия устарела) — архив и бинарник проверяются по закреплённым контрольным суммам SHA-256.
4. Нажмите **Включить помощник** и подтвердите запрос UAC.
5. Убедитесь, что статус изменился на активный с пометкой `IPv4/TCP`.

Текущие релизы осознанно не задают `signer_subject` и опираются на проверку закреплённых SHA-256 архива и исполняемого файла до подключения сертификата Authenticode.

Помощник никогда не запускается автоматически при чтении статуса. При потере управляющего соединения статус переходит в `degraded` / `error`, без тихого отключения.

## Маршрутизация и границы поддержки

На уровне **хука плагина** провайдерная часть применяет fail-closed политику:

- плагин отклоняет непроверенные, закрытые или устаревшие объекты `http_client`, а также `fallback_providers` / `fallback_model` внутри `build_client_kwargs_extras()`;
- созданные `httpx`-клиенты используют `trust_env=False` и при недоступности прокси завершаются ошибкой без прямого обхода;
- сбой прокси не отключает плагин и не стирает сохранённые профили.

> **Важно про runtime-гарантию:** строгое runtime fail-closed поведение зависит также от того, пробрасывает ли ядро Hermes исключения из `build_client_kwargs_extras()` и как оно разрешает приоритет `http_client` (`NousResearch/hermes-agent#168736`). До этого upstream-изменения политика уровня плагина и runtime-гарантия разделяются явно; подробности см. в [`docs/verification.md`](docs/verification.md).

Область `hook-covered` охватывает зарегистрированные провайдеры Hermes в режимах `chat_completions` и `codex_responses` (кроме локального `lmstudio` и loopback `base_url`), при этом динамическая обёртка по `api_mode` не приравнивается к `live-request-verified` для каждого внешнего API. Остаются `unsupported/unverified` на уровне провайдерного транспорта:

- провайдеров с отдельным SDK вне `ProviderProfile.build_client_kwargs_extras()`: `anthropic_messages` (`anthropic`, `minimax`, `commandcode-anthropic`) и AWS `bedrock` (`bedrock_converse`) — на Windows их `IPv4/TCP`-трафик может перенаправлять опциональный `hermes-redirect` helper;
- IPv6;
- UDP/QUIC;
- WebSocket;
- трафика OAuth refresh и device-login;
- внешних CLI-процессов и независимых SDK-транспортов;
- произвольных дочерних процессов и сторонних приложений Windows.

Зелёный индикатор проверки подтверждает доступность настроенного прокси, но не доказывает, что абсолютно каждый сетевой запрос идёт через него.

Подробности архитектуры, границ проверки и релизного процесса: [`docs/runtime-model.md`](docs/runtime-model.md), [`docs/verification.md`](docs/verification.md), [`docs/release-checklist.md`](docs/release-checklist.md).

## Сборка помощника

Исходный код помощника расположен в `redirect-helper/`. Бинарники и драйверы WinDivert не коммитятся в репозиторий — они собираются и проверяются в GitHub Actions при публикации тега `v*`.

Локальная проверка на Windows:

```powershell
cd redirect-helper
go test ./...
go vet ./...
go build ./cmd/hermes-redirect
```

После публикации релиза закреплённый манифест обновляется командой:

```bash
python scripts/sync_release_manifest.py path/to/release-manifest.json
```
