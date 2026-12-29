# Трекер возможностей

Сюда записываем каждый пункт из списков (AI Studio, мои находки, твои находки).
Один пункт = одна строка. Ничего не выполняем, пока пункт не проверен по `PROCESS.md`.
Подробный разбор — в `UBI_CATALOG.md` и `DEEP_STACK.md`.

## Статусы
- `new` — только найден
- `check` — проверяем легальность и условия
- `todo` — можно делать
- `doing` — в работе
- `claimed` — награда получена
- `paid` — средства реально на кошельке (подтверждено скриптом)
- `skip` — отказ (скам, платно, нет выгоды, пауза)

## Базовый уровень (ход 1) и глубокий стек (ход «ЕЩЕ», 5:06 PM)

| ID | Название | Тип | Сеть | Что нужно | Ссылка | Риск | Статус | Результат |
|---|---|---|---|---|---|---|---|---|
| 001 | GoodDollar (G$) | UBI claim | Celo, Fuse, XDC | селфи-верификация; газ даётся | https://wallet.gooddollar.org | средний | check | — |
| 002 | AXO (World Chain) | UBI claim | World Chain | World ID | https://www.cryptoubi.org/projects/axo-axolocoin | средний | new | — |
| 003 | ANKH Cash | UBI (L1) | ANKH | биометрия | https://ankh.cash | высокий | new | — |
| 004 | Dotare | UBI waitlist | Cardano | email | https://app.dotare.io | высокий | new | — |
| 005 | Proof of Humanity | личность/UBI | Ethereum, Base Sepolia | видео, депозит, поручитель | https://proofofhumanity.id | средний | check | — |
| 006 | impactMarket | UBI (пионер) | — | урок: без доходности не выжил | https://impactmarket.com | высокий | skip | не выжил |
| 007 | Circles UBI v2 | UBI-валюта | Gnosis | Web of Trust, кошелёк Metri | https://aboutcircles.com | высокий | check | — |
| 008 | Binance Academy Learn & Earn | learn-to-earn | BSC/др. | аккаунт Binance, KYC | https://academy.binance.com/en | средний | new | — |
| 009 | CoinMarketCap Learn & Earn | learn-to-earn | разные | аккаунт CMC | https://coinmarketcap.com/earn/ | средний | new | — |
| 010 | Layer3 | квесты/обучение | EVM | кошелёк | https://app.layer3.xyz/learn | низкий | new | — |
| 011 | Zealy | квесты | EVM | кошелёк, аккаунт | https://zealy.io/earn | низкий | new | — |
| 012 | Galxe | квесты | EVM | кошелёк | https://galxe.com/ | низкий | new | — |
| 013 | World ID Grants | гранты | — | только разработчики | https://world.org/grants | низкий | skip | не UBI для физлица |
| 014 | Gitcoin Grants | гранты | — | нет раундов с GG24 | https://gitcoin.co | — | skip | пауза |
| 015 | Optimism Retro Funding | гранты | Optimism | пауза до ~2027 | https://community.optimism.io | — | skip | пауза |
| 016 | Vana DataDAOs (VRC-20) | доход за данные | Vana Mainnet | кошелёк, газ $VANA, архивы данных | https://datahub.vana.com | средний | new | — |
| 017 | Sahara AI | разметка/верификация данных | Sahara | работа, кошелёк | https://saharaai.com | средний | new | — |
| 018 | Morpheus ($MOR) | yield-for-compute | Ethereum/Base/Arbitrum | капитал stETH/Aave | https://mor.org | высокий | skip | нужен капитал |
| 019 | x402 + ERC-8004 | монетизация сайта/API | Base, OP Mainnet | свой сайт/API, Cloudflare Gateway | https://x402.org | средний | new | — |
| 020 | Geo Web (Harberger Tax) | налог на собственность | Ethereum/Superfluid | капитал, 10% годовых ETHx | https://geoweb.app | высокий | skip | нужен капитал |
| 021 | Revnets (Juicebox V4/V5) | автономные казны | EVM | капитал, экспериментально | https://revnet.app | высокий | skip | эксперимент |
| 022 | Drips Network + Drips Wave | стрим-доход за код | Ethereum, Stellar | GitHub, open-source задачи, KYC | https://drips.network | низкий | new | — |
| 023 | Protocol Guild | стриминг-эндоумент | Ethereum | только core dev Ethereum | https://protocolguild.org | — | skip | не для всех |
| 024 | Grassroots Economics (Commitment Pooling) | взаимокредит | Celo | локальное сообщество | https://sarafu.network | средний | skip | нужно сообщество |
| 025 | GainForest + Hypercerts | Conservation Income | ATProto/certs | проект по природе | https://certified.app | средний | skip | нужна деятельность |
| 026 | Giveth GIVbacks / q/acc | возврат доната | Ethereum, Polygon zkEVM, Scroll | донат, ZK-KYC Privado ID | https://giveth.io | средний | new | — |
| 027 | PoolTogether V5 + World Chain 5x | no-loss лотерея | Optimism, Base, World Chain | депозит USDC/WETH; World ID | https://cabana.fi | средний | new | — |
| 028 | Farcaster / DEGEN | соц-типпинг/кураторство | Base | аккаунт Farcaster, активность | https://farcaster.xyz | средний | new | — |
| 029 | Self Protocol | NFC-паспорт ZK | Celo | загранпаспорт с чипом, NFC | https://self.xyz | средний | new | — |
| 030 | BrightID + Aura | соц-граф | — | видео-встречи | https://brightid.org | средний | new | — |
| 031 | Idena ($IDNA) | тест на человечность | Idena | ПК, синхронные FLIP-раунды | https://idena.io | средний | new | — |
| 032 | Human Passport | анти-сибил агрегатор | EVM | >20 баллов | https://passport.human.tech | средний | doing | 25.12: кошелёк 0xDA22…5D5 подключён (Rabby), штамп Google пройден; Score 0.5 из 20 |
| 033 | Superfluid | стриминг | Celo, Base | нужен поток | https://app.superfluid.finance | низкий | new | — |
| 034 | Jumper / LI.FI / Bungee / CoW Swap | кросс-чейн обмен | EVM | баланс для обмена | https://jumper.exchange | низкий | new | — |
| 035 | Glo Dollar ($USDGLO) | impact yield | EVM | держать USDGLO (капитал) | https://glodollar.org | низкий | new | — |
| 036 | Bread Cooperative ($BREAD) | solidarity fund | Gnosis | внести xDAI (капитал) | https://fund.bread.coop | средний | new | — |
| 037 | Octant v2 (ERC-4626) | эндоумент | Ethereum | 100 GLM или капитал; тело возвратно | https://octant.app | средний | new | — |
| 038 | MEV Blocker RPC | MEV-кэшбэк | Ethereum | RPC https://rpc.mevblocker.io; обмены | https://mevblocker.io | низкий | new | — |
| 039 | CoW Swap | пакетные аукционы | Ethereum, Gnosis, Arbitrum, Base | обмены | https://swap.cow.fi | низкий | new | — |
| 040 | ZK-Email (Human Passport) | +4 балла без газа | Gmail (OAuth) | почта Gmail | https://passport.human.tech | низкий | skip | 25.12: временно убран из Human Passport (официальная справка); вместо него штамп Google +0.5 |
| 041 | Rarimo App | NFC-паспорт ZK | mobile | паспорт с NFC | https://rarimo.com | средний | new | — |
| 042 | zkTLS (TLSNotary, Reclaim, Credifi) | ZK-доказательства HTTPS | разные | браузер/сессия | https://reclaimprotocol.org | средний | new | — |
| 043 | Union Finance | беззалоговый кредит | Optimism, Arbitrum, Base | поручители USDC/DAI | https://union.finance | средний | new | — |
| 044 | Credit by Divine (World ID) | микрокредит до $1000 | World Chain/EVM | World ID Orb; автосписание | https://world.org | высокий | new | — |
| 045 | Deep Funding | гранты open-source | deepfunding.org | вклад в зависимости | https://deepfunding.org | средний | new | — |
| 046 | Butter / MetaDAO / futarchy.fi / Seer | рынки предсказаний | EVM, Solana | капитал, аналитика | https://futarchy.fi | высокий | skip | нужен капитал |
| 047 | BuidlGuidl / SpeedRunEthereum | потоки за билды | Ethereum | Solidity/TS, work logs | https://buidlguidl.com | низкий | new | — |
| 048 | MiniPay + GoodDollar | мобильный клейм G$ | Celo L2 | приложение MiniPay, телефон | — | средний | new | — |
| 049 | Esusu (ROSCA) | сберегательные круги | Celo | сообщество, взносы | https://esusuafrica.com | средний | new | — |
| 050 | Silencio ($SLC) | звуковой DePIN | Peaq/EVM | смартфон, замеры шума | https://silencioai.com | средний | new | — |
| 051 | Marshall Islands USDM1 | гос. крипто-ББД | Stellar | только граждане | — | — | skip | не для нас |
| 052 | Future First (Coinbase/GiveDirectly) | пилот | — | завершён (2025–2026) | — | — | skip | пилот закрыт |
| 053 | Zora Content Coins | монетизация постов | Base | — | https://zora.co | высокий | skip | токен -95%, программа закрыта |
| 054 | NATIX Drive& | DePIN-камера | — | — | — | — | skip | выплаты закрыты 01.07.2026 |
| 055 | Gitcoin 3.0 / Techne | гранты | — | следить за раундами | https://gitcoin.co | — | new | мониторить |
| 056 | ZKP2P | фиат-выход через ZK-Email | EVM | ZK-Email, продавец | https://zkp2p.xyz | средний | new | — |
| 057 | Olas Pearl (PoAA) | агентный доход | ПК + OLAS | ПК (Win/macOS/Linux), токены OLAS; ставка ~5% | https://pearl.you | средний | new | — |
| 058 | Bittensor dTAO | стейкинг в ИИ-подсети | Bittensor (TAO) | капитал TAO; риск Alpha-токена | https://bittensor.ai | высокий | new | — |
| 059 | Gardens (Conviction Voting) | потоковые гранты | Gnosis, Celo | токены $G/$BREAD, участие в пулах | https://app.gardens.fund | средний | new | — |
| 060 | Hats Protocol + Sablier/Superfluid | ролевой доход | EVM | роль в DAO/кооперативе | https://app.hatsprotocol.xyz | средний | new | — |
| 061 | Glow ($GLW / $GCC) | энергетический DePIN | Solana/др. | краудфандинг ферм или гранты | https://glow.org | средний | new | — |
| 062 | Privacy Pools (0xbow) | приватный вывод | Ethereum, Gnosis | депозит от 0.1 ETH; ASP-скрининг | https://0xbow.io | средний | check | — |
| 063 | Zupass / PODs | ZK-билеты и доступ | — | билеты мероприятий | https://zupass.org | низкий | new | — |
| 064 | MACI / clr.fund | приватное голосование | — | участие в приватных раундах | https://clr.fund | низкий | new | — |
| 065 | Unyt / Holochain | пост-блокчейн взаимокредит | Holochain | песочница/нода, тесты | https://unyt.co | средний | new | — |
| 066 | Kaito Yaps / Cookie Snaps | InfoFi / post-to-earn | — | X отозвал API 15.01.2026 | — | высокий | skip | закрыто |
| 067 | Bio Protocol / VitaDAO / Molecule | DeSci роялти | — | выплаты держателям ~0 | — | высокий | skip | роялти ~0 |
| 068 | Cycles Protocol (Cycles Pay / Prime) | клиринг долгов + ранние поинты | Arc (Circle L1) | вход email/Google/Apple; миссии с реальными USDC; фидбек бесплатен | https://pay.cycles.money | средний | check | токен не обещан |
| 069 | Holochain 0.7 / Unyt (HoloFuel) | взаимокредит | Holochain | своп HOT→HoloFuel с 01.11.2026; песочница/нода | https://unyt.co | средний | new | — |
| 070 | Zama Confidential Vaults (cUSDC/cZAMA, ERC-7984) | FHE-доход | Ethereum | капитал USDC; кошелёк с историей (пустые блокируются); клейм cZAMA через Merkl | https://app.zama.org | средний | new | — |
| 071 | Aztec Network ($AZTEC, GSE, PQ zkVM) | стейкинг/приватность | Ethereum (Aztec) | капитал $AZTEC; APR ~20.5–26.5%; вывод ~9.6 дней; демо Post-Quantum zkVM | https://aztec.network | высокий | new | — |
| 072 | Privacy Pools v2 (0xbow + Kohaku) | приватный вывод + Aave-доход | 7 сетей (ETH, Arb, Base, OP, BNB, Robinhood, Citrea) | депозит; ASP-скрининг; следить за BN254 | https://0xbow.io | средний | new | — |
| 073 | Virtuals Protocol ACP v2.0 / Revenue Network | агентная экономика | Base, Ethereum, Solana, Robinhood, Arc | токены/агент; до $1M/мес лучшим агентам; комиссия 5% | https://virtuals.io | высокий | new | — |
| 074 | peaq Economics 2.0 / peaqOS | роботы и устройства | peaq, Solana | устройство/робот, $PEAQ; >2.54M машин; 50% залога сжигается | https://peaq.xyz | высокий | new | — |
| 075 | EigenCloud Darkbloom (ELIP-21) | приватные ИИ-вычисления | EigenCloud | простаивающий ПК/сервер; бета с 17.12.2026; EIGEN 0% инфляции с 01.02.2027 | https://eigencloud.xyz | средний | new | — |
| 076 | Berachain PoL Next ($sWBERA) | стейкинг | Berachain | капитал BERA; единый стейкинг-актив sWBERA | https://berachain.com | высокий | new | — |
| 077 | Nym + Edge Wallet + NymVPN | приватность/микснет | Nyx (Cosmos) | кошелёк Edge; оплата NYM даёт −85% на VPN; стейкинг NYM | https://nym.com | средний | new | — |
| 078 | HOPR v10 / Gnosis VPN | релейные ноды | Gnosis Chain | запуск ноды, трафик; грант GnosisDAO $4.8M + 500 GNO | https://hoprnet.org | средний | new | — |
| 079 | Anyone (луковая сеть поверх Tor) | релейные ноды | Tor 0.4.9 + PQ TLS | нода/трафик; ноябрь 2026 | https://anyone.io | средний | new | — |
| 080 | Kleros Scout Incentives | кураторство тегов | 15 сетей (Gnosis и др.) | 3 пула по 100k PNK/мес; залог 30–50 xDai + газ; до 500 PNK за тег | https://scout-app.kleros.io | средний | check | нужен газ xDai |
| 081 | Kleros Agentic Commerce Court | суд ИИ-споров | Kleros (Ethereum) | стейк PNK; комиссии в ETH + PNK; голосовать по доказательствам | https://court.kleros.io | средний | new | — |
| 082 | Gardens v2 + Flow State (GoodBuilders S3) | потоковые гранты | Celo, Gnosis | пулы GoodDollar/Bread; Covenant; Conviction Voting / Streaming Proposal | https://app.gardens.fund | средний | new | — |
| 083 | Edge City (Inflection Grants / Fellowship) | физические гранты | Edge City | до 25 лет; $2 000 или полная оплата месяца; окна подачи | https://edgecity.live | низкий | new | — |
| 084 | EIP-7702 + Openfort + Zama (ERC-4337) | газ-спонсорство | EVM | смарт-аккаунт без смены адреса; спонсорские paymasters | https://openfort.io | средний | new | — |
| 085 | ZKPassport | ZK-подтверждение возраста | Aztec, EU eIDAS 2.0 | паспорт/документ; >$60M транзакций | https://zkpassport.id | средний | new | — |
| 086 | Namada MASP + Shielded Set Rewards | доход за приватность | Namada (Cosmos) | IBC-активы (USDN/ATOM/OSMO) на Keplr + Namada Keychain; до 10% эмиссии NAM | https://namadillo.app | средний | new | — |
| 087 | Anoma ($XAN, интент-бартер) | интент-обмен | Anoma (фаза Galileo) | тест AnomaPay / AnomaSwap; кошелёк | https://anoma.net | средний | new | — |
| 088 | Penumbra ($UM) | слепой стейкинг и DEX | Penumbra (Cosmos) | капитал UM; приватный стейкинг, голосование, batch-DEX | https://penumbra.zone | высокий | new | — |
| 089 | GenLayer ($GEN, Optimistic Democracy) | ИИ-суд и валидаторы | zkSync Elastic Chain (тестнет Clarke) | нода с LLM/API; тест Intelligent Contracts на Python | https://genlayer.com | средний | new | — |
| 090 | Nillion ($NIL, Blacklight) | слепые вычисления | Ethereum (ERC-20) | делегирование NIL или нода (мин. 70 000 NIL) | https://nillion.com | высокий | new | — |
| 091 | OriginTrail DKG ($TRAC, NeuroWeb) | граф знаний | NeuroWeb, Gnosis, Base | стейкинг TRAC или локальная DKG-нода; тестнет Base Sepolia с краном | https://origintrail.io | средний | new | — |
| 092 | Arweave AO ($AO) | майнинг суперкомпьютера | Arweave / AO | бридж stETH/DAI; 66.6% эмиссии AO держателям | https://ao.arweave.dev | высокий | new | — |
| 093 | Autonomys ($AI3, Space Acres) | PoAS-фермерство | Autonomys | свободный SSD, приложение Space Acres; цена AI3 ~$0.0024, риск эмиссии | https://autonomys.xyz | высокий | new | — |
| 094 | Brave Rewards BAT (self-custody Solana) | внимание → BAT | Solana | Brave 1.81+, Brave Wallet/Phantom, ~$0.50 SOL; без KYC | https://brave.com | низкий | new | — |
| 095 | Auki Network / Posemesh ($AUKI) | пространственный DePIN | Base | ПК/мобильный узел, Telegram Pinger; ранняя монетизация | https://auki.network | средний | new | — |
| 096 | CUDIS Ring (Longevity-to-Earn) | здоровье-майнинг | Solana | кольцо; токен CUDIS рухнул до ~$0.000057 | https://cudis.xyz | высокий | skip | анти-урок |
| 097 | Karma GAP (EAS-резюме вклада) | репутация для грантов | Optimism, Arbitrum, Celo, Octant и др. | профиль, вехи, GitHub; повышает шансы на RPGF | https://gap.karmahq.xyz | низкий | new | — |
| 098 | Techne (Beacon & Buoy) | локальные деньги и события | — | без токена; следить | — | — | new | мониторить |
| 099 | Gensyn | децентрализованное обучение | — | RL Swarm на паузе, BlockAssist/CodeAssist закрыты; токена нет | https://gensyn.ai | высокий | skip | пауза |
| 100 | Prime Intellect (INTELLECT-4/5) | обучение ИИ | — | токена нет; корпоративная платформа | https://primeintellect.ai | — | skip | токена нет |
| 101 | Nous Research (Psyche) | обучение ИИ | Solana | токена нет; NOUS на Base — неофициальные копии | https://nousresearch.com | высокий | skip | токена нет |
| 102 | HUMN Season 2 / The Covenant (manifest.human.tech) | поинты за подпись | EVM, WaaP | Human Passport Score > 20, WaaP; 1 000 HUMN Points + NFT | https://manifest.human.tech | средний | doing | 25.12: Covenant подписан (Tamir), кошелёк 0xDA22…5D5; HUMN Points 0 — нужен Score 20 (сейчас 0.525); $HUMN не запущен |
| 103 | MystNodes (Mysterium) | DePIN-трафик | Polygon | нода/приложение, расширение Chrome; авто-выплата при 5 MYST, комиссия сети 20% | https://mystnodes.com | средний | doing | 25.12: аккаунт (Google keyofdragon7@gmail.com), Launcher + нода v1.43.8 Online (id 0x6b26f9ed…8820, residential UA), расширение Chrome Online; кошелёк выплат сменён на 0xDA22…95D5 в my.mystnodes.com (Settings) и Node UI; Rewards-кошелёк подключён (0xDA22…95D5), поинты 0; Claimable <0.0001 MYST, авто-выплата при 5 MYST; 26.12: первая реальная выплата 0.13715 MYST на 0xDA22…95D5 подтверждена в Polygon (tx 0x5612e9e1…f0863), beneficiary в ноде = 0xDA22…95D5, нода Online, Rewards 0 поинтов (нужно ≥100 MYST) |
| 104 | Grass | DePIN-трафик | Solana | расширение/приложение, аккаунт, Solana-кошелёк; выплаты поинтами/сезонами | https://grass.io | средний | doing | 26.12: аккаунт keyofdragon7@gmail.com, расширение Grass Lite Node v8.1.7 привязано к аккаунту (id 3NySiGOQ…), Dashboard Connected, Epoch 7 Uptime Points 1.1042 (23 мин), Tier I Iron 0.30%; Wallet на техобслуживании — Solana-кошелёк не привязан; выплаты по эпохам |
| 105 | PaidSay | опросы за крипту | — | регистрация, без KYC на старте; выплата в крипте после одобрения | https://paidsay.com | средний | check | 25.12: найдено, не проверено; вопросы — личные ответы пользователя, не заполнять за него |
| 106 | Bountura | задания за USDC | Solana / Robinhood | регистрация; вывод от $10 в USDC (Solana) или USDG | https://bountura.com | средний | check | 25.12: найдено, не проверено |
| 107 | Numerai (Atomic Staking v3) / Allora ($ALLO) | прогнозы ИИ за долю | Ethereum, Allora | стейк NMR/USDC или $ALLO; навыки ML | https://numer.ai | высокий | skip | нужен стейк и ML-навыки |
| 108 | Ethos Network ($WHUF) | репутация со стейком | Base | стейк ETH/$WHUF; кампания кураторов только с рейтингом 1300+ | https://ethos.network | высокий | skip | нужен капитал и рейтинг |
| 109 | Talent Protocol Builder Score | скоринг строителя | Base, Celo | локальный расчёт без регистрации по GitHub/ончейн/EAS; балл 100+ → гранты Builder Rewards | https://talentprotocol.com | низкий | check | 25.12: из Уровня 7; бесплатно, но прямых выплат нет |
| 110 | ResearchHub ($RSC) | рецензии за токены | ResearchHub | научная экспертиза; 150 RSC за рецензию, до 2 лучших на заявку, проверка 10 дней | https://researchhub.com | средний | check | 25.12: из Уровня 7; нужна квалификация |
| 111 | Opera CELO Rewards | браузинг → CELO | Celo (MiniPay) | Android, Opera/Opera Mini/Opera News, поддерживаемые страны; 0.6148 CELO по понедельникам | https://www.opera.com | низкий | check | 25.12: из Уровня 7; нужен Android/поддерживаемая страна |
| 112 | The DATA Foundation ($DATA) / Walrus / Irys | рынок данных для ИИ | Sui, др. | данные/контрибуции; токен $DATA (IP → DATA 1:1) | https://walrus.xyz | высокий | new | 25.12: из Уровня 7; не проверено |
| 113 | GEODNET / WeatherXM / Daylight / Nosana | DePIN с железом/GPU | разные | станция, GPU или устройство; массовые выплаты за "включённый прибор" закрываются | https://geodnet.com | высокий | skip | нужно железо/капитал |

## Правила проверки перед действием
1. Официальный источник: сайт проекта, официальный X/Discord, документация. Ссылку из чата перепроверяем.
2. Нет требования прислать seed-фразу или приватный ключ. Никогда.
3. Нет требования «заплатить, чтобы получить бесплатное».
4. Не подписываем непонятные транзакции и безлимитные approvals.
5. Для рискованных клеймов используем отдельный «burner»-кошелёк, а не основной.

## Типы возможностей
- UBI claim (ежедневный базовый доход)
- testnet (тестовые сети, награды за активность)
- learn-to-earn (обучение за награду)
- quests / Galxe / Zealy (задания)
- retrodrop (награда за раннюю активность, без гарантии)
- DePIN (сдача трафика/GPU/сенсоров)
- DataFi (монетизация данных)
- identity (Self, Human Passport, BrightID, Idena)
- yield/endowment (нужен капитал)
- MEV/rebate (возврат скрытых комиссий)
- credit (беззалоговый кредит)
- social/Dev grants (BuidlGuidl, Drips)
- faucet (краны, копейки, часто скам)
