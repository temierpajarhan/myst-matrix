# Уровень 6: Ультра-экзотика (из чата AI Studio, ход «ЕЩЕ дальше», 5:43 PM)

Источник: `research/ai-studio-turn6-clean.md`. Кандидаты из ответа модели. Проверяй официальные сайты.

## Что нового
- **Namada MASP + Shielded Set Rewards (namadillo.app)**: награды $NAM (до 10% годовой эмиссии) за держание IBC-активов (USDN, ATOM, OSMO) в общем экранированном пуле. Деньги не блокируются, клейм через ZK-контур. Нужны Keplr и Namada Keychain.
- **Anoma ($XAN, anoma.net)**: интент-бартер без денег-посредников; фаза Galileo; приложения AnomaPay и AnomaSwap; в планах слияние с Namada.
- **Penumbra ($UM)**: полностью слепой стейкинг, приватное голосование, зашифрованный batch-DEX без MEV.
- **GenLayer ($GEN, genlayer.com)**: «судьи-нейросети»; тестнет Clarke; Intelligent Contracts на Python (GenVM) читают веб-страницы; Optimistic Democracy; арбитраж для x402/ERC-8004/A2A.
- **Nillion ($NIL, Ethereum ERC-20)**: слепой компьютер (MPC/FHE/TEE); слой верификации Blacklight; ноды получают $NIL; мин. стейк для своей ноды 70 000 NIL.
- **OriginTrail DKG ($TRAC, origintrail.io)**: граф знаний для ИИ-агентов; стейкинг TRAC или делегирование Core Node; локальная DKG-нода в тестнете Base Sepolia с краном (npm `@origintrail-official/dkg`).
- **Arweave AO ($AO, ao.arweave.dev)**: бридж stETH/DAI; 66.6% эмиссии AO (каждые 5 минут) держателям, 33.3% — держателям AR; всего 21M AO.
- **Autonomys ($AI3, Space Acres)**: PoAS-фермерство на свободном SSD; цена AI3 ~$0.0024 при суточных торгах ~$22K — риск эмиссии.
- **Brave Rewards BAT 3.0/4.0 (brave.com)**: $BAT на личный Solana-кошелёк (Wormhole SPL-BAT) без KYC; нужны Brave 1.81+, Brave Wallet/Phantom и ~$0.50 SOL; Roadmap 4.0 — BravePay, Creator Contribution Protocol, Rewards Card, Mini Games.
- **Auki Network / Posemesh ($AUKI, auki.network)**: пространственный DePIN на Base; ПК/мобильные узлы, Telegram-мини-апп Pinger; ранняя монетизация (~$5.9K выручки в Q4 2026).
- **CUDIS Ring**: кольцо Longevity-to-Earn; токен $CUDIS упал с $0.24 до ~$0.000057 — анти-урок.
- **Karma GAP (gap.karmahq.xyz)**: ончейн-резюме вклада (EAS-аттестации), принят Optimism, Arbitrum, Celo, Octant, Filecoin, Polygon, Scroll, Gitcoin; Karma Skills читают граф доверия.
- **Gitcoin 3.0 → Techne (Beacon & Buoy)**: без токена; локальные деньги и события; следить.
- **Gensyn**: RL Swarm на паузе (ноябрь 2026), BlockAssist/CodeAssist закрыты; токена нет.
- **Prime Intellect**: INTELLECT-4 (284B), INTELLECT-5-mini; токена нет.
- **Nous Research (Psyche на Solana)**: официального токена нет; NOUS на Base — неофициальные копии.

## Инструкции (из ответа)
1. **Namada**: установить Namada Keychain и Keplr (с USDN/ATOM/OSMO) → namadillo.app → Shield Assets → IBC Shield → выбрать актив → клейм $NAM в MASP.
2. **Brave Rewards**: Brave 1.81+ → `brave://rewards` → Connect account → Self-custody (Solana) → подписать создание ATA (~$0.50 SOL) → выплаты SPL-BAT.
3. **Karma GAP**: gap.karmahq.xyz → подключить кошелёк → профиль → вехи и GitHub → публиковать Milestone Update (EAS).
4. **OriginTrail DKG / Nillion / AO**: DKG — стейкинг TRAC или локальная нода в тестнете Base Sepolia; Nillion — ERC-20 на Ethereum, делегирование/нода (70k NIL); AO — бридж stETH/DAI.
5. **Anoma / GenLayer**: тест AnomaPay и AnomaSwap; GenLayer — тестнет Clarke, валидатор с LLM, Intelligent Contract на Python.

## Приоритет для нас
- **Почти бесплатно**: Karma GAP (нужен кошелёк), GenLayer тестнет (нужен ПК/LLM), OriginTrail DKG тестнет (фасетка), Brave Rewards (нужны Brave и ~$0.50 SOL).
- **Нужен капитал**: Namada MASP, Penumbra, Nillion, AO, Arweave, Anoma, Autonomys.
- **Нужно железо**: Autonomys, GenLayer, Auki, Nillion-нода.
- **Пропустить**: CUDIS, Gensyn, Prime Intellect, Nous Research (нет токена/пауза).
- **Мониторинг**: `node wallet/check-balances.mjs`.

## Безопасность
- Только официальные домены, проверять URL.
- Не давать seed/private key. Для новых мини-аппов — burner.
- Токены без внешнего спроса (CUDIS, AI3) — не покупать.
