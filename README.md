# Крипто-кошелёк, монитор и каталоги ББД

## Что здесь
- `wallet/create-wallet.mjs` — создать новый EVM-кошелёк (адрес + seed).
- `wallet/seed.txt` — **секрет**. Права 600. Никому не показывать. Сделать офлайн-бэкап.
- `wallet/address.json` — публичный адрес.
- `wallet/check-balances.mjs` — балансы: 18 сетей + токен G$ (Celo, Fuse, XDC, Ethereum).
- `wallet/watch-balances.mjs` — фоновый монитор каждые 15 минут, лог `wallet/history.log`.
- `wallet/REPORT.md` — последний отчёт.
- `fork/FORK-MYSTNODES.md` — выжимка для второго чата (ветка MystNodes + infinite goals + продуктивность ноды).
- `loop/` — **Infinite Goals**: постоянный фоновый цикл (LaunchAgent `com.temir.infinite-goals`): `infinite-loop.mjs`, `state.json`, `activity.log`, `queue.json`, `NEXT.md`. Подробно — `loop/README.md`.
- `UBI_CATALOG.md` — базовый каталог UBI-проектов.
- `DEEP_STACK.md` — уровень 2 из чата (DataFi, x402, Self, Human Passport и др.).
- `DEEP_STACK_L3.md` — уровень 3 из чата (ZK-Email, MEV Blocker, BuidlGuidl и др.).
- `DEEP_STACK_L4.md` — уровень 4 из чата (Olas Pearl, Bittensor dTAO, Gardens, Glow и др.).
- `DEEP_STACK_L5.md` — уровень 5 из чата (Cycles, Zama FHE, Aztec, peaq 2.0, Darkbloom, Kleros и др.).
- `DEEP_STACK_L6.md` — уровень 6 из чата (Namada MASP, Anoma, GenLayer, Nillion, OriginTrail, AO, Brave BAT и др.).
- `OPPORTUNITIES.md` — трекер всех пунктов (ID 001–101).
- `STATE.md` — состояние цикла и как продолжить.
- `PROCESS.md` — правила проверки и безопасности.
- `research/` — сохранённые ответы чата AI Studio (turn2, turn3, turn4-compact, turn5-clean, turn6-clean).

## Команды
```bash
node wallet/check-balances.mjs
node wallet/watch-balances.mjs
```

## Важно
- Один EVM-адрес работает в Ethereum, Arbitrum, Optimism, Base, Polygon, BSC, Avalanche, Celo, Fuse, XDC, World Chain, Vana и др.
- Сеть мониторинга: G$ на Celo/Fuse/XDC/Ethereum.
- Фоновый скрипт идёт, пока включён компьютер, и только следит за балансом.
- Любой «бесплатный» клейм проверяем по `PROCESS.md`. Никому не отдаём seed.
