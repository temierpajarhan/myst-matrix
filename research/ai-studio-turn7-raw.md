Skip to main content
Эволюция Крипто-ББД и Его Мутаций
52,084 tokens

ЕЩЕ
5:15 PM
Опускаемся на Уровень 3 («Бездна глубокой крипты и передовой край 2026 года»). Если на первом уровне были простые раздачи за биометрию, а на втором — DataFi, налоги Харбергера и x402, то здесь ББД мутирует в государственные блокчейн-рельсы, перехват MEV-ренты в пользу юзеров, беззалоговое кредитование на доверии, ИИ-графы зависимостей, рынки предсказаний (Футархия) и криптографию Web2-жизни (zkTLS / ZK-Email).
ЧАСТЬ 1. Мутации третьего порядка (Институциональный, ИИ- и криптографический андеграунд конца 2026 г.)
1. Мутация «Государственный и филантропический ББД на L1/L2» (Первые реальные прецеденты)
Пока крипто-утописты спорили, в 2025–2026 гг. запустились первые масштабные выплаты «живых» денег поверх публичных блокчейнов:
Маршалловы Острова (USDM1 на блокчейне Stellar): Первый в мире прецедент суверенного государственного крипто-ББД. Гражданам выплачивается около $200 раз в квартал, причем по выбору получить деньги можно в виде цифровой суверенной облигации USDM1 на Stellar (вместо чека или банка)[1]. (Отрезвляющий нюанс на декабрь 2026: на старте цифровой кошелек выбрали лишь десятки людей, а МВФ раскритиковал функции принудительной заморозки/возврата активов, зашитые в токен, — это урок о грани между крипто-ББД и программируемой CBDC)[1].
Пилот «Future First» (Coinbase + GiveDirectly, Нью-Йорк, сентябрь 2025 — февраль 2026): 160 малообеспеченным жителям раздали по $12 000 в USDC ($8 000 сразу «стартовым капиталом» + 5 выплат по $800) безо всяких условий[2][3][4]. Главный технологический итог отчетов осени 2026 г.: транзакционные издержки на массовую рассылку батча выплат по $800 составили менее 30 центов[1][3].
Opera MiniPay + Celo L2 + Esusu (esusuafrica.com): После миграции Celo на Ethereum L2 (2025) кошелек MiniPay, встроенный в браузер Opera Mini, подключил 11+ миллионов реальных пользователей в 66+ странах[5][6]. Поверх него расцвел протокол Esusu — оцифровка древних африканских касс взаимопомощи (ROSCAs), где люди скидываются в смарт-контракт, который крутит пул в Aave на Celo и по очереди выдает участникам выплаты с процентом[7][8].
2. Мутация «Эндоумент без траты тела»: Octant v2 (ERC-4626 Yield-Donating Vaults)
В ноябре 2025 года Octant выкатил V2 в публичную бету — и это перевернуло модель финансирования сообществ[9]:
Как работает (Dragon Vaults): Раньше фонды просто «проедали» казну на гранты[10]. В Octant v2 любое DAO или инвестор («Дракон») кладет USDC/ETH в аудит-хранилище стандарта ERC-4626 (например, поверх стратегий Morpho или Lido)[10][11]. Тело капитала на 100% принадлежит вкладчику и может быть выведено в любой момент[9][12]. Но когда стратегия генерирует прибыль, контракт чеканит новые доли только на сумму профита и автоматически отправляет их в Payment Splitter, квадратичные раунды или общий Sustainability Pool (ончейн-аналог Суверенного фонда благосостояния)[11][13].
Реальные кейсы 2026 года: В марте 2026 года Shutter DAO 0x36 положило $1.2M USDC в Octant v2 (стратегия Morpho Steakhouse), чтобы на вечный пассивный процент финансировать контрибьюторов (Shutter Champions)[10]; сам Gitcoin запустил пилот с Octant v2 для своей казны[12], а в Epoch 12 появился WETH Donate-Burn Adapter (вход в голосование через WETH, где половина сразу выкупает и сжигает GLM, убирая необходимость держать токен заранее)[14].
3. Мутация «Алгоритмический ББД для создателей»: Deep Funding + Футархия (Butter / Decision Markets)
В 2025–2026 гг. крипто-сообщество признало: обычное голосование и даже Квадратичное Финансирование превратились в «конкурсы популярности»[15] и фарминг. На замену пришли две жесткие математические мутации:
Deep Funding (концепция Виталика Бутерина, deepfunding.org): Строится реальный граф зависимостей тысяч open-source репозиториев[16][17]. За распределение денег соревнуются ИИ-модели, которые оценивают веса вклада каждой библиотеки, а живые присяжные (включая vitalik.eth и исследователей) делают точечную проверку (spot-checking / Distilled Human Judgment) только на случайной выборке рёбер графа[17][18][19][20]. Деньги автоматически уходят в «корни» инфраструктуры[15][17].
Футархия и Conditional Funding Markets (Butter, MetaDAO, Futarchy.fi, Seer): Вместо голосования «кому дать грант» запускаются рынки предсказаний на реальные деньги[21]. Трейдеры ставят на то, какая команда вырастит KPI (например, TVL или комиссионный доход) сильнее[20][22]. К 20 декабря 2026 г. в этой экосистеме прошло уже 60 реальных ончейн-решений (Optimism провел пилот на 500 000 OP, Uniswap Foundation — на $100K и $900K на Unichain)[21][22][23].
Честный пост-мортем 2026: В эксперименте Optimism проекты, выбранные футархией, сначала показали аномальный прогноз, но по факту потеряли $15.8M TVL (метрику TVL научились манипулировать)[22]. Поэтому на Devcon 8 (ноябрь 2026) Клемент Лесеж (Kleros) и Butter представили эволюцию — Asset Futarchy + Risk Pricing + Distilled Human Judgment[20].
Что с Gitcoin: После закрытия Grants Stack (май 2025)[12] и запуска мульти-механизма Gitcoin 3.0 (раунд GG24, $1.8M через Deep Funding, Retro, Conviction Voting)[12], к октябрю 2026 года Кевин Овоки переименовал перезапуск в «Techne» с фокусом на локальные валюты и Trust Graph v1[24][25].
4. Мутация «Возврат невидимого налога»: MEV-кэшбэк и Uniswap V4 Hooks
MEV Rebates как «Анти-налоговый дивиденд» (mevblocker.io + CoW Swap): Когда вы делаете обычный обмен на DEX, MEV-боты «сэндвичат» вас, забирая скрытый налог. MEV Blocker (приобретен Special Mechanism Group / Consensys в январе 2026 г.) перехватывает ваши транзакции через приватный аукцион потока ордеров (Order Flow Auction): поисковики (searchers) делают арбитраж позади вашей сделки (backrun), оставляют себе 10%, а 90% прибыли возвращают напрямую на ваш кошелек в ETH[26][27][28][29]. На конец 2026 года пользователям уже вернули >6 177 ETH (4.5+ млн кошельков)[29][30].
Uniswap V4 Hooks (GlueHook, ubi.fun): Архитектура хуков в Uniswap V4 позволила зашить «налог и распределение ББД» внутрь самого пула ликвидности[31][32]. Например, Glue (GlueHook) вшивает в каждый своп автоматический выкуп, автокомпаундинг LP и долю стейкерам[32], а экспериментальные платформы вроде ubi.fun (включая запуски на новом USDC-блокчейне Arc от Circle, сентябрь 2026) встраивают перераспределение комиссий прямо в пулы токенов[31]. (Внимание: в 2026 г. появилось много вредоносных V4-хуков[33] — заходите только в аудированные пулы!)
5. Мутация «Беззалоговый Кредитный ББД» (Кредит вместо пособия)
Если вы можете доказать, что вы уникальный человек с репутацией, зачем ждать милостыни — можно получить капитал без залога:
Union Finance (union.finance): Кредит на базе Web of Trust[34][35]. Друзья или участники DAO стейкают USDC и поручаются за ваш адрес (vouching)[34][35]. Это открывает вам беззалоговую кредитную линию[34][35]. Если вы не вернете долг — теряют стейк поручители[35].
Credit by Divine Research (на базе World ID): Противоположная биометрическая модель[35]. Любой владелец Orb-верифицированного World ID получает первый беззалоговый микрокредит (лимит до $1 000) из общего пула ликвидности ($0.66M активных займов по данным ноября 2026 г.)[35].
6. Мутация «Криптография повседневной Web2-жизни»: zkTLS и ZK-Email
Это главный убийца сканеров глаз на горизонте 2026–2027 гг. Суть: вместо сдачи радужки или паспорта вы доказываете свою человечность фактами своей цифровой жизни с сохранением 100% приватности[36][37]:
ZK-Email (zk.email): Каждое письмо от банка, Amazon, Uber или работодателя имеет цифровую подпись почтового сервера (DKIM)[38][39]. ZK-схема (на Circom/Noir/SP1)[38][40] доказывает контракту: «У меня на Gmail есть реальный чек поездки на Uber или письмо о зарплате» — без раскрытия текста письма, почты или имени[36][38][39]. С ноября 2025 г. работает прямо внутри Human Passport![36]
zkTLS (TLSNotary, Reclaim Protocol, Credifi, Sophon Social Oracle): Еще глубже — позволяет сделать ZK-доказательство любой HTTPS-сессии (баланс в банке, рейтинг на фриланс-бирже Upwork, история поездок, налоговый статус) прямо через браузер без участия самого сайта[39][41][42][43][44].
Rarimo (rarimo.com / Rarilabs — команда с украинскими корнями): Создатели ERC-7812 (в соавторстве с Виталиком Бутериным — общий ончейн-реестр приватных данных), ZK Passport, клиентского ZKML (Bionetta прямо на смартфоне), анонимных санкционных проверок (IMOK) и приложения Freedom Tool / Rarimo App[45][46][47].
7. Важный анти-пример и урок 2026 года: Провал «Content Coins» (Zora) и закат бесплатного Dashcam DePIN (NATIX)
Чтобы не тратить время на мертвые ветви эволюции, зафиксируем две крупные мутации, которые сломались к концу 2026 года:
Монетизация каждого поста (Zora Content Coins): В 2025 г. Zora на базе Uniswap V4 и Base превратила каждый пост в ERC-20 токен, где автор автоматически получал 0.5–0.7% от объема торгов[48][49]. Оборот превысил 
470
M
,
нокиюлю
2026
токен
‘
470M,нокиюлю2026токен‘
ZORA` рухнул на 95%[50], а Base App закрыл программу Creator Rewards и выпилил соцленту — Брайан Армстронг публично признал, что превращение постов в мемкоины не создало устойчивого дохода для авторов[50][51].
Сенсорный DePIN — перелом (NATIX vs Silencio): Бесплатное приложение NATIX Drive& (заработок за съемку дорог камерой смартфона) полностью закрыло выплаты и приложение 1 июля 2026 года, перейдя исключительно на дорогое железо VX360[52]. Зато звуковой/голосовой DePIN Silencio ($SLC) выжил и вырос (+500K контрибьюторов в Q1 2026), перейдя на модель коммерческих AI-каталогов (silencioai.com) и ежемесячных розыгрышей/выплат за аудиоданные[53][54].
ЧАСТЬ 2. Практикум Уровня 3: Точные места, способы и инструкции
Инструкция 1: Бесплатный буст репутации через ZK-Email (без газа и KYC) + Rarimo
Где: passport.human.tech (штампы ZK Email) + мобильное приложение Rarimo App (App Store / Google Play)[36][46].
Пошагово (ZK-Email в Human Passport):
Зайдите на passport.human.tech своим рабочим адресом.
Найдите карточку штампа ZK Email (работает для Gmail)[36].
Выберите чеки Amazon (история покупок) или Uber (поездки)[36].
Подключите Gmail через безопасный OAuth (данные не читаются и не хранятся на серверах — ZK-пруф считается локально в браузере)[36].
Вы бесплатно и без газа получаете до +4 баллов Unique Humanity Score (плюс 100 HUMN points за каждый креденшл)[36] — это мгновенно приближает вас к порогу 20+ для допуска ко всем грантам, квестам и анти-сибил дропам.
Пошагово (Rarimo App):
Скачайте Rarimo App[46], отсканируйте биометрический загранпаспорт по NFC[46][55].
Пруф сохраняется в Private Data Vault только на вашем телефоне (для участия в программе наград приложения, анонимных голосованиях Freedom Tool и ZK-дропах без раскрытия личности)[46][56].
Инструкция 2: Подключение «MEV-дивиденда» на каждую транзакцию
Где: mevblocker.io и swap.cow.fi[26][27].
Пошагово (Настройка в Rabby / MetaMask за 1 минуту):
Откройте mevblocker.io и нажмите Add to Wallet (или добавьте вручную в настройки сети Ethereum новый RPC: https://rpc.mevblocker.io[29] — есть 5 эндпоинтов, включая режимы с максимальным кэшбэком и без ревертов[26]).
Сделайте этот RPC активным для сети Ethereum Mainnet.
Теперь любые ваши свопы (даже на Uniswap/1inch) идут мимо публичного мемпула: вас невозможно «сэндвичить», а если ваш ордер создал арбитражную возможность, 90% арбитражной прибыли автоматически прилетает в ETH обратно на ваш адрес в том же блоке[26][27][57].
Для крупных обменов или обменов в Gnosis / Arbitrum / Base используйте swap.cow.fi (пакетные аукционы Coincidence of Wants, где улучшение цены автоматически уходит юзеру)[27][58]. (Меры предосторожности: всегда проверяйте URL swap.cow.fi — в апреле 2026 домен cow.fi переживал 4.5-часовой DNS-взлом[58]; проверяйте подписи в Rabby перед подтверждением).
Инструкция 3: Участие в BuidlGuidl (Потоковый «Proof-of-Build ББД» для разработчиков)
Где: buidlguidl.com / speedrunethereum.com[59][60].
Для кого: Solidity / TypeScript / Web3-разработчики (и даже те, кто билдит через AI-агентов на новом AI-native стеке Scaffold-ETH 2)[60].
Пошагово:
Пройдите челленджи на speedrunethereum.com (подключаете кошелек и деплоите учебные контракты).
Подайте заявку в активную когорту (Cohorts) на buidlguidl.com (например, направления по ZK, AI-агентам, DeFi, инфраструктуре нод)[59].
При зачислении на ваш адрес открывается стрим-контракт (обычно от ~0.5 до 2 ETH в лимите потока). Деньги не выдаются просто так — вы разблокируете и выводите накопленный поток, прикрепляя ссылки на реальные открытые билды, коммиты и прототипы (Work Logs) в ончейн-реестр[59][60].
Инструкция 4: Заработок на точности прогнозов в Decision Markets (Butter / MetaDAO)
Где: Платформы условных рынков — futarchy.fi, MetaDAO (Solana), Butter (EVM / Optimism / Unichain)[21][22].
Суть: Вы выступаете в роли «децентрализованного аудитора грантов» и зарабатываете, если умеете отличать реальные протоколы от пустышек быстрее толпы.
Пошагово:
Когда DAO (например, в экосистеме Optimism, Uniswap или MetaDAO) запускает Conditional Funding Market на выделение гранта проекту X[21][22][23], открываются два условных пула токенов (PASS / FAIL или рынки оценки будущего KPI)[22].
Если вы видите, что проект накручивает метрики или, наоборот, недооценен рынком, вы покупаете соответствующие условные токены (USDC/токены DAO)[21][22].
При успешном/провальном исходе вы забираете арбитражную прибыль, а сама система использует вашу сделку как сигнал для выдачи или отмены гранта[21][22].
Инструкция 5: Получение беззалогового кредита (Union Finance или Divine)
Вариант А (Социальный граф — без биометрии):
Зайдите на app.union.finance (сети Optimism / Arbitrum / Base).
Найдите друзей, коллег или участников вашего комьюнити/DAO, готовых застейкать USDC или DAI и нажать Vouch на ваш адрес[34][35].
Сумма всех поручительств становится вашим кредитным лимитом без залога; вы можете занять средства и вернуть их с процентом для прокачки репутации[34][35].
Вариант Б (Через World ID):
Если у вас есть Orb-верификация в World Money, найдите внутри экосистемы/документации Credit by Divine Research[35].
Подключите World ID — система откроет стартовый беззалоговый лимит (растущий по мере возвратов до $1 000)[35]. (Учтите: там подписываются права на автосписание возврата, а просрочка блокирует доступ)[35].
Инструкция 6: Мобильный рельс «MiniPay + Esusu» и «Silencio» (С телефона)
Где: Opera MiniPay (внутри браузера Opera Mini или отдельное приложение MiniPay в Google Play) + esusuafrica.com[8][61]; приложение Silencio (iOS / Android)[54][62].
Пошагово (MiniPay + GoodDollar + Esusu):
Установите MiniPay (создается некастодиальный кошелек на Celo L2, привязанный к Google/номеру телефона, комиссии транзакций можно платить в стейблкоинах cUSD/USDC)[6][61][63].
Внутри вкладки Discover / Pockets в MiniPay подключите GoodDollar (ежедневный клейм G$ прямо в мобильный интерфейс)[7][64][65] или Esusu (esusuafrica.com — можно вступать в сберегательные круги, где Aave начисляет процент на общую кассу)[8].
Пошагово (Silencio):
Установите Silencio на смартфон, создайте кошелек в сети Peaq/EVM[54][62][66].
Делайте замеры уровня шума в городе (гексагоны карты) и сдавайте голосовые/шумовые семплы, когда открыты задания для каталога silencioai.com[53][54].
Зарабатывайте билеты/поинты, участвующие в ежемесячных распределениях токена $SLC (проверяйте выплаты на публичном дашборде Dune)[53][54].
ЧАСТЬ 3. Глобальный граф соединений (Уровни 1 + 2 + 3 в одной схеме)
Так выглядит полный стек «глубокого крипто-ББД» на конец 2026 года, где ни одна капля ценности не теряется, а вход из Web2 превращается в ончейн-ренту:
Text
[ ВХОД ИЗ WEB2 (БЕЗ ЖЕЛЕЗА) ]
 ?? Gmail (Amazon / Uber) ????? ZK-Email ?????????????
 ?? Загранпаспорт (NFC) ??????? Self / Rarimo ??????????? Human Passport (Score >20)
 ?? HTTPS (Банк/Upwork/Соц) ??? zkTLS (Reclaim/TLSN) ?         ?
                                                               ?
[ КОНТУР ГЕНЕРАЦИИ И ПЕРЕХВАТА ]                   [ КОНТУР КРЕДИТА И ГРАНТОВ ]
 ?? RPC: MEV Blocker ??? 90% ETH Rebate ??????????  ?? Гранты / Gitcoin 3.0 (Techne) / Celo RPGF
 ?? Сайт/API: Cloudflare x402 ??? USDC с ботов ???  ?? Код: Drips Wave + BuidlGuidl Streams
 ?? Данные: Vana DataDAO (VRC-20) / Silencio ?????  ?? Аналитика: Butter / MetaDAO (Futarchy)
 ?? Стейк/Время: GoodDollar / Circles v2 / Grass ?  ?? Беззалоговый займ: Union (Vouch) / Divine
                        ?                                      ?
                        ????????????????????????????????????????
                                       ?
                     [ КОНТУР КАПИТАЛИЗАЦИИ И ПОТОКОВ ]
                      ?? Личная рента: Octant v2 / PoolTogether V5 (5x) / sUSDS / Morpho
                      ?? ИИ-доля: Morpheus ($MOR за yield) / Sahara ($SAHARA compute credits)
                      ?? Солидарный ББД: Bread Coop ($BREAD) / Glo Dollar (USDGLO) / Esusu
                                       ?
                                       ?
                            [ ВЫВОД В ЖИЗНЬ ]
               Gnosis Pay / Opera MiniPay / ZKP2P (через ZK-Email) / CEX
Итоговая философия всей этой эволюции
На рубеже 2026–2027 годов стало окончательно ясно: «классический ББД как простое пособие» в крипте умирает. На его месте выросли три жизнеспособных мутанта:
Защищенный микро-дивиденд за подтвержденную человечность без сдачи себя корпорациям (Self / Rarimo / ZK-Email / zkTLS + GoodDollar / Circles v2).
Возвратная рента — когда вы забираете то, что раньше у вас воровали незаметно (MEV Blocker забирает добычу у сэндвич-ботов, Vana забирает прибыль за данные у бигтеха, x402 берет микроплату с ИИ-парсеров).
Ускоряемый эндоумент — когда даже скромные капли через Jumper/CoW Swap загоняются в ERC-4626 (Octant v2 / Morpho / Bread / PoolTogether), превращая чужой и свой капитал в вечный, неиссякаемый поток финансирования.
1
youtube.com
2
businessinsider.com
3
bitcoin.com
4
beincrypto.com
5
coinlore.com
6
celo.org
7
aave.com
8
celo.org
9
ethdaily.io
10
shutter.network
11
morpho.org
12
securities.io
13
website-files.com
14
binance.com
15
gitcoin.co
16
medium.com
17
extitution.io
18
deepfundingjury.com
19
ethresear.ch
20
devcon.org
21
eidos.software
22
techflowpost.com
23
substack.com
24
binance.com
25
iq.wiki
26
mevblocker.io
27
cow.fi
28
pitchbook.com
29
kucoin.com
30
coinlaw.io
31
htx.com
32
slop.computer
33
libsyn.com
34
gate.com
35
unlloo.com
36
human.tech
37
streameth.org
38
medium.com
39
wavect.io
40
github.com
41
ic3research.org
42
teamz.co.jp
43
btcwire.io
44
libsyn.com
45
rarilabs.com
46
rarimo.com
47
forklog.com
48
zora.co
49
bingx.com
50
htx.com
51
binance.com
52
coinpaprika.com
53
nordiccrypto.io
54
blockworks.com
55
rarimo.com
56
medium.com
57
crypto.news
58
rootdata.com
59
buidlguidl.com
60
buidlguidl.com
61
github.com
62
airdropalert.com
63
aave.com
64
bitnovo.com
65
celo.org
66
youtube.com
5:15 PM
ЕЩЕ
5:20 PM
Model 5:20?PM

Thought
ЕЩЕ дальше
6:26 PM
Опускаемся на Уровень 7 — «Мета-рынки интеллекта, залоговая репутация, наука за токены, разворот IP-права в ИИ-память и жесткая эволюция DePIN» (срез на самый конец декабря 2026 года).
На этом уровне ББД окончательно сбрасывает романтическую шелуху и превращается в высокоточные рынки оценки вклада — где платят за дельту точности моделей, научную критику, репутацию с финансовой ответственностью и полезные гигабайты/координаты, а старые наивные модели массово уходят в архив.
ЧАСТЬ 1. Шесть мета-мутаций седьмого порядка (Конец 2026 года)
1. Мутация «Интеллект под залогом»: Numerai (Atomic Staking v3) и Allora Network ($ALLO)
Это ББД-наоборот для аналитиков и создателей ИИ-моделей: вам платят долю от реальной прибыли за то, что вы делаете коллективный разум умнее — но вы обязаны рисковать ставкой (skin in the game).
Numerai (numer.ai — $NMR): Глобальный AI-хедж-фонд (оценка $500M; в 2026 г. выкупил с рынка 
3.2
–
4.2
M
токенов
‘
3.2–4.2Mтокенов‘
NMRдля казны выплат) собирает зашифрованные прогнозы на фондовый рынок от тысяч дата-сайентистов в единую мета-модель[1], [2], [3]. **Прорыв от 1 декабря 2026 года:** запуск **Atomic Blockchain Staking (v3)** на Ethereum [4]`. Теперь:
Управлять ставками напрямую ончейн могут не только люди, но и автономные ИИ-агенты [[4](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQEyo6XeOxkBeV4lfcJnL6KwfP4bZopAPEla0knOxtl4ATPHO1IKcV-_3Kh3bKNQTMVEyeWSVTpHSn87Er_NH6r_vyWuGMjc7LHhClndAgNVks-zVWLXPy8euWj4SKVto2AuA-oumE4aBBeBqa5Vr8h23gQC74ajE7oY2IPRDoyLQ5KeFc7RzssqTB4tu5y4Xf9bt-gCCF5A38Ry8jGLkfhq1vKo-VDbkR2lZYnq5PAYtBZWAX744Lo%3D)], [[5](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQEfgV9slQtwJaNrcnJ-S7oGkRk8_0MJu5c1VjUVdKWpKXwgYNOt6iwfvqd5Ql7iJyo2lfmA3fFIZTFnNmKJZTseQ6NfWuunyNM1utUF5R7Bjg4NlOtgBGIcc0gPAUtUS6VMr93GyMg%3D)].
Появилась возможность стейкать напрямую в USDC вместо $NMR — это убирает риск падения цены самого токена (хотя ставка по-прежнему сгорает, если ваша модель дает отрицательную пользу) [[3](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQHaIvrfcZQAh2d_LgrBa_DABVu3wiBxosINJjjwPUdU865zhIixYlciqrmsZK4rlmFjZz_kC73ClgSVXO6HUCLrflma3JcjFMCgouE9sJ3SYXrCWQGYYJzl0KOFZFTGLlZi8C941oXW9h8%3D)].
Allora Network (allora.network — $ALLO): Запущенная в ноябре 2025 г. (и обновленная до v0.17 в августе 2026 г.) децентрализованная сеть координации моделей (Model Coordination Network: 692M+ инференсов, 288K+ воркеров) [[6](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQGrvp5z0rpjT6LVjjikDLMRMgIQxkUjLbJNIcmETMylmXRlDDa6CIVrHtXWJFNzIemfXTem7yjP0jBi2qEZvKcayuJ1VC-HglXcA4uD_D_29-1FUG5a-bIM46TA5ibTIO36xVNQu5F1mQMzvsuJF2SsXoo-y0s_hEKkuWM56XA8hpKOqGNe_-s5k5S0SDzN6p5etXpKXbKyAg0%3D)], [[7](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQFItJj5GL_he4RFbFoglKEHLwjDcwS5y49fHzeFcKMjC0pbfadDSh8j5sSXhtEsfkVZR9U9w6KNIm35yOOxpUWhnRcYuyBAH0biQ9_wolrtva-06l4pCxlySRfRWDk4TosVvBSraLpXBg_B6KdN6qjf5TscXChlr6eFPrankO0%3D)], [[8](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQH5fSoSHmEZggOLtIQ4CGhem3B719bngI1rOIxopT1_ZGNq0mN5ERFqkXvUXX6RPik0LsQKOqfIArSj1QYC1X6Jc161tpy5rnfM2Wsac9G9XKCmViBvajHAHFVsh0-6Eb0a6aGVVrwPGEwxae50)]. Пользователь не выбирает одну нейросеть — он задает цель («Топик»), а тысячи независимых моделей (Workers) и оценщиков точности (Reputers) динамически взвешиваются и синтезируют единый прогноз, получая $ALLO только за реальный вклад в качество ответа [[6](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQGrvp5z0rpjT6LVjjikDLMRMgIQxkUjLbJNIcmETMylmXRlDDa6CIVrHtXWJFNzIemfXTem7yjP0jBi2qEZvKcayuJ1VC-HglXcA4uD_D_29-1FUG5a-bIM46TA5ibTIO36xVNQu5F1mQMzvsuJF2SsXoo-y0s_hEKkuWM56XA8hpKOqGNe_-s5k5S0SDzN6p5etXpKXbKyAg0%3D)], [[7](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQFItJj5GL_he4RFbFoglKEHLwjDcwS5y49fHzeFcKMjC0pbfadDSh8j5sSXhtEsfkVZR9U9w6KNIm35yOOxpUWhnRcYuyBAH0biQ9_wolrtva-06l4pCxlySRfRWDk4TosVvBSraLpXBg_B6KdN6qjf5TscXChlr6eFPrankO0%3D)], [[9](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQFP6WVb7X5OVx-Ta4icf3WnQmQvvPihDApoYzMt1F39rt0gy4Peo4Oa6lbevBO91t7G0GwnM0BqkiGtnUREb-Ak15Ssqc-K30mVye68ATvgLHL03IjGjROeT4yp3sADeEB3s1pZef_CecoEMX5lLu9_Td6_idbSJh4n3uawq5RfFxkRxQ9vi440Lq8x11H7c0pZTMb7awQ5ZkWvocIIKocPS13Rl1nYk7XXgFOa8xYlqmLv)]. Уже 14 декабря 2026 протокол Steer подключил прогнозы волатильности Allora для авто-управления ликвидностью на Uniswap [[8](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQH5fSoSHmEZggOLtIQ4CGhem3B719bngI1rOIxopT1_ZGNq0mN5ERFqkXvUXX6RPik0LsQKOqfIArSj1QYC1X6Jc161tpy5rnfM2Wsac9G9XKCmViBvajHAHFVsh0-6Eb0a6aGVVrwPGEwxae50)].
2. Мутация «Репутация со ставкой и слешингом»: Ethos Network ($WHUF) и Talent Protocol
В эпоху ботов главным дефицитом становится доказуемое доверие, превращаемое в финансовый капитал и фильтр для всех раздач:
Ethos Network (ethos.network на Base): С 12 ноября 2026 года протокол сбросил двухлетний режим инвайтов и открылся для всех [[10](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQGrHRSDAjIrNIJGk7skd1atzDmj3MJrgOOi8dZE0_00wfYcgPcXVz77-nJ5u3zeAbQ58yjUFrrf32BNwOjTAHWlXeDeye-dTUeLAo3pdHXxcanCFJU%3D)]. Механизм: пользователи стейкают ETH или нативный токен $WHUF в профили людей, которым доверяют (Vouching), торгуют на вечных рынках репутации (Ethos.markets) и запускают финансовый или социальный Slashing против скамеров (при рейтинге от 1600+) [[11](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQHHMfUGXIm-688qXae5usNSxdme7KySc3RbEe9QguMGsuKaNbakDgrWe_p8NT3Q2sB2wpc-Ttkf8X_VRHp-S3aOOOAc7E45vdB6bqLnYk7rqqGeUDFCAm_krdWdCRimP1VQIuzwa5IaKZtOXFFv)], [[12](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQFC2UCGXna3ZSKzt4CfhH6e46MYhcwsvew2NSY_fAJHZ4lPAyQGgSg-9JdBfNlgyHAQ_Az_zxcUx8nSGr8YIqEPeTwmoWPCRxqLib1fFlN1YzZhoEEt_3k53uh0hl01LP1uQxtzfm_GCYO2Qk06QD7VL6jHulzKRQvuNKm3Gw%3D%3D)], [[13](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQER2UUNMCmMsRoqGMuCfggavhlLimxVApANv_shJQl2dHPhkuLMBNUKIHZLA0raIPNAvz24OS_N5VPvOAtlSSVo4j35h65IN05EeQRnaPTjYq7OEFvnPzCVeyM7fE8KGFS4GYoDnpVsg_5ZLucr1vJOh4ewHnutZJqeHHY%3D)], [[14](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQFHSxgnZnYbXh0rMgC-ZvzJHDdqm2ZHdRCW3RTy5pnleAEeA1-9aChbXa8jrV34SzDXeBlSTzEJjAmuqk6DkHE3HVHokBX2hPoIXAw-N0jl5RDRD7O6YZrnfwcKWVLrlPkEx5ie-70NT409gWyi)]. Чтобы токен работал в графе доверия, покупателям $WHUF дается 85–90% гарантия цены (в ноябре 2026 Фонд уже выкупил и сжег ~29% саплая в рамках гарантий) [[10](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQGrHRSDAjIrNIJGk7skd1atzDmj3MJrgOOi8dZE0_00wfYcgPcXVz77-nJ5u3zeAbQ58yjUFrrf32BNwOjTAHWlXeDeye-dTUeLAo3pdHXxcanCFJU%3D)], [[12](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQFC2UCGXna3ZSKzt4CfhH6e46MYhcwsvew2NSY_fAJHZ4lPAyQGgSg-9JdBfNlgyHAQ_Az_zxcUx8nSGr8YIqEPeTwmoWPCRxqLib1fFlN1YzZhoEEt_3k53uh0hl01LP1uQxtzfm_GCYO2Qk06QD7VL6jHulzKRQvuNKm3Gw%3D%3D)].
Заработок в конце 2026: с 14 ноября 2026 открыта кампания Ethos Curators — она выплачивает награды за качественное кураторство и посты, но учитывает вовлеченность только от аккаунтов с рейтингом Ethos 1300+ и проверкой человечности, полностью отсекая бот-фермы [[10](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQGrHRSDAjIrNIJGk7skd1atzDmj3MJrgOOi8dZE0_00wfYcgPcXVz77-nJ5u3zeAbQ58yjUFrrf32BNwOjTAHWlXeDeye-dTUeLAo3pdHXxcanCFJU%3D)]. А нейросеть Grok уже начала опираться на ончейн-баллы Ethos [[10](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQGrHRSDAjIrNIJGk7skd1atzDmj3MJrgOOi8dZE0_00wfYcgPcXVz77-nJ5u3zeAbQ58yjUFrrf32BNwOjTAHWlXeDeye-dTUeLAo3pdHXxcanCFJU%3D)].
Talent Protocol (talentprotocol.com — Builder Score): Инструмент, который считает ваш «балл строителя» локально прямо в браузере (без регистрации аккаунта!) по открытым данным 4 блокчейнов, GitHub, SpeedRun Ethereum и EAS-аттестаций [[15](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQGOwjjFIicO1HevWGSKONw2N4PvJ5rRZrptynyvpPnyr-ipSgAGzroodWEbA1H0ga0s92uI4KMi2eaoqCxKgOyURf5HVDybshw3rJd4PZuUPPI%3D)], [[16](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQFQCWB7pv4bqxamiQRrvgJseynTJ6F5dASShBhze-UwYZwCfs4lxDMTs_ti3PDdjmzZRSXHVZdkUqarHtwg-9nAJqJRCZAve729Zozh3qKVFw%3D%3D)], [[17](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQFQCWB7pv4bqxamiQRrvgJseynTJ6F5dASShBhze-UwYZwCfs4lxDMTs_ti3PDdjmzZRSXHVZdkUqarHtwg-9nAJqJRCZAve729Zozh3qKVFw%3D%3D)], [[18](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQFQCWB7pv4bqxamiQRrvgJseynTJ6F5dASShBhze-UwYZwCfs4lxDMTs_ti3PDdjmzZRSXHVZdkUqarHtwg-9nAJqJRCZAve729Zozh3qKVFw%3D%3D)]. Набранный балл (100+) и значки открывают доступ к грантам Builder Rewards в экосистемах Base и Celo [[19](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQH27t3buUFOzFePz_Xil6YrXmtXcruY0pEFCH2guLkGzaRBqxvgMevFNfwQ3rWXGTy-Nn3aNbbvRQjiV5b7pGINm9V966T8C-vmjoTYRI15mfZY0vd82sk%3D)], [[20](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQGWvq1DV30OdtnGvd__iZAP9qHSSbEBb36trGRbp4dkbZR5xa1nEkDXjz9x66e8qIdKcvknhrTlvBqUKFYB38_LBsVsysVCtL0nmiTDmuIUiDG_psM4Ow%3D%3D)].
3. Мутация «Базовый доход за Науку и Повседневный Браузинг»: ResearchHub ($RSC) + Opera CELO Rewards
ResearchHub (researchhub.com — $RSC): В отличие от DeSci-проектов с невыплачивающими роялти IP-NFT, платформа Брайана Армстронга (главы Coinbase) монетизирует саму инфраструктуру научной экспертизы [[21](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQGYCObBm7_bkpT4cptUQLWP0VXuBwabtArKoS-LEgOqqDsk3xwc0HPXcFmgklNkTuslVlYcNI3gfPfX1xdkFoxod4tkXISI_nMgiHHoVkT-5nHMXlo4ePH9HeX0-9ApJ3vsrxWk8163sOCdIKo%3D)]:
**Фонд ResearchHub платит 
150
втокенах
‘
150втокенах‘
RSC** за качественное открытое рецензирование (*peer review*) научных заявок и свежих препринтов с arXiv/bioRxiv/medRxiv(оплачиваются до 2 лучших рецензий на заявку после 10-дневной проверки редколлегией)[22], [23]`.
Дополнительно ученые, получившие грант на платформе, получают по $50 за каждый текстовый или видео-апдейт о ходе эксперимента [[24](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQHmttIWvhBTM1PjB6l2GBWADaK5hrcE8TMfw2uqP6fFMs5tWLwLMN7AebUe83FE4cryjM3Z0LSHJi7ck6m8jjxaVJnEQrQr2GLra9NA8vddjZo6OA%3D%3D)].
Opera Browser CELO Rewards (запущен 27 апреля 2026): Максимально массовый микро-ББД без крипто-терминов внутри обычных приложений Opera для Android, Opera Mini и Opera News [[25](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQEmjdb-FWS8B5gXdqJCs7R-iuSLNq79SPn_Wr9-wG0mpPwNKnWjXYDNMcZlqAnp4zFoAvWChiTrWS5BdOuZ1LYrUibDp-b_bDdDYuWgZSJyFn31HvSVVyOKi0kVc-vLnIjmEsTUToYUZO7XZ3GrTO2rYRKolpmie8llOS_SLF4yCRDxXv5ssdK1shep5jNFEmGT95tsOAuOwvB_t9dCAaOucreLMjQ%3D)]. Пользователи в поддерживаемых странах, выполнившие еженедельные требования активности, каждый понедельник получают 0.6148 CELO с прямым выводом в некастодиальный кошелек MiniPay [[25](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQEmjdb-FWS8B5gXdqJCs7R-iuSLNq79SPn_Wr9-wG0mpPwNKnWjXYDNMcZlqAnp4zFoAvWChiTrWS5BdOuZ1LYrUibDp-b_bDdDYuWgZSJyFn31HvSVVyOKi0kVc-vLnIjmEsTUToYUZO7XZ3GrTO2rYRKolpmie8llOS_SLF4yCRDxXv5ssdK1shep5jNFEmGT95tsOAuOwvB_t9dCAaOucreLMjQ%3D)], [[26](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQEmjdb-FWS8B5gXdqJCs7R-iuSLNq79SPn_Wr9-wG0mpPwNKnWjXYDNMcZlqAnp4zFoAvWChiTrWS5BdOuZ1LYrUibDp-b_bDdDYuWgZSJyFn31HvSVVyOKi0kVc-vLnIjmEsTUToYUZO7XZ3GrTO2rYRKolpmie8llOS_SLF4yCRDxXv5ssdK1shep5jNFEmGT95tsOAuOwvB_t9dCAaOucreLMjQ%3D)], [[27](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQEmjdb-FWS8B5gXdqJCs7R-iuSLNq79SPn_Wr9-wG0mpPwNKnWjXYDNMcZlqAnp4zFoAvWChiTrWS5BdOuZ1LYrUibDp-b_bDdDYuWgZSJyFn31HvSVVyOKi0kVc-vLnIjmEsTUToYUZO7XZ3GrTO2rYRKolpmie8llOS_SLF4yCRDxXv5ssdK1shep5jNFEmGT95tsOAuOwvB_t9dCAaOucreLMjQ%3D)].
4. Мутация «Крах открытого IP -> Рынок верифицированной ИИ-памяти»: The DATA Foundation ($DATA) + Walrus ($WAL) + Irys ($IRYS)
Один из самых показательных сюжетных поворотов 2026 года:
Трансформация Story Protocol ($IP) в The DATA Foundation ($DATA): Знаменитый L1 для программируемого IP (Story, 
IP -> $DATA1:1) и переключился на рынок легальных данных для обучения ИИ[28]`.
Связка DATA Network + Walrus на Sui (12 октября 2026): Реестр очищенных данных Trace перешел на стек Sui + Walrus (walrus.xyz — децентрализованная платформа хранения с 467+ TB данных и 
IRYS)** делает ставку на единый L1 с «вечным хранением за один платеж из эндоумента» [34], [35]`.
5. Мутация «Жесткий естественный отбор в DePIN» (GEODNET, Nosana, WeatherXM, Daylight)
Главный сдвиг конца 2026 года: индустрия массово отключает выплаты «за просто включенный прибор» (как Helium, который 6 июля 2026 г. отменил награды за Proof-of-Coverage и перешел на оплату за реально переданные гигабайты [[36](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQGodXu9olP__n56sR0zUWH4Oq3b7K5aVnzWaMJKNusq_6zMwE1IDSWTk6ZdmE7029KYZb5InKx2eaWLaQ_YDXJkmzfPoSil4RvQ3VR2HezQw6Eq8qZu3GITnL1UGaGegFpqvrVnKCTsQdmY)]):
GEODNET ($GEOD — эталон B2B-модели): 22 000+ RTK-станций геодезической коррекции GPS (±1 см для роботов, дронов и агротехники) в 175 странах приносят $9.5–10.8M годовой выручки (клиенты платят ~
40
/
месфиатом
!
)
,
изкоторых
?
?
80
40/месфиатом!),изкоторых??80
GEOD** [37], [38], [39]. *(Осторожность: до конца 2026 сохранялись крупные разлоки токенов инвесторов/команды до $4M/мес [40]— сжигание еще догоняет эмиссию[41]`).*
Nosana ($NOS на Solana — GPU DePIN): В 2026 г. по предложению NNP-0001 пассивный стейкинг $NOS полностью отключен (новые стейки закрыты) [[42](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQHC2wNsg1-uijPzDcZD_9KgYV2CIuGwFFwdsusMz7oRZpDnkDOT_ZIJb0rqAplBAmBorLQibJM5eNrTx7Vk7KrwIk6ySntihThvYe8fqf8Z)], [[43](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQFqoMTyAtPEuH7Eo75QITL42l9Nx9qeXPYwKVlcaPiJE2PWVd0ObZ4ubabVAi6n_L4ZW1yVq2Z83hgP688houoLM981bSBfM-gxF5DDL8-tIlV3A7mQhuGueZgFzden91AZI6_ugEBlAy_o1MgrpvV8)]. Награды теперь получают только реальные хостеры GPU, выполняющие ИИ-задачи (21 декабря 2026 вышел новый единый интерфейс провайдера), плюс действует грантовый пул $5K–$50K (USDC, NOS и compute-кредиты) для ИИ-разработчиков [[44](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQGswidfFKB93B2YfP_qJeiZA0hr8kclH6cRo_D-ItSWpBXa5taWys2gqFpfg_PBTaslPTRx1kAj9cngfoqEPvKGTLcb0V3bYy86Tcf3d5s%3D)], [[43](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQFqoMTyAtPEuH7Eo75QITL42l9Nx9qeXPYwKVlcaPiJE2PWVd0ObZ4ubabVAi6n_L4ZW1yVq2Z83hgP688houoLM981bSBfM-gxF5DDL8-tIlV3A7mQhuGueZgFzden91AZI6_ugEBlAy_o1MgrpvV8)], [[45](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQEC1RjRvHMBUvhqU_moflXOeUsD9C1WSa1w9yxkX-MtQlcPN8FAeglvR6A0WHOtSTIKo371kDEIVTe0LJECkFOoZXd_fHgtbwGkjZijWZw0UA%3D%3D)].
WeatherXM ($WXM, Arbitrum): 5 277 активных станций (из 9 880 общих); с февраля 2026 работает алгоритм v2.0 / WIP-004 с оценкой качества данных (QoD), обязательной фото-верификацией монтажа и лимитом до 10 станций в соте [[46](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQED9z4CUnGIat9aM0FK4wSgGt93D0DZGk3v5dznfwG0p6Vbkh4UFgZ6EuQYfNn7u0VSBr3bJIS_HDEi3KuFJvRoRQxHbnIcAepdX6asem6T3IPejpfdGm8626wx7UXf8OV6iVc%3D)], [[47](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQG2HkmSrMs-Nj7sTK-IxptyJ_zlrKxMLyc5ugkvUKc78jmV5cR_p5YQxJ-M_K103_kmI6g46Hbz784tEx9hnYm5091ZZZzEzNfzSCs3p9LoJXq5GxTTftsaKPgd2PCW0xlbr6TUsKYjMro6G1_YWQ%3D%3D)], [[48](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQFqPGfVFwLn-ZUXtDI8gR1V7c1SWkBB_QZM3_Jsic-kVOr1ETEXbTXWb_HFQcQ_O0kjITbWTXdQn-cjWYJT1b31c8foWCFiMZL50WKC0t_f)]. Ежедневно через Merkle-дерево распределяется ~8 000–8 243 WXM (резерв расписан до 2034 г., но при цене WXM ~$0.0064 и 0 WXM в кошельке байбэка в декабре 2026 г. окупаемость станции крайне спорна) [[46](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQED9z4CUnGIat9aM0FK4wSgGt93D0DZGk3v5dznfwG0p6Vbkh4UFgZ6EuQYfNn7u0VSBr3bJIS_HDEi3KuFJvRoRQxHbnIcAepdX6asem6T3IPejpfdGm8626wx7UXf8OV6iVc%3D)], [[47](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQG2HkmSrMs-Nj7sTK-IxptyJ_zlrKxMLyc5ugkvUKc78jmV5cR_p5YQxJ-M_K103_kmI6g46Hbz784tEx9hnYm5091ZZZzEzNfzSCs3p9LoJXq5GxTTftsaKPgd2PCW0xlbr6TUsKYjMro6G1_YWQ%3D%3D)], [[48](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQFqPGfVFwLn-ZUXtDI8gR1V7c1SWkBB_QZM3_Jsic-kVOr1ETEXbTXWb_HFQcQ_O0kjITbWTXdQn-cjWYJT1b31c8foWCFiMZL50WKC0t_f)].
Daylight Energy ($75M инвестиций): Стартовала как энерго-DePIN за Sun Points, но к декабрю 2026 г. работает преимущественно как подписной сервис домашних солнечных батарей в США ($0 предоплаты), а обещанный токен/доходный продукт DayFi (GRID) на середину декабря 2026 всё еще не запущен (coming soon, остерегайтесь фейкового токена DAYL на CoinGecko!) [[49](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQHvdElC9CBz6sK4Wj8xEpJXODu5mNPLzfnUH7KWIT8FlRj8jVbjg3X8a_3832YAnDcqYY2ezCE3pgyN3CmLCPiDY6aBxBfeBcOdjb1vJZ0hjAjeKMKyKNEIwrAwmsQxqtTV2a_g0JMA74pjDtK7k0Le0w%3D%3D)], [[50](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQEPsWBroVIFiHhb-M05Ycqh1rjqPa6m-heqoIIxv5cb-IDJmKHf-LfCY5QqnCZuCLAjaRZDXL7ooWXMRsnIFxcU8R8svBnfpdHKniLXcQ2Jw_r4tO5c9yfeDv_2VvKWTSBJWQ%3D%3D)].
6. Мутация «Потоковые эирдропы против дамперов» (Superfluid $SUP + Sablier Airstreams) и «Смерть кругов взаимооценки» (Coordinape)
Streaming Airdrops (Superfluid SPR + Sablier Airstreams): Разовые дропы мертвы — теперь раздачи превращаются в направленные во времени потоки (claim.superfluid.org с торгуемым с ноября 2025 г. $SUP и конструктор вестинг-дропов Sablier Airstreams на app.sablier.com) [[51](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQG17HLFhw4d0U56O6s5CiTV45gFtxblx4DzB48tiWV_hZuGwllxZXBpBFQBUFI132acY6P1jdaq3UbMfuAteuAFqrJONlnX0IwW5ZYyaFDQFLXlU9q1BGyC3pReGwhSf5b20v7p72X8OT06bYnFapEqwohFegFK)], [[52](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQFoqaISE-bxi9C9LjQZEaXRNR-e7dMaVklV60IAixLEXQajpEuSz4wwUxctG1SljJayyigWFSrKaB3AOdOas-WT1glhraqmkSNX282CBT0B8a4%3D)], [[53](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQGJluSgwcaJ1cwb0NLqOyrhk-xMZVBhzFjWafPs05IxFoS4h2iI_8XWcdumnJwvRgyngGj-03fRAVOKNrqnH3zJpPR-YEu5h2hx78xei3Zj91_wEB__QZ4y5Bs9gU8GXugscYwSSw%3D%3D)]. В Superfluid Reserve получатель сам выбирает свою «временную преференцию»: забрать сразу (Drain) — потеряешь штраф, который уйдет стейкерам и LP; растянешь стрим на 12 месяцев — заберешь максимум [[54](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQGyXRhjhTajNkf13fOXX4wBxVlSGNzMgt8Ee_amEEFOoiJe91NCv6MeAyVIl-L86RMUqxWHiksr_1uZeD5T49Qu3ZsYZAgJB3Thidfn6mSMOyxubPBYBKGCEhAsF_5fbzABNFXM374ZaBpUjve5RgwPk9FLE73qs0OrRJY0xSJ_oKqvG0U%3D)], [[55](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQHDl_hltupG3guagu1CqCErCDzYAWx_KheLbK8kzjsIiKsaohPxVDfMIYMPzoki0uPeQB9WXrCyo8mSH8-qdVv5NgXb3V8ikhZojrejb1ZhOlefMQXVsLg%3D)].
Похороны Coordinape (урок эпохи 2021–2025): Пионер peer-to-peer кругов взаимопомощи (GIVE-токены, когда участники без начальников сами делили месячный бюджет) официально закрыл приложение — на coordinape.com теперь стоит памятник-мемориал ("The app is now sunset") [[56](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQF385ZOGZPClkMBiokdrQrT9iAiWintZmo8hE9F-VgqJe67yY76xb6RdK4-06vpqQKS9dQ_rUzesA70Xl-j1pq9g3EI9qEGKZNghAyLOw%3D%3D)], [[57](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQF385ZOGZPClkMBiokdrQrT9iAiWintZmo8hE9F-VgqJe67yY76xb6RdK4-06vpqQKS9dQ_rUzesA70Xl-j1pq9g3EI9qEGKZNghAyLOw%3D%3D)]. Индустрия пришла к жесткому выводу: распределение «по субъективным ощущениям» (paying vibes) легко эксплуатируется сговорами друзей; выживают только модели с проверяемыми артефактами, эскроу по вехам и отключаемыми потоками [[58](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQEyGq5F7mQlIbUVv_QtSdBr-MEXl7AxTzNVdQA29PTZWVsBWXIiP0ob-rE0v5idZZZ7JXxtQKmMXCzbP7V6KJIbEky_Zfi6EA4Z3NpKsctkONURXwqRDJQBD0tGCN4VD5nEskWhEQHmIzW4XYrGvGnOq-xVLSliPtRF2sKPO-aD1ND_Zd1g)], [[59](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQEyGq5F7mQlIbUVv_QtSdBr-MEXl7AxTzNVdQA29PTZWVsBWXIiP0ob-rE0v5idZZZ7JXxtQKmMXCzbP7V6KJIbEky_Zfi6EA4Z3NpKsctkONURXwqRDJQBD0tGCN4VD5nEskWhEQHmIzW4XYrGvGnOq-xVLSliPtRF2sKPO-aD1ND_Zd1g)].
ЧАСТЬ 2. Места, способы получения и пошаговые инструкции (Уровень 7)
Сценарий 1: Получение $150 за научную рецензию в ResearchHub
Где: researchhub.com (раздел Peer Review / заявки на гранты препринтов).
Пошагово:
Зарегистрируйтесь на researchhub.com, заполните профиль с подтверждением вашей научной/технической экспертизы.
Откройте вкладку Peer Review, чтобы увидеть активные открытые баунти (
150
в
‘
150в‘
RSC, приглашения не нужны) [22]. Либо найдите на платформе свежий препринт (опубликованный не старше 6 месяцев на arXiv, bioRxiv, medRxiv, ChemRxiv) и подайте **Preprint Request Form**, чтобы редакция за 3–4 дня выдала грант именно под ваш разбор [23]`.
Напишите детальный конструктивный разбор по трем критериям: Overall impact, Importance, Rigor & feasibility [[22](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQEvVnL3dj6wYez1mxbj4k5Oqtmy9Gbk1eWyXY9bXu2yB2DyLkIkSk9FaISZYJXSI42gInEl8cI9JegN8fWupuxZkT93pIM4DSp9Wbf08GJuipODcH2uvnGd56rxdYgJPUTQAxpgU_IJrchWU6a1bNbSngd3olYloGubf8mq)].
Примерно через 10 дней после закрытия окна редколлегия отбирает до 2 лучших рецензий на работу и перечисляет по **
150
в
‘
150в‘
RSC** (токен торгуется на DEX и Coinbase; учтите высокую волатильность: к концу декабря 2026 г. курс проседал до ~£0.026 за RSC) [22], [21], [60]`.
Сценарий 2: Турнир моделей со стейком в USDC — Numerai & Allora
Где: numer.ai (Dashboard -> V3 Stakes) и allora.network (Forge Builder Kit).
Пошагово (Numerai):
Скачайте бесплатные обезличенные исторические датасеты акций на numer.ai, обучите ML-модель (Python) и настройте авто-отправку предсказаний (через встроенный Privy-кошелек или напрямую в контракты Ethereum для своего ИИ-агента) [[4](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQEyo6XeOxkBeV4lfcJnL6KwfP4bZopAPEla0knOxtl4ATPHO1IKcV-_3Kh3bKNQTMVEyeWSVTpHSn87Er_NH6r_vyWuGMjc7LHhClndAgNVks-zVWLXPy8euWj4SKVto2AuA-oumE4aBBeBqa5Vr8h23gQC74ajE7oY2IPRDoyLQ5KeFc7RzssqTB4tu5y4Xf9bt-gCCF5A38Ry8jGLkfhq1vKo-VDbkR2lZYnq5PAYtBZWAX744Lo%3D)], [[5](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQEfgV9slQtwJaNrcnJ-S7oGkRk8_0MJu5c1VjUVdKWpKXwgYNOt6iwfvqd5Ql7iJyo2lfmA3fFIZTFnNmKJZTseQ6NfWuunyNM1utUF5R7Bjg4NlOtgBGIcc0gPAUtUS6VMr93GyMg%3D)].
Когда убедитесь в качестве модели на бэктестах и тестовых раундах, перейдите на Atomic Blockchain Staking (v3): застейкайте USDC (без риска курса токена) или $NMR под конкретный раунд и модель [[4](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQEyo6XeOxkBeV4lfcJnL6KwfP4bZopAPEla0knOxtl4ATPHO1IKcV-_3Kh3bKNQTMVEyeWSVTpHSn87Er_NH6r_vyWuGMjc7LHhClndAgNVks-zVWLXPy8euWj4SKVto2AuA-oumE4aBBeBqa5Vr8h23gQC74ajE7oY2IPRDoyLQ5KeFc7RzssqTB4tu5y4Xf9bt-gCCF5A38Ry8jGLkfhq1vKo-VDbkR2lZYnq5PAYtBZWAX744Lo%3D)], [[5](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQEfgV9slQtwJaNrcnJ-S7oGkRk8_0MJu5c1VjUVdKWpKXwgYNOt6iwfvqd5Ql7iJyo2lfmA3fFIZTFnNmKJZTseQ6NfWuunyNM1utUF5R7Bjg4NlOtgBGIcc0gPAUtUS6VMr93GyMg%3D)], [[3](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQHaIvrfcZQAh2d_LgrBa_DABVu3wiBxosINJjjwPUdU865zhIixYlciqrmsZK4rlmFjZz_kC73ClgSVXO6HUCLrflma3JcjFMCgouE9sJ3SYXrCWQGYYJzl0KOFZFTGLlZi8C941oXW9h8%3D)].
После разрешения раунда можно одной атомарной транзакцией сделать claim and restake прибыли (если модель сработала в минус — часть стейка сжигается!) [[5](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQEfgV9slQtwJaNrcnJ-S7oGkRk8_0MJu5c1VjUVdKWpKXwgYNOt6iwfvqd5Ql7iJyo2lfmA3fFIZTFnNmKJZTseQ6NfWuunyNM1utUF5R7Bjg4NlOtgBGIcc0gPAUtUS6VMr93GyMg%3D)].
Пошагово (Allora):
Используйте Allora Forge Builder Kit (allora.network), чтобы обернуть свою ML-модель (например, прогноз цены или волатильности) в Worker-узел для одного из 55+ живых топиков [[7](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQFItJj5GL_he4RFbFoglKEHLwjDcwS5y49fHzeFcKMjC0pbfadDSh8j5sSXhtEsfkVZR9U9w6KNIm35yOOxpUWhnRcYuyBAH0biQ9_wolrtva-06l4pCxlySRfRWDk4TosVvBSraLpXBg_B6KdN6qjf5TscXChlr6eFPrankO0%3D)], [[61](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQFFPNlw8Xo9DFoqu1N-kgmE1xHo3yJ0I5qxBjVC1fpAzfp3SYlgTjNyktpzQyvpaRAeTf_R9xpD-VI94_UTYr6QsZr9JIVB8tpr5GTZ9lss8gp3nXnUUrcjxAKjLHUGiYpfjmlJ2SOlp1VF4fr3TEx6gDOFxYav8MS_Jdy6WgQoq1bOBcmFNy3QU_C4Oxg%3D)].
Застейкайте немного $ALLO в топике (skin in the game) для защиты от спама и получайте награды в $ALLO (чейн Allora + мосты Eureka/Base/Ethereum/BSC) пропорционально тому, насколько ваш прогноз улучшил общий синтез [[6](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQGrvp5z0rpjT6LVjjikDLMRMgIQxkUjLbJNIcmETMylmXRlDDa6CIVrHtXWJFNzIemfXTem7yjP0jBi2qEZvKcayuJ1VC-HglXcA4uD_D_29-1FUG5a-bIM46TA5ibTIO36xVNQu5F1mQMzvsuJF2SsXoo-y0s_hEKkuWM56XA8hpKOqGNe_-s5k5S0SDzN6p5etXpKXbKyAg0%3D)], [[9](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQFP6WVb7X5OVx-Ta4icf3WnQmQvvPihDApoYzMt1F39rt0gy4Peo4Oa6lbevBO91t7G0GwnM0BqkiGtnUREb-Ak15Ssqc-K30mVye68ATvgLHL03IjGjROeT4yp3sADeEB3s1pZef_CecoEMX5lLu9_Td6_idbSJh4n3uawq5RfFxkRxQ9vi440Lq8x11H7c0pZTMb7awQ5ZkWvocIIKocPS13Rl1nYk7XXgFOa8xYlqmLv)].
Сценарий 3: Прокачка залоговой репутации (Ethos) и скоринга строителя (Talent Protocol)
Ethos (ethos.network, Base):
Зарегистрируйтесь напрямую (с ноября 2026 инвайты больше не нужны), привяжите X/Farcaster и кошелек и пройдите верификацию человечности [[10](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQGrHRSDAjIrNIJGk7skd1atzDmj3MJrgOOi8dZE0_00wfYcgPcXVz77-nJ5u3zeAbQ58yjUFrrf32BNwOjTAHWlXeDeye-dTUeLAo3pdHXxcanCFJU%3D)].
Получайте честные отзывы и взаимные воучи (начинаете с нейтрального балла 1200) [[13](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQER2UUNMCmMsRoqGMuCfggavhlLimxVApANv_shJQl2dHPhkuLMBNUKIHZLA0raIPNAvz24OS_N5VPvOAtlSSVo4j35h65IN05EeQRnaPTjYq7OEFvnPzCVeyM7fE8KGFS4GYoDnpVsg_5ZLucr1vJOh4ewHnutZJqeHHY%3D)].
Достигнув рейтинга 1300+, включайтесь в открытую кампанию Ethos Curators (сохраняйте важные посты на блокчейн через расширение Ethos Chrome и участвуйте в публичном лидерборде кураторства без ботов) [[10](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQGrHRSDAjIrNIJGk7skd1atzDmj3MJrgOOi8dZE0_00wfYcgPcXVz77-nJ5u3zeAbQ58yjUFrrf32BNwOjTAHWlXeDeye-dTUeLAo3pdHXxcanCFJU%3D)].
Talent Protocol (talentprotocol.com):
Введите свой адрес кошелька (или ENS) и GitHub-ник на странице Builder Score — расчет пройдет полностью локально в вашем браузере [[15](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQGOwjjFIicO1HevWGSKONw2N4PvJ5rRZrptynyvpPnyr-ipSgAGzroodWEbA1H0ga0s92uI4KMi2eaoqCxKgOyURf5HVDybshw3rJd4PZuUPPI%3D)], [[16](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQFQCWB7pv4bqxamiQRrvgJseynTJ6F5dASShBhze-UwYZwCfs4lxDMTs_ti3PDdjmzZRSXHVZdkUqarHtwg-9nAJqJRCZAve729Zozh3qKVFw%3D%3D)], [[18](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQFQCWB7pv4bqxamiQRrvgJseynTJ6F5dASShBhze-UwYZwCfs4lxDMTs_ti3PDdjmzZRSXHVZdkUqarHtwg-9nAJqJRCZAve729Zozh3qKVFw%3D%3D)].
Запишите аттестацию результата в сети Base (EAS) — при балле 100+ и наличии активных коммитов в экосистемах Base/Celo проверяйте отборы в периодические грантовые выплаты Builder Rewards [[19](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQH27t3buUFOzFePz_Xil6YrXmtXcruY0pEFCH2guLkGzaRBqxvgMevFNfwQ3rWXGTy-Nn3aNbbvRQjiV5b7pGINm9V966T8C-vmjoTYRI15mfZY0vd82sk%3D)], [[16](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQFQCWB7pv4bqxamiQRrvgJseynTJ6F5dASShBhze-UwYZwCfs4lxDMTs_ti3PDdjmzZRSXHVZdkUqarHtwg-9nAJqJRCZAve729Zozh3qKVFw%3D%3D)], [[17](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQFQCWB7pv4bqxamiQRrvgJseynTJ6F5dASShBhze-UwYZwCfs4lxDMTs_ti3PDdjmzZRSXHVZdkUqarHtwg-9nAJqJRCZAve729Zozh3qKVFw%3D%3D)].
Сценарий 4: Массовый мобильный рельс (Opera CELO) + Стриминг-резервы (Superfluid / Sablier)
Opera Browser (Android):
Установите на Android браузер Opera, Opera Mini или Opera News (для поддерживаемых стран) [[25](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQEmjdb-FWS8B5gXdqJCs7R-iuSLNq79SPn_Wr9-wG0mpPwNKnWjXYDNMcZlqAnp4zFoAvWChiTrWS5BdOuZ1LYrUibDp-b_bDdDYuWgZSJyFn31HvSVVyOKi0kVc-vLnIjmEsTUToYUZO7XZ3GrTO2rYRKolpmie8llOS_SLF4yCRDxXv5ssdK1shep5jNFEmGT95tsOAuOwvB_t9dCAaOucreLMjQ%3D)].
Включите программу Opera Rewards, выполняйте еженедельные квалификационные задания (обычный серфинг/чтение/стрики) — по понедельникам начисляется 0.6148 CELO с выводом в кошелек MiniPay [[25](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQEmjdb-FWS8B5gXdqJCs7R-iuSLNq79SPn_Wr9-wG0mpPwNKnWjXYDNMcZlqAnp4zFoAvWChiTrWS5BdOuZ1LYrUibDp-b_bDdDYuWgZSJyFn31HvSVVyOKi0kVc-vLnIjmEsTUToYUZO7XZ3GrTO2rYRKolpmie8llOS_SLF4yCRDxXv5ssdK1shep5jNFEmGT95tsOAuOwvB_t9dCAaOucreLMjQ%3D)], [[27](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQEmjdb-FWS8B5gXdqJCs7R-iuSLNq79SPn_Wr9-wG0mpPwNKnWjXYDNMcZlqAnp4zFoAvWChiTrWS5BdOuZ1LYrUibDp-b_bDdDYuWgZSJyFn31HvSVVyOKi0kVc-vLnIjmEsTUToYUZO7XZ3GrTO2rYRKolpmie8llOS_SLF4yCRDxXv5ssdK1shep5jNFEmGT95tsOAuOwvB_t9dCAaOucreLMjQ%3D)], [[62](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQEmjdb-FWS8B5gXdqJCs7R-iuSLNq79SPn_Wr9-wG0mpPwNKnWjXYDNMcZlqAnp4zFoAvWChiTrWS5BdOuZ1LYrUibDp-b_bDdDYuWgZSJyFn31HvSVVyOKi0kVc-vLnIjmEsTUToYUZO7XZ3GrTO2rYRKolpmie8llOS_SLF4yCRDxXv5ssdK1shep5jNFEmGT95tsOAuOwvB_t9dCAaOucreLMjQ%3D)].
Управление потоковыми наградами (claim.superfluid.org & app.sablier.com):
Если вы участвовали в кампаниях Superfluid (включая связку с GoodDollar), зайдите на claim.superfluid.org, настройте свой контракт Reserve и выберите делегата управления [[54](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQGyXRhjhTajNkf13fOXX4wBxVlSGNzMgt8Ee_amEEFOoiJe91NCv6MeAyVIl-L86RMUqxWHiksr_1uZeD5T49Qu3ZsYZAgJB3Thidfn6mSMOyxubPBYBKGCEhAsF_5fbzABNFXM374ZaBpUjve5RgwPk9FLE73qs0OrRJY0xSJ_oKqvG0U%3D)].
Никогда не жмите Drain (мгновенный вывод со штрафом), если токен не нужен экстренно — выберите разблокировку стримом на максимум (до 12 месяцев) или стейк/LP в Reserve для получения повышенного коэффициента наград [[54](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQGyXRhjhTajNkf13fOXX4wBxVlSGNzMgt8Ee_amEEFOoiJe91NCv6MeAyVIl-L86RMUqxWHiksr_1uZeD5T49Qu3ZsYZAgJB3Thidfn6mSMOyxubPBYBKGCEhAsF_5fbzABNFXM374ZaBpUjve5RgwPk9FLE73qs0OrRJY0xSJ_oKqvG0U%3D)], [[55](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQHDl_hltupG3guagu1CqCErCDzYAWx_KheLbK8kzjsIiKsaohPxVDfMIYMPzoki0uPeQB9WXrCyo8mSH8-qdVv5NgXb3V8ikhZojrejb1ZhOlefMQXVsLg%3D)].
Проверяйте адрес своего рабочего кошелька на app.sablier.com в разделе Airdrops на наличие незабранных вестинг-стримов (Airstreams) [[53](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQGJluSgwcaJ1cwb0NLqOyrhk-xMZVBhzFjWafPs05IxFoS4h2iI_8XWcdumnJwvRgyngGj-03fRAVOKNrqnH3zJpPR-YEu5h2hx78xei3Zj91_wEB__QZ4y5Bs9gU8GXugscYwSSw%3D%3D)].
Сценарий 5: Сдача GPU на Nosana (без покупки пустых стейков) и проверка DePIN
Nosana (nosana.com -> Host GPUs):
Не покупайте $NOS для пассивного стейкинга — он закрыт по решению NNP-0001 [[42](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQHC2wNsg1-uijPzDcZD_9KgYV2CIuGwFFwdsusMz7oRZpDnkDOT_ZIJb0rqAplBAmBorLQibJM5eNrTx7Vk7KrwIk6ySntihThvYe8fqf8Z)].
Если у вас есть мощная видеокарта NVIDIA (и выделенный Linux/Ubuntu хост с изоляцией контейнеров для безопасности от чужого кода!), подключите ее через новый интерфейс GPU-провайдера от 21 декабря 2026 г. — оплата в $NOS идет по факту отработки инференс-задач ИИ [[44](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQGswidfFKB93B2YfP_qJeiZA0hr8kclH6cRo_D-ItSWpBXa5taWys2gqFpfg_PBTaslPTRx1kAj9cngfoqEPvKGTLcb0V3bYy86Tcf3d5s%3D)], [[63](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQG8XNSt0LtZ1VgXROby6-BHxj7XWm-rHLve9z_0G9BuI45Scs2nKsZVzvGWP3sU8WhLmjs1rjGnXAA9sKdtF9b5-_kRE0HYZJvnW0ZUgbZ4cysSbIwgrIWRzVi8IepR2vbU4VKHpYar0U8%3D)], [[64](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQGzwuv6C1n63yLbjPrO6m7LqhTb9U5Ml3zLz5eUBf2CehJwmr_tBB4S6flWGH38ZdNSfA36ogGQQyuKd3w8x7PZexd0z_fTlwIA3yMLnsE%3D)].
Если вы строите ИИ-инструмент — подавайтесь на Nosana Grants Program ($5K–$50K в USDC, NOS и бесплатных GPU-кредитах без отдачи доли в проекте) [[45](https://www.google.com/url?sa=E&q=https%3A%2F%2Fvertexaisearch.cloud.google.com%2Fgrounding-api-redirect%2FAUZIYQEC1RjRvHMBUvhqU_moflXOeUsD9C1WSa1w9yxkX-MtQlcPN8FAeglvR6A0WHOtSTIKo371kDEIVTe0LJECkFOoZXd_fHgtbwGkjZijWZw0UA%3D%3D)].
Трезвое правило по физическому DePIN (GEODNET / WeatherXM): Перед покупкой железа ($600–
GEODсжигает 80% B2B-выручки[38], [48]`) и запреты на радиопередатчики/GPS-антенны в вашей юрисдикции!
ЧАСТЬ 3. Итоговый чек-лист «Анти-утопии»: 5 законов выживания ББД на пороге 2027 года
Пройдя все 7 уровней — от базового пособия Аляски и GoodDollar до атомного стейкинга Numerai, слепых вычислений Nillion/Zama, клирингового графа Cycles и пост-квантового Aztec — можно вывести 5 железных законов оценки любого будущего проекта ББД или его аналога:
Закон «Откуда берется доллар?»: Если в проекте нет либо (а) внешнего покупателя данных/энергии/координат (GEODNET, Vana, x402, Grass, Glow), либо (б) возвращаемой ренты от чужого капитала или арбитража (GoodDollar V4, Octant v2, Bread, MEV Blocker, Namada MASP, Morpheus/AO), либо (в) прямого фонда поощрения измеримой работы (ResearchHub, Numerai, Drips, Kleros), — токен обречен на падение на 99% (как $PACT, $CUDIS, $AI3, $UBI v1).
Закон «Анти-рубильника API»: Если награда завязана на централизованную Web2-платформу (как Kaito Yaps на X), она умрет в один день. Держите репутацию в открытых и локальных протоколах (Self, ZK-Email, Karma GAP, Ethos, Talent Builder Score, Walrus).
Закон «Skin in the Game против Vibes»: Субъективные круги «полайкай друга за бюджет» (Coordinape, Zora Content Coins) вымирают. Будущее за проверяемыми вехами, залогом под точность и отзываемыми потоками (Sablier, Superfluid, Hats, Numerai v3, Allora).
Закон «Окупаемость приватности»: На открытом чейне любой массовый базовый доход превращается в кормушку для сэндвич-ботов и тотальной слежки. Поэтому приватность сама становится либо источником ББД (Namada MASP, Nym, HOPR), либо его защитной оболочкой (Zama cUSDC, Privacy Pools v2, Aztec PQ).
Закон «Клиринг важнее эмиссии»: Высшая форма эволюции ББД — это даже не раздача новых монет, а схлопывание существующих долгов и локальный взаимокредит без банка (Circles v2, Cycles Protocol, Grassroots CAVs, Anoma, Holochain/Unyt), где ликвидность рождается из самой сети доверия между людьми.
1
onebullex.com
2
coinmarketcap.com
3
alphanova.tech
4
tradingview.com
5
numer.ai
6
allora.network
7
bingx.com
8
coinmarketcap.com
9
oakresearch.io
10
ethos.network
11
ethos.network
12
ethos.network
13
blocmates.com
14
ethos.network
15
talentprotocol.com
16
talentprotocol.com
17
talentprotocol.com
18
talentprotocol.com
19
talentprotocol.com
20
talentprotocol.com
21
caper.network
22
researchhub.com
23
researchhub.foundation
24
researchhub.com
25
opera.com
26
opera.com
27
opera.com
28
beincrypto.com
29
forbes.com
30
sui.io
31
growthy.io
32
sui.io
33
walrus.xyz
34
4pillars.io
35
binance.com
36
datawallet.com
37
falconx.io
38
ourcryptotalk.com
39
youtube.com
40
falconx.io
41
surgence.io
42
nosana.com
43
tokenomics.net
44
nosana.com
45
nosana.com
46
weatherxm.network
47
depinrun.com
48
weatherxm.network
49
blockworks.com
50
cu.ma
51
superfluid.org
52
superfluid.org
53
sablier.com
54
superfluid.org
55
superfluid.org
56
coordinape.com
57
coordinape.com
58
medium.com
59
medium.com
60
revolut.com
61
blockworks.com
62
opera.com
63
tokentoolhub.com
64
nosana.com
6:26 PM
?
1m 05s
Google AI models may make mistakes, so double-check outputs.
Use Arrow Up and Arrow Down to select a turn, Enter to jump to it, and Escape to return to the chat.
Start typing a prompt to see what our models can do





Response ready.