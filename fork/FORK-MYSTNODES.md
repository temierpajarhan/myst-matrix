# Ветка форка: MystNodes + Infinite Goals + продуктивность ноды

Срез на 26.12.2026. Этот файл — самостоятельная выжимка для **второго (отдельного) чата**.
Второй чат ведёт только тему MystNodes, infinite goals и добычи крипты через ноду.
Основной чат продолжает основной протокол (`GOAL.md`): AI Studio `ЕЩЕ дальше`, Grass, PaidSay, Bountura, балансы.

---

## Стартовое сообщение для второго чата (можно вставить целиком)

> Продолжаем ветку MystNodes. Контекст — в приложенном файле `FORK-MYSTNODES.md` (или в папке `fork/`).
> Цель ветки: довести ноду MystNodes (Mac-приложение + Chrome-расширение) до реальной выплаты MYST на кошелёк `0xDA2264cb02D72Bc1b40DC761f5EAd72BA6F095D5`.
> Основная проверка: Online 24/7, рост Claimable, проверка выплаты при 5 MYST, Rewards-поинты (нода Online ≥14ч/день и ≥100 MYST на кошельке), правильный settlement-кошелёк.
> Работай по протоколу `GOAL.md`: делай сам всё, что доступно (проверки, Node UI, my.mystnodes.com, логи, перезапуск), без разрешения на безопасные шаги. Не показывать seed/private key. Отчёт — коротко по-русски.

---

## 1. Цель и границы

**Цель ветки:** фактическая выплата MYST на кошелёк `0xDA2264cb02D72Bc1b40DC761f5EAd72BA6F095D5` через ноду MystNodes и максимизация продуктивности ноды (время Online, поинты Rewards, рост Claimable).

**В ветке:**
- нода на Mac (`MystNodes Launcher.app`, процесс `myst`, Node UI `127.0.0.1:4449`);
- браузерная часть: my.mystnodes.com, Node UI в Chrome, Chrome-расширение MystNodes, Rabby для Rewards;
- infinite goals: фоновый цикл (`loop/`), который держит проверки и очередь;
- выплаты, кошелёк получения, комиссия, лимит 5 MYST, Rewards Pool.

**Не в ветке (остаётся в основном чате):**
- AI Studio `ЕЩЕ дальше`, Уровни 8+ (`research/`), новые ID в `OPPORTUNITIES.md`;
- Grass (Solana, wallet maintenance, Tier II);
- PaidSay, Bountura, GoodDollar, Human Passport, Covenant;
- общий учёт балансов 18 сетей + G$.

**Общий контекст (обоснование стратегии, из `GOAL.md`):**
- Главное правило: реально получать крипту, а не только отчитываться. Выбирать самые доступные, быстрые и выгодные варианты; делать всё самому, что не требует личного участия пользователя (селфи, паспорт, OAuth с личными данными, капитал, подпись в его кошельке); не спрашивать разрешения на безопасные шаги; доводить до конца; искать обходные пути.
- Безопасность: `wallet/seed.txt` (600) никогда не показывать и не пересылать; только официальные сайты; не платить «за вывод»; не подписывать непонятные транзакции.
- Ответы пользователю — коротко, по-русски.

---

## 2. Что уже стоит на Mac

| Что | Где / как |
|---|---|
| Приложение | `/Applications/MystNodes Launcher.app` (официальный `MystNodesLauncher.dmg`, GitHub `mysteriumnetwork/myst-launcher-release`), автозапуск включён при онбординге |
| Процесс ноды | `./myst --userspace --launcher.ver=2.2.7/macos --config-dir=~/.mysterium-node --data-dir=~/.mysterium-node --log-dir=~/.mysterium-node/ ...` (на 26.12 11:43 — PID 990; ранее 4682, launcher может перезапускать) |
| Данные | `~/.mysterium-node/`: `config-mainnet.toml`, `keystore/`, `mainnet/`, `mysterium-node.log`, `nodeui/`, `nodeui-pass` — **секреты не печатать** |
| Версия / identity | v1.43.8, identity `0x6b26f9ed814d678f00cb4d62155978e04c538820`, **Online**, Residential, Ukraine |
| Node UI | `http://127.0.0.1:4449` (HTTP 200). Вход: «Sign in with Mystnodes» → SSO → Confirm. Слушает только localhost и LAN 192.168.0.100, наружу не проброшен |
| Логи | `~/.mysterium-node/mysterium-node.log` (+ gz-архивы) |
| Фоновый цикл | LaunchAgent `com.temir.infinite-goals` (`~/Library/LaunchAgents/com.temir.infinite-goals.plist`, KeepAlive + RunAtLoad) → `loop/infinite-loop.mjs` (Node 22, `/Users/temierpajarh/.local/bin/node`) |

---

## 3. Что в браузере (Chrome, профиль Default, `keyofdragon7@gmail.com`)

| Что | Детали |
|---|---|
| Аккаунт Node operator | `my.mystnodes.com` через Google `keyofdragon7@gmail.com`; в профиле 65 старых нод из 2023 (все Offline) и предупреждение MystNodes Security Incident — не мешают, не трогать |
| Мои ноды | My Nodes → нода `0x6b26f9ed…8820`: **Online**, Residential, Ukraine |
| Кошелёк выплат | `my.mystnodes.com → Settings → Wallet Address`: сменён на `0xDA2264cb02D72Bc1b40DC761f5EAd72BA6F095D5` («Wallet address updated»). Был старый `0x1432…0413` |
| Node UI | `127.0.0.1:4449`: Settings → Settlement wallet сменён со старого `0x003b16A5…279C` на `0xDA22…95D5` («Wallet address was successfully set»); вкладка вывода: Claimable сейчас <0.0001 MYST |
| Rewards | Кошелёк `0xDA22…95D5` подключён через Rabby (подпись владения, «Connected!»). Your Points **0**, Rewards Pool **15 000 MYST**. Условия поинтов: ноды **Online ≥14 ч/день** и **≥100 MYST** на кошельке |
| Chrome-расширение MystNodes | `bophmpopmkgknefplpjgghilchcdkodc`, попап: **Online**, All time **~0.09694 MYST** |
| Rabby Wallet | `acmacodkjbdgmoleebolmdjonilkdbch`, кошелёк `0xDA…95D5` импортирован, пароль `wallet/rabby-password.txt` (600) |

---

## 4. Экономика и правила выплат (как обосновано)

- Выплаты в **MYST на Polygon**. Авто-выплата при достижении **5 MYST**; вручную — из Node UI.
- Комиссия сети **20%** + газ Polygon.
- Rewards-поинты начисляются при Online ≥14 ч/день и ≥100 MYST на кошельке; Rewards Pool 15 000 MYST.
- Расширение Chrome — лёгкая нода (даёт небольшой доход, ~0.097 MYST всего); полная нода на Mac — основной источник.
- Кошелёк `0xDA22…95D5` — тот же, что в основном проекте; баланс всех сетей сейчас 0.0.

---

## 5. Кошелёк и секреты (не печатать)

- Адрес: `0xDA2264cb02D72Bc1b40DC761f5EAd72BA6F095D5` (публичный).
- `wallet/seed.txt` (600) — секрет, не показывать/не пересылать.
- `~/.mysterium-node/nodeui-pass`, `keystore/`, `config-mainnet.toml` — не печатать.
- `wallet/rabby-password.txt` (600) — не печатать.
- MetaMask пользователя не трогать и не сбрасывать.

---

## 6. Процедуры ветки

### 6.1 Проверка, что нода жива (Mac)
```bash
pgrep -fl "myst --userspace"          # процесс
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:4449/   # ждём 200
tail -30 ~/.mysterium-node/mysterium-node.log
```

### 6.2 Проверка в браузере
1. `my.mystnodes.com` → My Nodes: статус Online, uptime.
2. `http://127.0.0.1:4449` → Dashboard: статус, трафик, сессии; Payouts/Claimable.
3. Проверить, что в Settings (сайт) и в Node UI стоит `0xDA22…95D5`.
4. Расширение MystNodes: попап Online.
5. Rewards: Connected, Your Points.

### 6.3 Выплата
- Ждать 5 MYST (авто), затем проверить поступление MYST на `0xDA22…95D5` в Polygon (балансы: `node wallet/check-balances.mjs` или PolygonScan).
- Если Claimable ≥ 5 MYST, а авто-выплаты нет — запросить вывод из Node UI (учесть комиссию 20% + газ).
- Проверить, что газ Polygon есть (сейчас 0 — при необходимости решить, но не платить «за вывод»).

### 6.4 Перезапуск / починка
- Запустить `/Applications/MystNodes Launcher.app`; при необходимости `launchctl`/повторный логин в Node UI.
- Если процесс упал: проверить лог, поднять launcher.
- Фоновый цикл сам ловит падение (проверка каждые 5 минут).

### 6.5 Infinite goals (общий механизм)
- `loop/infinite-loop.mjs` — тик 5 минут, балансы раз в 30 минут; пишет `loop/state.json`, `loop/activity.log`, `loop/NEXT.md`.
- `loop/queue.json` — очередь; `loop/NEXT.md` — что делать дальше.
- Управление:
  ```bash
  launchctl print gui/$(id -u)/com.temir.infinite-goals
  launchctl kickstart -k gui/$(id -u)/com.temir.infinite-goals
  node loop/infinite-loop.mjs
  ```

---

## 7. Чек-лист «основополагающей проверки» ноды

- [ ] Процесс `myst --userspace` жив (PID меняется — это норма, launcher перезапускает).
- [ ] Node UI `127.0.0.1:4449` отвечает 200.
- [ ] my.mystnodes.com: нода Online, Residential, Ukraine.
- [ ] Адрес выплат совпадает везде: сайт = Node UI = `0xDA22…95D5`.
- [ ] Claimable растёт (замер 1–2 раза в сутки).
- [ ] Rewards: Connected, Your Points, условия 14ч/день и 100 MYST.
- [ ] Расширение Online.
- [ ] При 5 MYST — выплата и поступление в Polygon.
- [ ] Время Online ≥14 ч/день (цель 24/7).

---

## 8. Известные ограничения / риски

- Claimable <0.0001 MYST, до 5 MYST далеко — доход зависит от спроса на трафик.
- Rewards-поинты = 0: нужны Online ≥14ч/день и ≥100 MYST на кошельке.
- Кошелёк выплат меняли в двух местах; старая запись в My Nodes может показывать старый адрес — перепроверять.
- Нулевой баланс Polygon = нет газа; но выплата идёт с комиссией сети 20%.
- Порт 4449 не пробрасывать наружу.
- Security Incident в профиле — не переходить по подозрительным ссылкам, только официальный `mystnodes.com`.
- Сессия агента конечна; браузерные шаги (Node UI, сайт) делает агент при ходе, фоновый цикл держит проверки и очередь.

---

## 9. Ссылки на файлы проекта

- `GOAL.md` — цель и протокол; `STATE.md` п.11 — MystNodes; `PROGRESS.md` → «MystNodes — 25.12.2026».
- `OPPORTUNITIES.md` ID 103 — MystNodes (doing).
- `loop/README.md`, `loop/state.json`, `loop/queue.json`, `loop/NEXT.md`.
- `wallet/check-balances.mjs`, `wallet/balances.json`, `wallet/history.log`.
- Официальное: https://mystnodes.com , https://my.mystnodes.com , документация Mysterium Network.
