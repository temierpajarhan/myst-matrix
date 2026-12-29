# Infinite Goals — фоновый цикл активности

Цикл не останавливается. Его держит LaunchAgent `com.temir.infinite-goals`
(`~/Library/LaunchAgents/com.temir.infinite-goals.plist`, `KeepAlive` + `RunAtLoad`).
Он запускает `loop/infinite-loop.mjs` (Node) при входе в систему и перезапускает при сбое.

## Что делает каждый тик (5 минут)
1. MystNodes: процесс `myst --userspace` и Node UI `http://127.0.0.1:4449/`.
2. Grass: Chrome запущен, расширение Grass Lite Node хранит аккаунт `3NySiGOQ…`, `api.grass.io` доступен.
3. Балансы (раз в 30 минут): `wallet/check-balances.mjs` (18 сетей + G$).
4. Пишет техническое состояние в `loop/state.json`, очередь шагов в `loop/NEXT.md`.
5. Важные события и периодический heartbeat — в `loop/activity.log`.

## Файлы
- `loop/state.json` — текущее состояние активности: tick, время, проверки, события.
- `loop/activity.log` — журнал событий.
- `loop/queue.json` — очередь шагов (agent / auto). Статус `done` убирает пункт из `NEXT.md`.
- `loop/NEXT.md` — что делать дальше (обновляется автоматически).

## Управление
```bash
launchctl print gui/$(id -u)/com.temir.infinite-goals   # статус
launchctl kickstart -k gui/$(id -u)/com.temir.infinite-goals  # перезапуск
launchctl bootout gui/$(id -u)/com.temir.infinite-goals  # остановить (не рекомендуется)
node loop/infinite-loop.mjs                               # запуск вручную
```

Скрипт не завершается сам. Шаги в браузере (AI Studio `ЕЩЕ дальше`, привязка кошелька Grass)
выполняет агент при ходе; очередь этих шагов — в `loop/NEXT.md`.
