# خريطة مشروع FER3ON الكاملة (PROJECT MAP)

- **النسخة الأساسية:** فرع `main` عند الكوميت `3d13fdd` — نسخة 11 ديسمبر 2026، وهي نفسها اللي شغالة على الحساب التجريبي 117001981. جواها: الهارنس (`replay_backtest/`)، وH1 stop/target لـ SMC و IMPULSE_RETEST، وV2 لبوابة SMC، وإصلاح سلّم الأهداف عند أقل لوت، وFER3ON_PLUS2، وإصلاحات 11 ديسمبر (إدارة المراكز كل دورة + عقد الأمر المعلق).
- **تاريخ بناء الخريطة:** 3 ديسمبر 2026. اتحدّثت على `main` في 10 ديسمبر عند `82fe276`، واتراجعت تاني سطر بسطر على `3d13fdd` في 11 ديسمبر بعد تلات كوميتات: `116c827` (ملفات `docs/ai/` بس، مفيش كود)، `a1c910f` (`main.py` و`core/trade_executor.py` و`core/position_manager.py`)، `3d13fdd` (`core/position_trailing.py`).
- **الفروع على الريموت:** تلاتة بس — `main` عند `3d13fdd` | `h1-stop-target-2026-12-10` عند `b7ee08b` (مدمج في main) | `live/test-2026-11-30` عند `acc9370` (مرجع متوقف). 12 فرع تاني اتقفلوا في 10 ديسمبر.
- **عدد الملفات:** 511 ملف، منهم 357 ملف بايثون (الزيادة 5 ملفات `docs/ai/` اللي نزلت في `116c827`). كل ملفات الكود والوثائق مفهرسة هنا؛ الـ 50 ملف بيانات تشغيلية متجمعة سطر لكل مجلد.
- **إزاي تقرأ الخريطة:** كل ملف ليه سطر قصير: بيعمل إيه، ليه موجود، ومتصل بإيه. أرقام الأسطر (`ملف:سطر`) اتأكدت من الكود على `3d13fdd` وقت التحديث، مش من ذاكرة.

---

## 1. رحلة الصفقة من التيك لحد الأمر (how a trade happens)

الحلقة الرئيسية في `main.py` (5627 سطر) بتلف كل `CHECK_INTERVAL = 60` ثانية (`core/settings.py:599`):

1. **قراءة السوق:** البوت يقيس نضافة التيك ويحدّث فرق توقيت السيرفر (`_observe_tick_freshness`, `_refresh_mt5_utc_offset`).
2. **إدارة الأوامر المعلقة:** `cancel_invalidated_smc_pending_orders` يلغي أي Limit order لـ SMC بطلت شروطه.
3. **الاستراتيجيات المستقلة بالترتيب:** `_run_impulse_retest` (`main.py:1746`) ثم `_run_tsm` (`main.py:2769`) ثم `_run_fer3on_plus4` (`main.py:3669`). كل واحدة بتبني مرشحها من شموع M15 المقفولة، ولو فيه مرشح بتعدي على البوابات (سبريد، كولداون 200 ثانية لكل استراتيجية، حد الصفقات في نفس الاتجاه، حارس الخسائر المتتالية، الرصيد، تقييم المخاطرة) وبعدين تنفذ. **و`_run_fer3on_plus2` بقى جزء من main نفسه (`main.py:2243`)، مكانش كده وقت ما الخريطة اتكتبت.**
4. **المسار الرئيسي (SMC/DAILY):** `_build_live_snapshot` (`main.py:989`) يبني تحليل السوق كله (ريجيم، ستراكتشر، سيولة، شموع) ويسأل `check_smc_entry_sequence` عن تأكيد SMC (`main.py:1272`). لو SMC مش مؤكد يرجع `ready=False` بسبب مثل `SMC_ENTRY_NOT_CONFIRMED`.
5. **الراوتر:** `_select_strategy_snapshot` (`main.py:1657`) يجرب DAILY كبديل لو شروطها اتحققت، وإلا يسجل `DAILY=NOT_SELECTED:ROUTER_CONDITIONS_NOT_MET` (`main.py:1689`).
6. **إدارة المراكز المفتوحة بتشتغل كل دورة، قبل بوابة الجاهزية** (`main.py:4231-4257`): `manage_open_positions` بترجع قرار لكل مركز مفتوح، و`_log_position_management` (`main.py:3928`) بتطبع سطر واحد `[POSITION_MGMT] cycle=... open=... | #تذكرة استراتيجية الاتجاه SL قبل->بعد action:reason`. السطر بيتطبع حتى لو الوقف ما اتحركش، وبيقوالك السبب (`STAGE1_WAITING_FOR_1R`، `STAGE2_NO_IMPROVEMENT`، `SMC_WAITING_FOR_TP1`، `ORDER_BLOCKED`، `NOT_BOT_MANAGED`). ولو المدير رجع `ok=False` بيتطبع `POSITION_MANAGER_DEGRADED` والحلقة تنام. **الترتيب ده جديد (11 ديسمبر):** قبل كده كانت الإدارة بعد البوابة، فأي دورة مفيهاش مرشح كانت بتطبع `V3+++ skipped` وتعدي، والصفقة المفتوحة تفضل من غير break-even ولا تريلينج لحد ما تظهر إشارة دخول جديدة. تقييم الدخول نفسه لسه بعد البوابة.
7. **لا مرشح؟** يطبع `V3+++ skipped: السبب` (`main.py:4257`) وينام للدورة الجاية. **ملحوظة مهمة:** كل حراس الدخول (منهم حارس الخسارتين) بيشتغلوا بعد النقطة دي بس، يعني سكوتهم في اللوج مش معناه إنهم مش مفعّلين — لكن إدارة المراكز بقت قبلها.
8. **فيه مرشح؟** بوابات التنفيذ بالترتيب: حد الاتجاه الواحد `MAX_SAME_DIRECTION_POSITIONS`، حارس الخسائر المتتالية `evaluate_loss_pause` (`main.py:1972/2466/2970/3346`)، قراءة الرصيد، `sync_portfolio_equity`، قرار المخاطرة `evaluate_risk` من `core/portfolio_risk_authority.py`، تثبيت الوقف والهدف `core/sl_tp_finalizer.py`، وأخيراً `execute_trade` في `core/trade_executor.py` اللي يبعت الأمر لـ MT5.
9. **بعد التنفيذ:** `trade_logger.log_trade` يكتب الصفقة في `data/history/trades.csv` و `data/memory/ai_memory.csv`. وبعد الإغلاق، `core/mt5_history_sync.py` يقرأ الـ deals من MT5 ويطابقها ويكمل الأرباح والتوقيتات (ومنه `date_source=MT5_DEALS`).
10. **الأمر المعلق (Limit) بعقد واحد:** `submit_pending_smc_order` (`core/trade_executor.py:212`) بيعدّي النتيجة على `as_order_result` (`core/trade_executor.py:191`) عشان كل حاجة تقرا بنفس الشكل (MT5 بيرجع named tuple، والأمر المعلق بيرجع dict). و`PLACED` بتيجي من حالتين: السيرفر رد `TRADE_RETCODE_PLACED`، أو رد `TRADE_RETCODE_DONE` من غير `deal` — يعني الأمر اتحط على الكتاب ومفيش تنفيذ. `DONE` بمعنى صفقة حقيقية بس لما يكون فيه `deal`. وانتهاء الأمر المعلّق بيتحسب من ساعة السيرفر (`tick.time`) في `_pending_order_expiration` (`main.py:794-811`، وبيتستخدم في `main.py:983`) مش من UTC.
11. **التقرير الدوري:** كل دقيقة `_print_minute_report` يطبع حالة الاستراتيجيات الست (`main.py:405-412`: SMC, DAILY, IMPULSE_RETEST, TSM, FER3ON_PLUS4, FER3ON_PLUS2).

---

## 2. حديقة الاستراتيجيات (الجدول الكبير)

| الاستراتيجية | المحفز (trigger) | الإيقاع المتوقع | البوابات (gates) | مكانها |
|---|---|---|---|---|
| **SMC** | sweep + BOS + إعادة اختبار مؤكدة عبر `check_smc_entry_sequence`، درجات A/B/C (`core/smc_entry_engine.py`)، دخول Limit على سعر إعادة الاختبار. ومن 4 ديسمبر بوابة V2 بتقبل كمان الزون اللي رجع لها السعر بدون توافق مع الفريم الأكبر وبدون sweep وتسميه `UNALIGNED` (`core/smc_entry_engine.py:325-328`) | متغير، تاريخياً الأكثر نشاطاً | تأكيد الدخول، حد السبريد، الكولداون، حارس الخسارتين، المخاطرة، والـ kill switch عليه بالتحديد (`KILL_SWITCH_STRICT_EXEC_GRADE_STRATEGIES={"SMC"}`، `settings.py:582`) | `SMC_RUNTIME_ENABLED=True` افتراضياً (`settings.py:661`)؛ الوقف والهدف بقوا من سوينج H1 منذ 10 ديسمبر (`main.py:1132-1150`) |
| **DAILY** | إعداد يومي من شموع D1/H4 (`core/daily/signal.py` + `core/daily_macro_engine.py`) | منخفض | يدخل فقط كبديل من الراوتر لو SMC مش جاهز أو موصى به بثقة ≥ 0.7 (`main.py:1676-1689`) | `DAILY_RUNTIME_ENABLED=True` (`settings.py:1476`)؛ وقفه وهدفه ما اتلمسوش في تعديل H1 |
| **IMPULSE_RETEST** | شمعة M15 واحدة جسمها ≥ 1.5×ATR(14) + إعادة اختبار منتصفها في خلال 8 شموع + تأكيد إغلاق + RR ≥ 1.2 (`core/impulse_retest_strategy.py:15-24`) | ~0.9 صفقة/يوم في الريبلاي | مفيش فلتر اتجاه، سبريد ≤ 0.60، كولداون، حارس الخسارتين. من 10 ديسمبر: **الدخول لسه M15 والوقف بقى من سوينج H1** (`main.py:1815-1830`) | `IMPULSE_RETEST_RUNTIME_ENABLED` (`settings.py:644`)؛ **مجمّدة بأمرك، لا تُمس** |
| **TSM** | زخم 48 شمعة M15 + CHOCH مؤكد (سكور ≥ 0.70) + إعادة اختبار بسماحية 0.25 ATR + إغلاق M5 تأكيدي (`core/tsm_strategy.py`) | منخفض (5 صفقات تاريخياً) | انحياز H1/D1 معاكس يلغي الإشارة (`docs/TSM_STRATEGY.md`)، ثم نفس بوابات التنفيذ | `TSM_RUNTIME_ENABLED` (`settings.py:648`) |
| **FER3ON_PLUS4** | إجماع: لازم إشارتين نشطتين على الأقل من (SMC, IMPULSE_RETEST, TSM, BOS) (`core/fer3on_plus4_strategy.py`) | نادر | `FEWER_THAN_TWO_ACTIVE_SIGNALS` يوقفه، وقف هيكلي من `core/structural_stop.py` | `FER3ON_PLUS4_RUNTIME_ENABLED` (`settings.py:654`) |
| **FER3ON_PLUS2** | نفس كاشف IMPULSE_RETEST حرفياً (`build_impulse_retest_candidate`) لكن فقط خلال يومين بعد inside bar يومية، وD1 معاد بناؤها من M15 (`core/fer3on_plus2_strategy.py`) | ~1.1 صفقة/أسبوع في الريبلاي (439 صفقة، +108R) | نافذة اليومين (`window_state`) + الوقف الهيكلي من M15 بدل وقف الاندفاع، الهدف زي ما هو | **بقى جزء من main** (`main.py:2243`، `settings.py:651`، ماجيك 10003) |
| **MICRO / SCALP** | استراتيجيات قديمة (تظهر في سجل الصفقات التاريخي: 31+16 صفقة) | غير مفعّلة حالياً | لا مسارات تشغيل لها في `main.py` | تاريخية؛ ملفات مساعدة باقية (`core/micro_trigger.py`، `core/scalp/` فيه `__init__.py` بس) |
| **RECOVERY / SURVIVAL** | أوضاع طوارئ لها ماجيك محجوز (`RECOVERY_MAGIC=6001`, `SURVIVAL_MAGIC=7001`، `settings.py:286-287`) | استثنائي | محركات `core/recovery_engine.py`, `core/survival_intelligence.py` | النسخة الأساسية |

الماجيكات المعتمدة (`settings.py:266-272`): DAILY=2001, SMC=4001, IMPULSE_RETEST=8001, TSM=9001, LEGACY_BOS=10001, FER3ON_PLUS4=10002, FER3ON_PLUS2=10003. الخريطة الكاملة في `core/trade_identity.py`.

**ثوابت المخاطرة اتغيرت في 10 ديسمبر:** `MAX_TRADE_RISK_PERCENT` بقى 36.5 (كان 10.0) و`MAX_TOTAL_OPEN_RISK_PERCENT` بقى 100.0 (كان 25.0) — `core/settings.py:116-119`. أي قراءة قديمة للسقوف دي مش صالحة.

---

## 3. الحُرّاس وملفات الحالة (guards & state)

| الحارس | ماذا يفعل | ملف حالته | مفتاح الكود |
|---|---|---|---|
| **حارس الخسائر المتتالية (LOSS_PAUSE_GUARD)** | بعد `LOSS_PAUSE_TRIGGER = 2` خسارة متتالية يوقف كل التداول لحد ما يظهر CHoCH أو BOS "جديد" (توقيع مختلف عن اللحظة اللي اتوقف فيها)، مع كولداون 300 ثانية. يعمل في كل الريجيمات (RANGING/VOLATILE/TRENDING/UNKNOWN) | `data/memory/loss_pause_guard.json` | `core/loss_pause_guard.py:249-268` للتفعيل و `:287` للفحص، الإعدادات `core/settings.py:381-385` |
| **حارس الخسارة اليومية** | يحسب PnL اليوم (UTC) مباشرة من MT5 deals + العائم، ويقارنه بـ 25% من رصيد أول اليوم | لا ملف؛ قراءة حية | `core/daily_loss_guard.py`، `MAX_DAILY_LOSS_PERCENT = 25.0` (`settings.py:118`) |
| **الـ Kill Switch لكل استراتيجية** | يقرأ صفقات آخر 168 ساعة من `trades.csv` ويوقف استراتيجية تخسر كتير أو تنفذ بدرجات وحشة (الصرامة الكاملة على SMC فقط) | `data/analytics/kill_switch_state.json` | `core/strategy_kill_switch.py`؛ بعد إصلاح التوقيت يتجاهل الصفوف `date_source=MISSING/UNRESOLVED` (`:118-120`) |
| **كولداون الصفقات** | 200 ثانية بين صفقتين لنفس الاستراتيجية | في الذاكرة فقط `_last_trade_time` | `TRADE_COOLDOWN = 200` (`settings.py:600`)، `main.py:270-273` |
| **حد الصفقات اليومي** | 50 صفقة حية في اليوم كحد أقصى | عداد في الذاكرة يتصفّر يومياً | `MAX_DAILY_TRADES = 50` (`settings.py:901`)، `core/trade_executor.py:96-130` |
| **حد الاتجاه الواحد** | صفقتان مفتوحتان كحد أقصى لكل رمز في نفس الاتجاه | قراءة حية من MT5 | `MAX_OPEN_PER_SYMBOL_DIRECTION = 2` (`settings.py:223`) |
| **حارس الـ Recovery** | كولداون بعد الخسائر مع إعادة دخول ذكية | `core/recovery_cooldown.py` | يقرأ أوقات الخروج السابقة |
| **الإغلاق الأسبوعي** | يمنع/يصفّي المراكز قبل إغلاق السوق الأسبوعي (الجمعة 22:00 بتوقيت القاهرة) | لا ملف | `core/weekly_close_manager.py`، و `is_weekly_market_close_blocked` في `loss_pause_guard.py` |
| **فلتر الأخبار** | يوقف التداول حول الأخبار عالية التأثير (UTC-aware) | `data/news_memory.json` | `core/news_filter.py` |
| **سقف المخاطرة الصلب** | سقف يومي + إيقاف طوارئ يدوي | حالة داخلية | `risk/hard_risk_cap.py` (`set_emergency_stop` / `is_trading_blocked`) |
| **حارس سقف الوقف (`SL-CAP-GUARD-1`)** | جديد 10 ديسمبر: لو الوقف هيكلي واتقصّ بسقف دولاري، الأمر بيترفض (`STRUCTURAL_STOP_WAS_CAPPED`). ولو وقف عادي اتقصّ، بيتطبع `SL_CAP_APPLIED` بالسعر الأصلي والمقصوص | لا ملف | `main.py:862-878` |
| **حماية الحساب** | بوابة fail-closed قبل إرسال أي أمر | لا ملف | `core/account_protection.py` (8 أسطر) → `core/trading_execution.py` |

### فخ ملف الحالة عبر الحسابات (مهم)
`loss_pause_guard.json` **ملف واحد في المشروع مش لكل حساب**. النسخة المنشورة 30 نوفمبر كانت فيها `consecutive_losses: 1` من الحساب القديم. لما بدأت ديمو جديد برصيد 1000 وخسرت أول صفقة (1 ديسمبر 03:43 UTC)، العداد وصل 2 ومن المحتمل جداً أن الحارس اتفعّل في اللحظة دي. الحارس لا يطبع شيئاً في اللوج إلا لو مرشح وصل لنقطة التنفيذ (قسم 1، نقطة 6)، فممكن يوقف كل حاجة بصمت. التأكد: قراءة الملف نفسه أو البحث عن `LOSS_PAUSE_GUARD ACTIVATED` في لوج الخبراء كامل حول لحظة الإغلاق.

---

## 4. ملفات الحالة والبيانات (state & data)

| الملف/المجلد | دوره | مين يكتبه |
|---|---|---|
| `data/history/trades.csv` | السجل الرئيسي للصفقات (تاريخ الصفقة = وقت الفتح وبعد الإغلاق يصبح وقت الإغلاق؛ الأعمدة في `core/data_integrity.py`) | `trade_logger` عند الفتح، `mt5_history_sync` عند الإغلاق |
| `data/history/mt5_trade_history.csv` | مرآة تاريخ MT5 الخام | `core/mt5_history_sync.py:35` |
| `data/history/mt5_deal_events.jsonl` | أحداث الـ deals الخام (append-only) | `core/mt5_history_sync.py:37` |
| `data/memory/ai_memory.csv` | ذاكرة التعلم من الصفقات (بعد الإصلاح `date` ممكن تكون فاضية و `date_source` يوضح المصدر) | `core/ai_memory.py` |
| `data/memory/loss_pause_guard.json` | حالة حارس الخسارتين (الفخ أعلاه) | `core/loss_pause_guard.py` |
| `data/analytics/` | مرشحات الاستراتيجيات (`impulse_retest/candidates.jsonl`)، حالة الـ kill switch، تقارير الظل، التوفيق (reconciliation) | الاستراتيجيات والتحليلات |
| `data/trade_dna.json` + `trade_dna_v2.json` | بصمة الصفقات للتعلم | `brain/trade_dna.py` |
| `data/knowledge/` + `data/masr_knowledge_graph.json` | قواعد المعرفة المتراكمة | `brain/knowledge_base.py` |
| `data/models/` | نماذج ML المدربة | `ml/` |
| `data/news_memory.json` | ذاكرة الأخبار | `brain/news_memory.py` |
| `data/truth_layer/` | طبقة الحقيقة (السجل الموحّد للتحليلات) | `analytics/truth_layer.py` |
| `data/counter_trades_log.jsonl` | سجل الصفقات العكسية الذكية | `core/smart_counter_trading.py` |
| `data/analytics/test_mode_state.json` | حصص وضع الاختبار | `core/test_mode_manager.py` |

---

**البيانات دي متتبَّعة في git رغم إن `.gitignore` بيستثني مجلداتها.** `.gitignore` فيه `data/analytics/` و `data/history/` و `data/models/` وغيرهم، لكن 50 ملف من `data/` كانوا متسجلين قبل القاعدة وgit بيكمل يتتبعهم. يعني الريبو فيه سجلات تشغيل حقيقية، ومنها `data/analytics/decision_ledger/decisions.jsonl` بحجم عشرات الميجا. `data/market_data/` (شموع M1 للباك تست) مش في الريبو خالص ومستثنى صح.


## 5. فهرس الملفات حسب المنطقة

### 5.1 الجذر (root)

- `main.py` (5627 سطر): نقطة التشغيل والحلقة الرئيسية، فيها بناء اللقطة السوقية، الراوتر، مسارات التنفيذ، الاستراتيجيات المستقلة، والتقرير الدوري. قلب المشروع.
- `dashboard.py` (573 سطر): لوحة عرض محلية تقرأ الذاكرة والتحليلات وتعرض الأداء؛ للعرض فقط لا تتداول.
- `check_open_trades.py`: سكربت سريع يعرض المراكز المفتوحة حالياً على XAUUSD من MT5.
- `data_audit.py`: فحص جودة البيانات المجمعة (المرحلة 0.5) قبل ربطها بالمحركات.
- `run_backtest.py`: هارنس الباك تست الرسمي (تحميل شموع، تقرير كامل + walk-forward + Monte Carlo).
- `run_faie_backtest.py` / `run_faie_self_audit.py` / `run_faie_shadow.py`: تشغيلات لمنظومة FAIE (باك تست، تدقيق ذاتي، وضع ظل).
- `run_masr.py` (5 أسطر): مدخل لتشغيل حلقة MASR الحية (نسخة فرعون المصرية الموحدة).
- `run_ml_train.py`: تدريب نماذج تعلم الآلة من السجل.
- `run_weight_review.py`: مراجعة أوزان التعلم التكيفي ومحاكاة تغيير العتبات قبل اعتمادها.
- `install.bat` / `install.ps1` / `run_fast.*` / `run_full.*` / `run_trading.ps1` / `run_shadow.ps1`: سكربتات تشغيل ويندوز.

- `CHANGELOG.md` (168 سطر): الشانجلوج الرسمي الوحيد في الجذر (بدل 20+ تقرير حالة كانوا مبعثرين).
- `CONTROL.md`: لوحة أوامر الاختبار الحي — أوامر، تنفيذات، سجل قرارات.
- `QUICKSTART.md` (95 سطر): تشغيل سريع وآمن للمشروع.
- `PHASE_2_SAFETY_BOUNDARY.md` (117 سطر): حدود طبقة ذكاء الأداء (تحليلات فقط، لا تداول).
- `BACKTEST_VALIDITY_NOTICE.md`: تنبيه إن الباك تست على بيانات اصطناعية لا يثبت جدوى أي قاعدة، وإيه اللي اتعمل واللي لسه.
- `TESTS_REGISTER_final-75fc6248.md.txt` (73 سطر): سجل الاختبارات #1-#55 — كل فكرة بتاريخها ونسختها ونتيجتها وحكمها.
- `GO_LIVE_NOW_2026_08_31.md` / `LIVE_TRADING_STARTUP_GUIDE_2026_08_31.md`: وثائق تشغيل تاريخية (31 أغسطس 2026)؛ الأولى معلَّمة صراحة كـ Deprecated.
- ملفات `FER3ON_*_CHANGELOG.md` (6 ملفات): شانجلوجات مراحل سابقة (نطاق الحساب، سقف الوقف، عقل المشروع، عقود المرحلة 0، إصلاح 19 أغسطس).
- `requirements.txt`: الاعتماديات — numpy<2.5 (لتوافق نماذج joblib القديمة)، pandas، scikit-learn، xgboost، streamlit، وMetaTrader5 على ويندوز بس.
- `.gitignore`: استثناءات البيانات والبيئة (شوف قسم 4 للفخ بتاعها).
- `.github/workflows/shadow_backtest_gate.yml`: CI بيشغّل الاختبارات كلها + بوابة باك تست ظلي؛ لسه في وضع SMOKE TEST لحد ما تتحط بيانات OHLC حقيقية.
- `dashboards/performance_dashboard.html`: لوحة أداء HTML جاهزة للعرض.
- `ORDERS/`: أمرين تنفيذ لكوبايلوت — `2026-12-03-smc-last-chance.md` (تجربة SMC الأخيرة) و `2026-12-04-v2-plus-ladder-fix.md` (تفعيل V2 + إصلاح السلّم، وفيه أرقام الريبلاي اللي اتبنى عليها القرار).

### 5.2 الإعدادات (config)

- `config/__init__.py`: طبقة إعدادات مركزية.
- `config/ai_config.py`: إعدادات تنسيق الذكاء الاصطناعي والثقة.
- `config/execution_config.py`: إعدادات التنفيذ والتوجيه.
- `config/risk_config.py`: **مجرد shim توافقية** — المصدر الوحيد للمخاطر هو `core/settings.py`.
- `config/phase_start_date.json`: تاريخ بداية المرحلة الحالية.
- `config/shadow_learning_adjustments.json`: تعديلات التعلم الظل المقبولة.
- `config.env.example`: قالب متغيرات البيئة (مفاتيح تفعيل الاستراتيجيات مثل `FER3ON_PLUS4_ENABLED`).

### 5.3 `core/` — الاستراتيجيات ومحركات الدخول

- `core/impulse_retest_strategy.py` (271 سطر): قواعد IMPULSE_RETEST على الشموع المقفولة (شمعة اندفاع واحدة ≥ 1.5×ATR، إعادة اختبار المنتصف خلال 8 شموع، تأكيد إغلاق، RR ≥ 1.2، هدف 2.5R). **مجمّدة بأمر المالك.**
- `core/tsm_strategy.py` (532 سطر): قواعد TSM (زخم 48 شمعة + CHOCH + إعادة اختبار + تأكيد M5)، الإصدار tsm-choch-retest-0.3.0.
- `core/fer3on_plus4_strategy.py` (200 سطر): استراتيجية إجماع بحثية تتطلب إشارتين من أربع (SMC/IMPULSE_RETEST/TSM/BOS).
- `core/bos_signal.py`: توليد إشارة BOS من الشموع المقفولة، تخدم FER3ON +4.
- `core/structural_stop.py`: اختيار وقف من آخر قاع/قمة M15 مؤكدة، مشترك بين الحي والبحث.
- `core/daily/signal.py`: إعداد الاتجاه اليومي (ترند + إشارة شمعة يومية).
- `core/daily_macro_engine.py`: إشارة ماكرو يومية (EMA يومي + تأكيد H4).
- `core/london_breakout.py`: إشارة اختراق لندن من نطاق آسيا.
- `core/micro_trigger.py`: تقييم شموع دقيقة (مساعد لسياق الشموع)؛ استراتيجية MICRO القديمة لم تعد موصولة.
- `core/scalp/__init__.py`: حزمة سكالب (فارغة حالياً).
- `core/smart_money.py`: كاشف SMC الأساسي (sweep، BOS، FVG، order block).
- `core/smc_advanced.py`: كشف FVG حقيقي وmitigation blocks.
- `core/smc_entry_engine.py`: تسلسل تأكيد دخول SMC ودرجاته A/B/C وسعر Limit لإعادة الاختبار.
- `core/smc_entry_v4.py`: بونص درجة V3 لـ SMC (طبقة رقيقة فوق entry engine).
- `core/smc_v3_integration.py`: دمج طبقة SMC V3 في السكور المركب.
- `core/smc_debug_report.py`: عدادات وتقرير يومي لتشخيص تقييمات SMC.
- `core/advanced_smc.py`: تقدير بونص نمط V3 (غلاف فوق smc_advanced).
- `core/candle_patterns.py`: مكتبة أنماط الشموع (هامر، شوتينج ستار...).
- `core/candle_engine.py`: محرك تقييم قوة الشموع لكل فريم.
- `core/candle_gate_v3.py`: بوابة الشمعة المقفولة (بونص/جزاء/توافق فريمات) — مصدر سطور CANDLE_ENGINE في اللوج.
- `core/candle_trigger.py`: مجمع إشارة الشموع النهائي (CANDLE CONFIRMED في اللوج).
- `core/candle_context.py`: سكور سياق الزخم/الامتصاص/الرفض المتكرر.
- `core/choch_engine.py`: كشف CHoCH وBOS الحقيقي من الشموع.
- `core/trend_confluence.py`: خطوط ترند وقنوات سعرية (pivots + ملاءمة خطوط).
- `core/anchored_vwap.py`: VWAP مثبت على الجلسة/اليوم/السوينج.
- `core/volume_profile.py`: بروفايل الحجم السعري.
- `core/atr_manager.py`: حساب ATR (عادي/يومي/سوينج/متوسط) — وحدة القياس الأساسية لكل القواعد.
- `core/crisis_intelligence.py`: كشف الأزمات (قفزة ATR/سبريد/flash crash) ومضاعفاتها.

### 5.4 `core/` — الستراكتشر والريجيم والسيولة والجلسات

- `core/market_structure.py` (503 أسطر): تصنيف ستراكتشر H1/H4 من تسميات السوينج (HH/HL/LH/LL)، ومنه BIAS (H1 أولاً، H4 كاسح عند RANGING فقط — `:330-390`).
- `core/professional_swing_structure.py`: تحليل سوينج احترافي: BOS/CHoCH، مستويات متساوية، premium/discount، bias.
- `core/market_regime.py`: الريجيم (CRISIS/VOLATILE/TRENDING/RANGING) من ATR وEMA20/50 على M15 — عدسة منفصلة عن BIAS ولا تحدد اتجاه التداول.
- `core/multi_regime_analyzer.py`: تحليل ريجيم متعدد الأبعاد (5+ أبعاد).
- `core/market_dna.py`: تصنيف "DNA" حالة السوق.
- `core/liquidity_intelligence.py`: نطاق آسيا، كشف السوييب، المستويات المتساوية، انحياز السيولة.
- `core/liquidity_map.py`: خريطة سيولة (PDH/PDL) والتحقق من الصفقة ضدها.
- `core/liquidity_vacuum.py`: سكور فراغ السيولة والحركة السريعة.
- `core/sweep_predictor.py`: احتمالية حدوث سوييب حسب الجلسة.
- `core/synthetic_orderflow.py`: تدفق أوامر تركيبي كدعم قرار.
- `core/session_intelligence.py`: ذكاء الجلسات (آسيا/لندن/نيويورك)، ثقة وتعديلات طور.
- `core/news_filter.py`: فلتر الأخبار عالي التأثير (UTC-aware).
- `core/multi_timeframe.py`: ترند هيكلي وتوافق الفريمات (MTF).
- `core/velocity_engine.py`: سرعة السعر وتصنيفها وبونص الثقة.
- `core/dynamic_aggression.py`: محرك عدوانية ديناميكية مضبوطة.

### 5.5 `core/` — المخاطر والحُرّاس والمال

- `core/settings.py` (1482 سطر): **المصدر الوحيد للحقيقة** لكل الإعدادات والحدود والماجيكات ومفاتيح التفعيل.
- `core/settings_groups.py`: عروض مجمعة للقراءة فقط فوق الإعدادات.
- `core/risk_limits.py`: حدود الخسارة النسبية للحساب (يومي/صفقة/إجمالي مفتوح) — الدوال القانونية المشتركة.
- `core/risk_contract.py`: عقد المخاطرة الموحد (توثيق + تحقق)، القيم الحية من settings.
- `core/risk_policy.py`: سياسة مخاطر موثقة ومصادق عليها كمرجع.
- `core/risk_manager.py` (917 سطر): مدير المراكز والمخاطرة، تسجيل الفوز/الخسارة، كولداونات.
- `core/risk_protection.py`: حماية (anti-revenge، وضع الاستشفاء، حدود).
- `core/portfolio_risk_authority.py` (693 سطر): **سلطة المخاطرة الوحيدة** — حالة المحفظة، تقييم المخاطرة `evaluate_risk`، لا تحدد اتجاهاً.
- `core/daily_loss_guard.py`: حارس الخسارة اليومية من MT5 مباشرة (قسم 3).
- `core/loss_pause_guard.py`: حارس الخسارتين المتتاليتين (قسم 3 — الفخ الأهم).
- `core/strategy_kill_switch.py`: إيقاف استراتيجية حسب الأداء الحديث (قسم 3).
- `core/recovery_cooldown.py`: كولداون الاستشفاء وإعادة الدخول.
- `core/recovery_engine.py` / `core/recovery_intelligence_v2.py`: محرك الاستشفاء بعد الخسارة.
- `core/survival_intelligence.py`: وضع النجاة في الظروف القاسية.
- `core/account_protection.py` / `core/trading_execution.py`: بوابة fail-closed قبل أي أمر.
- `core/expected_edge_gate.py`: بوابة الحافة الرياضية المتوقعة قبل الفتح (EV موجب؟).
- `core/sl_risk_policy.py`: سقوف الوقف المركزية لكل استراتيجية/ريجيم.
- `risk/hard_risk_cap.py`: سقف صلب + إيقاف طوارئ.
- `core/test_mode_manager.py`: حصص وضع الاختبار (تصنيف buckets وحدود اللوت).
- `core/weekly_close_manager.py`: إغلاق مراكز البوت قبل الإغلاق الأسبوعي.
- `core/watchdog.py`: مراقبة صحة التشغيل الدورية.
- `core/startup_check.py`: فحوصات بدء التشغيل.
- `core/runtime_validation.py`: تحقق وقت التشغيل.

### 5.6 `core/` — التنفيذ وإدارة المراكز

- `core/trade_executor.py` (1905 سطر): منفذ الأوامر الفعلي لـ MT5 (عدّاد الـ 50 صفقة اليومي `:96-130`، التحقق من حجم التنفيذ، التقاط توقيت التيك بعد تأكيد الأمر). وفيه `as_order_result` (`:191`) اللي بيوحّد شكل نتيجة الأمر، و`submit_pending_smc_order` (`:212`) اللي بيعالج الأمر المعلق بعقد واحد: `PLACED` = الأمر شغال على الكتاب، `DONE` = فيه deal اتنفذ.
- `core/mt5_order_utils.py`: أوضاع التعبئة (filling) وتسلسل البدائل وتنظيف تعليق الأمر.
- `core/execution_intelligence.py`: لوت ذكي وتوقيت دخول.
- `core/execution_optimizer_v2.py` / `core/execution_orchestrator.py`: تحسين تنفيذ الأمر وبناء خطة التنفيذ.
- `core/execution_quality.py`: تقييم جودة التنفيذ (انزلاق/فرق سعر).
- `core/adaptive_execution_engine.py`: أوضاع تنفيذ مؤسسية تكيفية.
- `core/micro_probe_entries.py`: دخول استكشافي بحجم صغير (micro-probe).
- `core/sl_tp_finalizer.py`: تثبيت الوقف/الهدف النهائي قبل الإرسال.
- `core/adaptive_sl_tp_engine.py` (758 سطر): حساب SL/TP التكيفي (مراسي هيكلية وعوامل استراتيجية/ريجيم/جلسة).
- `core/position_manager.py` (57 سطر): واجهة تنسيق إدارة المراكز المفتوحة — بتنادي التريلينج وبترجع `decisions` (قرار لكل مركز) و`ok` و`errors` (`:12-38`).
- `core/position_trailing.py` (361 سطر): التريلينج ستوب للمراكز الحية (break-even عند +1R ثم تريلينج ATR). من 11 ديسمبر بترجع `decisions`: سجل لكل مركز فيه التذكرة والاستراتيجية والاتجاه والوقف قبل وبعد و`action` و`reason` (`:111`, `:127`, `:361`) — حتى المراكز اللي مش بتاعة البوت (`NOT_BOT_MANAGED`). قواعد التريلينج نفسها ما اتغيرتش.
- `core/trailing_stop.py` (3 أسطر): اسم بديل يوجه لـ position_trailing.
- `core/exit_manager.py` (670 سطر): إدارة الخروج وتسجيل أفعاله (shadow-friendly).
- `core/daily_trade_manager.py`: إدارة مراكز استراتيجية DAILY تحديداً.
- `core/entry_controller.py` (561 سطر): متحكم الدخول (خطط الدخول، SL الهيكلي، quarantine).
- `execution/multi_tp.py`: سلالم أهداف متعددة لكل صفقة.
- `execution/scale_in.py`: إضافة للمركز الرابح (scale-in) حسب الثقة.
- `execution/tp_monitor.py`: مراقبة سلالم الأهداف وتنفيذ الإغلاقات الجزئية.

### 5.7 `core/` — البيانات والذاكرة والتوقيت وMT5

- `core/data_integrity.py`: مخطط أعمدة CSV الموحد، تطبيع الصفوف، مصادر التاريخ `DATE_SOURCES` (منها MT5_DEALS, BOT_TICK_POST_CONFIRMATION, MISSING, UNRESOLVED).
- `core/data_quality.py` / `core/data_source_registry.py`: تحقق وعزل للبيانات + سجل المصادر المعتمدة.
- `core/ai_memory.py` (676 سطر): ذاكرة الصفقات للتعلم؛ بعد إصلاح التوقيت: لا يستبدل تاريخاً موجوداً بقيمة UNRESOLVED ويكتب `date_source`.
- `core/account_scope.py`: فلترة السجلات حسب الحساب الحالي وقت القراءة (عزل حسابات متعددة في نفس الملفات).
- `core/build_scope.py`: فلترة التعلم حسب نسخة البناء (build_id) مع fallback محافظ — يمنع تعلم من بيانات نسخة أقدم.
- `core/main_helpers.py`: دوال نقية مستخرجة من نقطة التشغيل (مساعدات main).
- `core/trade_logger.py`: كاتب صفوف الصفقات عند الفتح.
- `core/trade_identity.py`: تحويل ماجيك ↔ اسم استراتيجية وتحديد هوية الصفقة.
- `core/trade_event_ledger.py`: سجل أحداث append-only يربط القرار بالتنفيذ بالإغلاق (correlation).
- `core/mt5_history_sync.py` (1243 سطر): مزامنة deals من MT5 إلى السجلات (فيه إصلاح مفتاح التذكرة close_ticket وإصلاح توقيتات الخادم).
- `core/mt5_time.py`: استنتاج فرق توقيت سيرفر MT5 مع نوافذ عدم يقين DST (`infer_mt5_utc_offset_seconds`, `server_epoch_to_utc`).
- `core/mt5_compat.py`: غلاف توافق MT5 مع stub بعيداً عن ويندوز/الاختبارات.
- `core/closed_rate_snapshot.py`: لقطة الشموع المقفولة فقط حتى لحظة معينة (منع النظر للمستقبل).
- `core/decision_snapshot.py` / `core/decision_ledger.py` / `core/decision_contracts.py`: لقطات وسجلات وعقود القرار (SignalSnapshot, RiskDecision, FinalEntryPlan).
- `core/context_memory.py` / `core/contextual_memory.py` / `core/market_memory.py`: ذاكرة سياقية وإحصاءات حسب الساعة/الريجيم.
- `core/error_memory.py`: ذاكرة أخطاء append-only.
- `core/env_utils.py`: تحميل ملف البيئة وجذر المشروع.
- `core/utils.py`: أدوات صغيرة (calculate_ema).
- `core/professional_logging.py` / `core/structured_logging.py`: تهيئة اللوجات واللوج المنظم.
- `core/telegram_bot.py`: إشعارات وأوامر تيليجرام.
- `core/module_registry.py` / `core/spec_runtime.py`: سجل الوحدات وتشغيل المواصفات.

### 5.8 `core/` — القرار الموحد والذكاء التكيفي (الطبقة القديمة الكبيرة)

- `core/unified_decision.py` (837 سطر): القرار الموحد (DecisionContext/Result، فحص hard-block، السكور المركب).
- `core/unified_bridge.py`: جسر بين القرار الموحد والصيغ القديمة.
- `core/fer3on_decision_authority.py`: سلطة القرار (هل الإشارة صالحة وتستحق) — الطبقة الأولى في DECISION_ARCHITECTURE.
- `core/phase1b_main_bridge.py`: محول بين الإشارات القديمة (dict) وعقود SignalSnapshot.
- `core/phase2_unified_authority.py`: السلطة الموحدة للاستراتيجيات (decide_smc/daily/unified).
- `core/ai_v1_authority.py`: سلطة AI V1 (أدلة، قرار، تطبيق مخاطرة).
- `core/conflict_resolution.py`: تحكيم التعارضات بين الإشارات + كولداون ذكي + override مضبوط.
- `core/confidence_engine.py` / `core/dynamic_confidence.py` / `core/confidence_decay.py`: محرك الثقة وعتباتها الديناميكية وانحلالها مع عمر الإعداد.
- `core/quality_score.py` / `core/fer3on_quality_gate.py`: سكور الجودة وبوابته.
- `core/ai_scoring.py`: سكور صفقة مركب.
- `core/adaptive_ai.py`: تحسين ذاتي وثقة الاستراتيجية (قراءة من ai_memory).
- `core/adaptive_learning.py`: تعلم تكيفي من النتائج (ضبط العتبات).
- `core/adaptive_floor.py`: حد أدنى تكيفي لمعدل الفوز.
- `core/adaptive_lot_engine.py`: تحجيم لوت تكيفي.
- `core/adaptive_weighting.py`: أوزان تكيفية (مع فلتر build_scope).
- `core/self_optimizer.py`: محسّن ذاتي للأوزان.
- `core/outcome_learning.py`: إحصاءات نتائج وذاكرة إعادة التشغيل.
- `core/engine_analytics.py` / `core/analytics.py`: تحليلات المحركات والتقارير اليومية.
- `core/production_intelligence.py`: جاهزية الإنتاج ولوحات المقاييس.
- `core/genetic_parameter_evolution.py`: تطوير المعاملات بخوارزمية جينية.
- `core/ml_status_manager.py`: سجل حالة نماذج ML.
- `core/missed_opportunity.py`: تسجيل الفرص المرفوضة وتقييم ما فات.
- `core/opportunity_allocator.py` / `core/opportunity_classifier.py`: ترتيب الفرص وتصنيفها وتطبيق التحجيم.
- `core/institutional_dashboard.py`: لوحة مؤسسية (drawdown, sharpe, منحنى رصيد).
- `core/brain_unified.py`: العقل الموحد — سكور نهائي مركب وتفكيكه (فوق conflict_resolution).
- `core/decision_engine.py`: محرك قرار قديم (make_decision) من الطبقة التاريخية.
- `core/meta_ai_orchestrator.py`: تنسيق meta محكوم يمزج أنظمة الذكاء مع حفاظ على الاستقرار.
- `core/signal_snapshot_converter.py`: محول Phase 1A من إشارات dict إلى عقود SignalSnapshot دون تغيير سلوك.
- `core/strategy_change_policy.py`: **بوابة موافقة المستخدم على تغيير الاستراتيجيات** (لا تغيير بدون إذن).
- `core/v7_integration.py` / `core/v7_validator.py` / `core/v7_audit.py`: طبقة V7 التكيفية (Recovery+، تحققات، تدقيق).
- `core/resolver_telemetry.py`: تتبع دورات الـ resolvers (غير سلطوي).
- `core/shadow_learning_recommendations_applier.py`: تطبيق توصيات التعلم الظل تدريجياً وبأمان.
- `core/institutional_dashboard.py` + `core/performance_monitoring_dashboard.py`: لوحات متابعة الأداء.

### 5.9 `core/phase3/` — طبقة الظل الثالثة (كلها shadow، لا تتداول)

- `phase3_orchestrator.py`: منسق المرحلة الثالثة (وضع ظل).
- `final_brain.py`: "العقل النهائي" التقييمي مع سجل قرارات ظل وحالة.
- `portfolio_brain.py`: تقييم ظل لتعرض المحفظة وضغط رأس المال.
- `strategy_dna.py`: صحة كل استراتيجية (DNA) مع تعديل سياقي.
- `gold_context_layer.py`: سياق ماكرو للذهب (عوامل موزونة + freshness decay).
- `ml_safety_framework.py`: صحة نماذج ML (دقة، انحراف، معايرة).
- `system_health_layer.py`: صحة مكونات النظام وجاهزية phase3.
- `adaptive_shadow_calibration.py`: اقتراحات معايرة ظل (عتبات/جلسات/ترتيب).

---

### 5.10 `replay_backtest/` — هارنس إعادة التشغيل (جديد 10 ديسمبر)

- `replay.py` (455 سطر): مشغّل الريبلاي — بيستورد كود المشروع نفسه (`main._build_live_snapshot`، `_select_strategy_snapshot`، `_build_order_request`، ومحركات الاستراتيجيات) وبيشغّله على شموع M1 تاريخية عبر محول MT5 وهمي. مفيش إعادة كتابة للمنطق.
- `replay_mgmt.py` (392 سطر): نفس التشغيل بس مع إدارة الصفقة الحية (سلّم الأهداف، break-even عند +1R، تريلينج ATR).
- `run_chunk.py` / `run_chunk_mgmt.py`: تشغيل مجزّأ على chunks بيحفظ الحالة ويستكمل، عشان التشغيل الطويل ميتقطعش.
- `analyze_results.py`: يقارن نتايج التشغيلات (صفقات، WR، PF، صافي، قاع ونهاية منحنى الرصيد).
- `variant_stats.py`: إحصاءات لكل نسخة إدارة (v8/v10...) بالسبريد وبالعمولة.
- `validate_data.py`: فحص ملف شموع M1 (تسلسل زمني، اتساق OHLC، فجوات الجلسات) قبل الوثوق فيه.
- `README.md` / `RESULTS.md`: طريقة التشغيل، ونتايج حملة 29 نوفمبر (1,654 صفقة غير مُدارة +$922.57 PF 1.05؛ الإدارة الحية الكاملة -$625.53 PF 0.95).
- `.gitignore`: بيستثني `data/` جواه، فشموع الباك تست مش في الريبو — لازم تتحط محلياً في `replay_backtest/data/xauusd_m1.pkl` أو في `FER3ON_M1_PKL`.

### 5.11 `learning_center/` — محتوى تعليمي (32 ملف)

- `README.md`: دليل المحتوى — خمس محاور: SMC، برايس أكشن، الذهب/XAUUSD، إدارة المخاطر، سيكولوجية التداول.
- `books/` (7 ملفات): كتب أصلية مكتوبة للمشروع (SMC، أساسيات برايس أكشن، دليل الذهب، إدارة المخاطر، السيكولوجية، التحليل الكلاسيكي، المؤشرات المتقدمة).
- `notes/` (7 ملفات): ملخصات عربية (cheatsheets) لنفس المحاور.
- `patterns/` (3 ملفات JSON): أنماط الشموع، أنماط برايس أكشن، وأنماط SMC بصيغة قابلة للقراءة آلياً.
- `strategies/` (ملفين): checklist لدخول SMC، وchecklist للانعكاس.
- `research/` (ملفين): ملاحظات ارتباط الذهب بالدولار وتقلب الجلسات.
- `images/` (9 ملفات SVG): رسوم توضيحية (BOS/CHoCH، FVG، order block، فيبوناتشي، إليوت، نظريات داو، sweep السيولة، تقاطع المتوسطات، مخاطرة/عائد).
- `index.json`: فهرس المحتوى.

---

### 5.12 `docs/ai/` — ملفات القراءة السريعة (نزلت على main في 11 ديسمبر)

خمس ملفات نزلت في كوميت `116c827`: `README.md`، `MAP.md`، `RULES.md`، `STATE.md`، `TESTS.md`.

**مهم:** النسخة اللي على main دي هي نسخة 8 ديسمبر، مكتوبة على أساس فرع `live/test-2026-11-30`، وفيها حاجات بقت قديمة: `MAP.md` بيحوّل القارئ لفرع `docs/project-map-2026-12-03` (اتقفل في 10 ديسمبر)، و`STATE.md` لسه بيعرض النافذة القديمة على حساب 116761610 (اتلغت في 10 ديسمبر). يعني الملفات موجودة، لكن مش محدَّثة على `3d13fdd`؛ الخريطة الكاملة الحالية هي الملف اللي إنت فيه.

## 6. `brain/` — العقل والتعلم

- `brain/master_brain.py` (555 سطر): العقل الرئيسي — ترتيب الإشارات، سكور نهائي مركب، تقرير مفصل.
- `brain/knowledge_base.py`: قاعدة المعرفة وسكورها (إعادة تصميم get_knowledge_score v2).
- `brain/trade_dna.py`: بصمة الصفقات والبحث عن صفقات مشابهة وسكور DNA.
- `brain/news_memory.py`: ذاكرة الأخبار وتأثيرها.
- `brain/history_learner.py`: تحليل التاريخ وسكوره.
- `brain/opportunity_engine.py`: تقييم الفرصة (توافق MTF/سيولة/جلسة).
- `brain/smc_arbitration.py`: تحكيم هيمنة SMC وتخفيف جزاء التعارض.
- `brain/filter_relaxation.py`: إرخاء الفلاتر تدريجياً حسب الأداء.
- `brain/faie/`: منظومة FAIE (محللون: ماكرو/فني/SMC/سيولة في `analysts.py`، مدير القرار `chief_decision_officer.py`، الأدلة `evidence.py`، الدمج `fusion.py`، التناقض `contradiction.py`، السيناريوهات `scenario.py`، الشخصية `personality.py`، الشرح `explainability.py`، لوج الظل `shadow_logging.py`).

## 7. `ml/` — تعلم الآلة

- `ml/feature_engine.py`: استخراج خصائص حية من الشموع.
- `ml/ml_manager.py`: مدير النماذج الموحد (تحميل/تحقق).
- `ml/ml_orchestrator.py`: تنسيق تقييم ML للصفقة وإعادة التدريب (استشاري).
- `ml/neural_network.py`: متنبئ عصبي لاحتمالية الفوز (من trade_dna).
- `ml/xgboost_model.py`: متنبئ GBM/XGBoost بنفس الغرض.
- `ml/reinforcement.py` + `ml/rl_agents/`: تعلم معزز (Q-table) وطبقة وكلاء موزعة.

## 8. `analytics/` — التحليلات وطبقة الحقيقة

- `truth_layer.py`: السجل الموحّد للصفقات (TradeRecord) والمقاييس — مرجع التحليلات كله.
- `csv_truth_bridge.py`: مزامنة trades.csv إلى طبقة الحقيقة (منها تجاهل التواريخ UNRESOLVED — إصلاح التوقيت).
- `performance_repository.py`: استعلامات الأداء الموحدة فوق truth layer.
- `portfolio_statistics.py` / `portfolio_intelligence.py`: إحصاءات محفظة (منحنى رصيد، تعرض) وتعرض مترابط.
- `quant_engine.py`: مقاييس متقدمة وصحة الاستراتيجيات.
- `contribution_analysis.py`: مساهمة كل وحدة في النتائج.
- `regime_edge_analysis.py` / `session_edge_analysis.py`: حافة كل ريجيم/جلسة.
- `regime_sizing_shadow.py` / `session_filter_shadow.py`: محاكاة ظل لتحجيم الريجيم وفلترة الجلسات.
- `shadow_counterfactual.py`: تسجيل الإشارات المرفوضة وتتبع نتائجها الافتراضية.
- `shadow_learning_engine.py`: تعلم من الإشارات المرفوضة بعد حسم نتائجها.
- `shadow_context_collector.py` / `shadow_system_report.py`: جمع أدلة الظل وتقرير مراجعة منظومات الظل (مراقبة فقط).
- `adaptive_shadow_prep.py` / `performance_drift.py`: تجهيز معايرة الظل وكشف انحراف الأداء.
- `execution_quality.py`: جودة التنفيذ (انزلاقات).
- `institutional_dashboard_phase3.py`: لوحة المؤسسة لمرحلة 3.
- `recovery_dashboard.py`: لوحة تعافي Recovery+.
- `setup_analyzer.py`: تحليل جودة الـ setups.
- `tp_cap_monitor.py`: مراقبة أحداث سقف الهدف.
- `authority_impact.py`: أثر قرارات سلطة المخاطرة.
- `v9_readiness_bridge.py`: جسر جاهزية V9 لمضاعف اللوت.

## 9. `fer3on_masr/` — منصة فرعون المصرية (عالم موازٍ)

نسخة موحدة مستقلة بمعماريتها الخاصة (مدخلها `run_masr.py` و `fer3on/__main__.py masr`):
- `fer3on_masr/app.py`: تجميع وتشغيل التطبيق (Fer3onMasrApp).
- `fer3on_masr/kernel/`: النواة — `config.py` (PlatformConfig)، `context.py` (سياق المنصة)، `events.py` (ناقل الأحداث)، `models.py` (عقود التقارير والقرارات)، `plugin.py` (مدير الإضافات)، `registry.py` (سجل الخدمات).
- `fer3on_masr/intelligence/`: طبقات الذكاء — `candles.py` (ذكاء الشموع)، `liquidity.py`، `market.py`، `orderflow.py`، `range_forecast.py`، `timeframes.py`، `volume_profile.py`، `vwap.py`.
- `fer3on_masr/strategy_ai/agents.py`: وكلاء استراتيجية (daily/swing/scalp/smc/micro signals).
- `fer3on_masr/learning/`: `center.py` (مركز التعلم)، `evolution.py` (التطور واكتشاف الأنماط)، `history_loader.py` (تحميل الصفقات المغلقة وربطها بالذاكرة)، `knowledge_graph.py` (الرسم المعرفي).
- `fer3on_masr/integration/adapters.py`: جسر LegacyBridge يربطها بمحركات `core/` (ATR، ريجيم، جلسات).
- `fer3on_masr/api/contracts.py`: واصف الـ API.
- `fer3on_masr/director/executive.py`: المدير التنفيذي المشرف.
- `fer3on_masr/explainability/service.py`: خدمة شرح القرارات.
- `fer3on_masr/lab/simulation.py`: معمل المحاكاة وإعادة التشغيل.
- `fer3on_masr/optimization/performance.py`: تحسين أداء التشغيل (خطوات موقوتة).
- ملفات `__init__.py` في كل حزم المشروع (core, brain, ml, analytics, config, execution, risk, fer3on_masr وأقسامها, tests وأقسامها, scripts, testing, tools): ملفات تعريف الحزم، معظمها سطر أو سطرين.
- `fer3on/__main__.py` و `fer3on/__init__.py`: CLI موحد (`python -m fer3on masr|backtest|...`).

## 10. `testing/` و `tests/` — الاختبارات

- `testing/backtester.py` (591 سطر): باك تستر (محاكاة، walk-forward، Monte Carlo).
- `testing/price_event_hypothesis_replay.py`: إعادة تشغيل بحثية لفرضيتي سعر على M15 تاريخي (معزول عن الحي).
- `testing/faie_backtest.py` / `testing/statistics.py` / `testing/historical_data_audit.py`: باك تست FAIE، إحصاءات، تدقيق ملفات OHLCV.
- `testing/v7_scenarios.py`: سيناريوهات شموع صناعية لاختبارات V7.
- `testing/test_v7_audit.py` / `testing/test_v7_deep_validation.py` / `testing/test_v7_execution_intelligence.py`: اختبارات تدقيق وتحقق V7 (ثقة ديناميكية، سرعة، انحلال، فرص فائتة، scale-in).
- `testing/test_recovery_plus.py`: اختبارات Recovery+ (تحكيم SMC، إرخاء الفلاتر، السقف الصلب، الجلسات).
- `testing/test_quality_floor_adaptation.py`: اختبار تكيف حد الجودة الأدنى.
- `tests/test_trade_timestamps.py` (714 سطر): **اختبارات إصلاح التوقيت**.
- `tests/test_mt5_time.py`: اختبارات استنتاج فرق التوقيت ونوافذ DST.
- `tests/test_impulse_retest_strategy.py` / `test_tsm_strategy.py` / `test_structural_stop.py` / `test_risk_limits.py` / `test_minute_report.py` / `test_weekly_close_manager.py` / `test_shadow_trade_linkage.py` / `test_strategy_change_policy.py` / `test_historical_data_audit.py` / `test_price_event_hypothesis_replay.py`: اختبارات الانحدار الحالية.
- وعلى فرع بلس 2: `tests/test_fer3on_plus2_strategy.py`.

- `tests/test_loss_pause_guard_now.py`: اختبار مباشر لحارس الخسائر المتتالية على الحالة الحالية.
- `tests/test_smc_v3_integration.py`: اختبار دمج طبقة SMC V3 في السكور.

## 11. `tools/` و `scripts/` — الصيانة

- `tools/repair_trade_timestamps.py` (793 سطر): **dry-run فقط** لإصلاح توقيتات الصفقات القديمة؛ لا وضع تطبيق فيه عمداً.
- `tools/backfill_build_id.py` / `dedupe_adaptive_trades.py` / `dedupe_truth_layer.py` / `fix_truth_layer_ticket_keys.py` / `archive_contaminated_ledgers.py`: ترحيلات وتنظيفات تاريخية لمرة واحدة (موثقة أسبابها في رأس كل ملف).
- `tools/backup_restore.py`, `clean_repo.py`, `full_start.py`, `system_health_check.py`, `run_project_checks.py`, `development_readiness_gate.py`, `ci_shadow_backtest_gate.py`, `activate_v22_reports.py`, `migrate_knowledge_rules.py`, `phase1_acceptance.py`, `repair_memory_records.py`, `end_to_end_smoke.py`, `check_correlation_and_volume_data.py`: أدوات تشغيل وفحص ونسخ احتياطي.
- `tools/generate_performance_intelligence_reports.py`: توليد تقارير ذكاء الأداء (markdown) من التحليلات.
- `tools/generate_phase2_reports.py`: توليد تقارير المرحلة الثانية (ML/مخاطر/تكامل).
- `tools/dev/sitecustomize.py` و `tools/dev/test_mt5.py`: بيئة تطوير واختبار اتصال MT5.
- `scripts/`: `smoke_test.py`, `v7_smoke_test.py`, `validate_phase3.py`, `architecture_runtime_audit.py` (رسم الاعتماديات وكشف الكود الميت), `cleanup_ai_memory.py`, `cleanup_demo.py`, `analyze_runtime_coverage.py`, `apply_master_patch.py`, `check_recovery_cohort.py`, `tp_cap_demo.py`.

## 12. `certification/` — شهادة الجاهزية

- `framework.py`: لقطة مقاييس الشهادة (فوز، تراجع، sharpe، معامل استشفاء).
- `level1.py` (100 صفقة) / `level2.py` (200) / `level3.py` (500): مستويات الشهادة.
- `self_audit.py`: تدقيق ذاتي (انحياز، انحراف، فرط تخصيص).

---

## 13. بلس 2 والتغييرات اللي دخلت main (مهم)

النسخة اللي على `main` مش مجرد `live/test-2026-11-30`؛ فوقها خمس حاجات:

1. **FER3ON_PLUS2 (`b7e0fa8`، كان على فرع `feature/fer3on-plus2` اللي اتقفل):** `core/fer3on_plus2_strategy.py` + توصيلاته في `main.py` (`_run_fer3on_plus2` في `main.py:2243`، وبيتنادى كل دورة في `main.py:4199`، وظهر في التقرير الدوري `main.py:405-412`) + ماجيك 10003 في `settings.py` + `core/trade_identity.py` + `core/portfolio_risk_authority.py` + `core/position_trailing.py` + `core/risk_manager.py` + `core/trade_event_ledger.py` + `tests/test_fer3on_plus2_strategy.py` + توثيق `docs/CHANGELOG_FER3ON_PLUS2_AR.md`. **بقى جزء من المشروع الرسمي، مش إضافة على مجلد التشغيل.**
2. **V2 لبوابة SMC + حارس أقل لوت (`acc9370`، 7 ديسمبر):** الزون اللي رجع لها السعر بدون توافق مع فريم أكبر وبدون sweep بقى يدخل باسم `UNALIGNED` (`core/smc_entry_engine.py:325-328`)، وSMC رجع مفعّل افتراضياً (`settings.py:661`). وفي `execution/tp_monitor.py:112-124` حارس بيمنع إغلاق الصفقة كلها عند TP1 لما اللوت 0.01 (كان بيحصل في 195 صفقة من 198). التفاصيل والأرقام في `ORDERS/2026-12-04-v2-plus-ladder-fix.md`.
3. **H1 stop/target (`8fc563c`، 10 ديسمبر):** وقف وهدف SMC من سوينج H1 بدل M15 (`main.py:1132-1150`)، ووقف IMPULSE_RETEST من سوينج H1 مع إبقاء الدخول M15 (`main.py:1815-1830`). DAILY ما اتلمسش. ومعاهم ثوابت المخاطرة 36.5/100 و`SL-CAP-GUARD-1`.
4. **الهارنس (`b7ee08b` + دمج `f2cc425`):** `replay_backtest/` كامل (قسم 5.10) وCI ظلي في `.github/workflows/`.
5. **إصلاحات 11 ديسمبر (`a1c910f` و`3d13fdd`):** إدارة المراكز بقت كل دورة قبل بوابة الجاهزية مع سطر `[POSITION_MGMT]` (`main.py:4231-4257` + `core/position_trailing.py` + `core/position_manager.py`)، وعقد موحّد لنتيجة الأمر (`as_order_result` و`PENDING-CONTRACT-1/2` في `core/trade_executor.py`)، وانتهاء الأمر المعلّق بقى من ساعة السيرفر (`main.py:794-811`). وكوميت `116c827` نزّل `docs/ai/` بخمس ملفات (قسم 5.12).

## 14. مجلد التشغيل الحي عندك مقابل الريبو (مهم)

- من 11 ديسمبر، **النسخة اللي شغالة على جهازك = `main` عند `3d13fdd`** (لو نزّلت التلات كوميتات بتوع 11 ديسمبر). مفيش فرع تاني بيمثل نسختك. ولو جهازك لسه على `82fe276`، الفرق هو إدارة المراكز كل دورة وإصلاح الأمر المعلق — وده فرق بيغيّر سلوك التريلينج فعلياً.
- اللي اتحذف في 10 ديسمبر: 12 فرع (منهم `fix/trade-timestamps`، `feature/fer3on-plus2`، `docs/project-map-2026-12-03`، `tests-register-2026-12-02`) و6 ملفات زبالة من الجذر. الكوميتات نفسها لسه في تاريخ الريبو بالـ SHA بتاعها لو احتجت ترجع حاجة.
- لو جهازك اتعطل: `git clone` من `main` عند `3d13fdd` بيرجّع نفس البوت بالظبط، ومعاه `requirements.txt`. اللي مش في الريبو: `config.env` (الحساب والمفاتيح) و`data/` (شموع الباك تست وسجلات التشغيل).
- الفرق المسموح الوحيد: `config.env` المحلي بتاعك. لو الأعلام فيه مختلفة عن الافتراضي في `settings.py`، البوت هيتصرف حسب `config.env` مش حسب الكود.

## 15. أفخاخ معروفة تستاهل تتفتكر

1. **`loss_pause_guard.json` يعبر الحسابات:** ملف حالة واحد لكل المشروع، مش لكل حساب. عداد الخسائر المتتالية انتقل من حسابك القديم للديمو، وخسارة واحدة كفيلة بتفعيل إيقاف كامل صامت (`LOSS_PAUSE_TRIGGER=2`، `settings.py:381-385`). عند أي حساب جديد، راجع `data/memory/loss_pause_guard.json`.
2. **الحُرّاس صامتون بلا مرشح:** كل بوابات التنفيذ (ومنها LOSS_PAUSE_GUARD) تعمل بعد جاهزية المرشح فقط (`main.py:4257` سطر الـ skip قبلها). إدارة المراكز بقت استثناء من القاعدة دي (بند 14). لوج نظيف لا ينفي حارساً مفعلاً؛ اليقين من ملف الحالة أو من سطر `LOSS_PAUSE_GUARD ACTIVATED`.
3. **إصلاح التوقيت:** سجلات قديمة ممكن تحمل `date_source=MISSING/UNRESOLVED`؛ الـ kill switch بيتجاهلها (`core/strategy_kill_switch.py:118-120`) و`ai_memory` ما بيستبدلش تاريخاً سليماً بقيمة فاضية. أي استهلاك جديد للسجلات لازم يراعي `date_source`.
4. **سقوف المخاطرة بقت واسعة:** `MAX_TRADE_RISK_PERCENT=36.5` و`MAX_TOTAL_OPEN_RISK_PERCENT=100.0` (`settings.py:116-119`). صفقة واحدة بوقف بعيد ممكن تاخد جزء كبير من الرصيد، ومجموع المخاطرة المفتوحة مسموح يوصل 100%. أرقام 10/25 القديمة مش صالحة.
5. **`SL-CAP-GUARD-1` بيرفض الصفقة مش بيقصّ الوقف:** لو الوقف هيكلي واتقصّ بسقف، الأمر بيترفض بكود `STRUCTURAL_STOP_WAS_CAPPED` (`main.py:862-878`). يعني صفقة مش هتتنفذ، مش وقف أقرب من الهيكل.
6. **الكاشف أعمى عن الزحف:** IMPULSE_RETEST (وبالتالي PLUS2) يرى الشمعة الحادة الواحدة (≥1.5×ATR) بإعادة اختبار خلال ساعتين؛ الصعود التدريجي غير مرئي له بالتصميم. فقط ~3.7% من شموع M15 تاريخياً تصلح كاندفاع.
7. **BIAS ≠ REGIME:** الانحياز من تسميات سوينج H1 المؤكدة (متأخر بطبيعته)، والريجيم من EMA/ATR على M15 وما بيوجّهش التداول؛ اختلافهما في اللوج طبيعي ومتعمد (`core/market_structure.py:318+` مقابل `core/market_regime.py:40-58`).
8. **إشارات وقتية بلا فوليوم:** بيانات M1 بلا حجم تداول حقيقي، فأي قاعدة مبنية على الفوليوم غير قابلة للاختبار (مسجل في TESTS_REGISTER).
9. **`config/risk_config.py` ليست مصدراً:** مجرد shim توافقية؛ أي حد مخاطرة يتقرأ من `core/settings.py` فقط.
10. **إشارة واحدة تكفي لفتح صفقة:** مفيش فلتر اتجاه موحد فوق الاستراتيجيات المستقلة؛ IMPULSE_RETEST يشتري حتى والانحياز بيع.
11. **V2 بتوسّع SMC:** `UNALIGNED` معناها زون اترجع لها السعر بدون توافق مع الفريم الأكبر وبدون sweep. مقصودة (الريبلاي أظهر 784 صفقة +$1,115.95 PF 1.21 مقابل 503 صفقة +$128.47 PF 1.04 للبوابة الصارمة)، بس معناها setups أقل صرامة من قبل.
12. **H1 اتطبق على SMC و IMPULSE_RETEST بس:** تعديل 10 ديسمبر مش على كل الاستراتيجيات. بلس 2 لسه بياخد وقفه الهيكلي من M15 جوه `core/fer3on_plus2_strategy.py`، وDAILY وقفه ما اتلمسش. أي كلام إن "الوقف بقى H1 في البوت" غلط.
13. **البيانات في الريبو:** 50 ملف من `data/` متتبَّعين في git رغم إن `.gitignore` بيستثنيهم؛ أي تنظيف لازم `git rm --cached` (بيسيب الملف على الجهاز) مش `git rm`.
14. **إدارة المراكز مش شرطها إشارة:** من 11 ديسمبر التريلينج وbreak-even بيشتغلوا كل دورة حتى لو مفيش مرشح. سطر `[POSITION_MGMT]` هو المكان الوحيد اللي بيقولك ليه الوقف ما اتحركش (`STAGE1_WAITING_FOR_1R`، `STAGE2_NO_IMPROVEMENT`، `SMC_WAITING_FOR_TP1`، `ORDER_BLOCKED`، `NOT_BOT_MANAGED`). غياب السطر معناه مفيش مراكز مفتوحة، مش إن الإدارة واقفة. ولو ظهر `POSITION_MANAGER_DEGRADED`، الدورة بتنام من غير تقييم دخول.
15. **الأمر المعلق والوقت:** انتهاء الأمر المعلّق بيتحسب من `tick.time` (ساعة السيرفر). أي كود جديد يستخدم `time.time()` هيرجع `retcode 10022` لأن الـ epoch بتاع UTC بيبقى في الماضي على سيرفر مش UTC. وكذلك: `DONE` من غير `deal` على أمر معلق معناها الأمر اتحط، مش صفقة اتنفذت.

---

## ملحق: الوثائق الموجودة أصلاً في الريبو (قرأتها قبل بناء هذه الخريطة)

- `PROJECT_STRUCTURE.md` (24 سطر): خريطة مجلدات قديمة وقاصرة (بتذكر `runtime/` و `archive/` مش موجودين). لم تُستخدم كأساس.
- `README.md` (312 سطر): عرض معماري/منتجي لفلسفة V100 (Portfolio Risk Authority)، مش فهرس ملفات.
- `README_MASR.md`: نظرة عامة عربية لمنصة MASR.
- `CHANGELOG.md`: الشانجلوج الرسمي، وفيه كل تعديل بمعرّف (`[SLTP-1]`، `[EXPOSURE-1]`...) مستخدم في تعليقات الكود.
- `BACKTEST_VALIDITY_NOTICE.md`: حدود التحقق من الباك تست (اصطناعي مقابل حقيقي).
- `core/DECISION_ARCHITECTURE.md`: فصل طبقات القرار التلاتة (إشارة/مخاطرة/تنفيذ) — معماري مش تفصيلي.
- `core/PORTFOLIO_RISK_AUTHORITY_README.md`: شرح سلطة مخاطرة المحفظة.
- `replay_backtest/README.md` + `RESULTS.md`: الهارنس ونتايج حملة 29 نوفمبر.
- `docs/ai/`: خمس ملفات قراءة سريعة (README / MAP / RULES / STATE / TESTS) — نزلت 11 ديسمبر بنسخة 8 ديسمبر، شوف قسم 5.12.
- `docs/`: OPERATIONAL_RUNBOOK، RISK_POLICY، TSM_STRATEGY + TSM_TRACKING، architecture_audit، FAIE/، STRUCTURAL_STOP_TARGET_UPDATE، CHANGELOG_FER3ON_PLUS2_AR، تقارير وخطط قديمة.
- **لا يوجد وثيقة تفهرس الملفات ملفاً ملفاً غير الخريطة دي.**