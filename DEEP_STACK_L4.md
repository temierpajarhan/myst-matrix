# Уровень 4: Предельный фронтир (из чата AI Studio, ход «ЕЩЕ», 5:20 PM)

Источник: `research/ai-studio-turn4-compact.md`. Кандидаты из ответа модели. Проверяй официальные сайты.

## Что нового
- **Olas Pearl (PoAA, olas.network / pearl.you)**: десктоп-приложение для своего ИИ-агента (Safe-кошелёк). Нужны ПК и токены OLAS. Ставка по новым контрактам ~5%, комиссия маркетплейса 15%.
- **Bittensor dTAO**: стейкинг TAO в конкретную ИИ-подсеть; AMM меняет TAO на Alpha-токен. Доход = эмиссия + цена Alpha; риск падения Alpha.
- **Holochain 0.7 + Unyt (unyt.co)**: пост-блокчейновый взаимокредит, локальные цепи, нулевые комиссии, Smart Agreements, песочница `unyt-sandbox-iroh`, тесты Holo Edge Node.
- **MACI / clr.fund**: приватное голосование, нельзя доказать подкуп. GG24 Privacy Round: 35.41 WETH, 7 427 голосов, 93 проекта.
- **Gardens (app.gardens.fund)**: Conviction Voting (вес растёт со временем удержания) + Streaming Proposals. Пулы: Bread Cooperative ($BREAD), GoodDollar (GoodBuilders, Community Moderation, Aligned Commons), GreenSci.
- **Streaming Quadratic Funding (SQF)**: квадратичное финансирование + Allo + Superfluid в реальном времени.
- **Hats Protocol + Sablier/Superfluid**: роли как NFT; пока носишь роль — идёт поток в стейблкоинах; нарушил условия — поток отозван.
- **Glow ($GLW / $GCC)**: солнечный DePIN. >$50M в станциях; 230 000 GLW/неделю (175K фермам, 40K грантам, 10K аудиторам, 5K комитету). Ферма отдаёт 100% выручки в пул стимулов.
- **Privacy Pools (0xbow.io)**: анонимный вывод с ZK-доказательством через ASP; Ethereum/Gnosis; депозит от 0.1 ETH; есть ragequit.
- **Zupass / PODs (zupass.org)**: ZK-билеты и факты присутствия; доступ к фаусетам, локальному ББД, раундам `Zupass -> MACI -> clr.fund`.
- **Провалы**: Kaito Yaps / Cookie Snaps (X отозвал API 15.01.2026), Bio Protocol / VitaDAO / Molecule (роялти держателям ~0).

## Инструкции (из ответа)
1. **Olas Pearl**: pearl.you → скачать → выбрать агента (Polystrat/DeFi) → Safe-кошелёк → стейкинг PoAA (OLAS).
2. **Bittensor dTAO**: кошелёк Bittensor → выбрать подсеть (Chutes, Targon, Hippius и др.) → стейкинг TAO → Alpha-токен → анстейк мгновенный, но есть курсовой риск.
3. **Gardens**: подключить кошелёк в Gnosis или Celo → пул GoodDollar/Bread → Community Covenant → стейк токенов за инициативы; для своего проекта — Streaming Proposal.
4. **MACI / Zupass**: получить ZK-билет в zupass.org → в clr.fund сгенерировать MACI-ключ; при давлении сменить ключ.
5. **Privacy Pools**: 0xbow.io → внести ETH/актив → ASP-скрининг → вывод на чистый адрес.
6. **Glow**: Launchpad для доли наград GLW/USDC или покупка $GCC на аукционах; разработчикам — гранты из 40K GLW/нед.
7. **Hats Protocol**: создать дерево ролей в app.hatsprotocol.xyz → привязать критерии (Human Passport, стейк) → подключить Sablier/Superfluid/Decent.
8. **Unyt**: песочница unyt-sandbox-iroh для локальной валюты; следить за Holo Edge Node.

## Приоритет для нас
- **Требуют капитала/ПК**: Olas Pearl, Bittensor, Glow, Privacy Pools. Не бесплатно.
- **Доступно через кошелёк**: Gardens (нужны $G/$BREAD), Zupass (билеты), MACI (раунды), Hats (роль в DAO).
- **Сначала закрыть базу**: GoodDollar (селфи), Human Passport + ZK-Email (+4 балла), Self/Rarimo (паспорт).
- **Мониторинг**: `node wallet/check-balances.mjs`.

## Безопасность
- Только официальные домены, проверять URL.
- Не давать seed/private key. Для новых мини-аппов — burner.
- Privacy Pools: соблюдать гайдлайны команды (BN254).
- InfoFi-схемы умирают при отзыве API; не строить на них доход.
