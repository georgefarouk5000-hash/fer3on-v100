# خريطة الملفات

الملف ده ملخص. التفصيل الكامل، كل ملف بسطر وبأرقام السطور والأفخاخ والجداول، في `PROJECT_MAP.md` في جذر الريبو. هنا تعرف بسرعة إيه اللي فين، وإيه اللي بيتداول فعلاً، وترجع لـ `PROJECT_MAP.md` لو عايز التفصيل.

الخريطة على الكود عند `3d13fdd`: 511 ملف، منهم 357 بايثون.

## الأعداد
اتعدّت من git على `3d13fdd`:

| المنطقة | ملفات | إيه فيها |
|---|---|---|
| `core/` | 166 | الاستراتيجيات والمحركات والحُرّاس والتنفيذ وإدارة المراكز. 154 ملف في جذر المجلد، و`daily/` 2، و`phase3/` 9، و`scalp/` 1 |
| `data/` | 50 | سجلات وذاكرة وملفات حالة. متتبَّعة في git رغم إن `.gitignore` بيستثنيها |
| الجذر | 41 | نقطة التشغيل والوثائق وسكربتات ويندوز |
| `fer3on_masr/` | 37 | منصة فرعون المصرية، عالم موازي بمدخل لوحده (`run_masr.py`) |
| `learning_center/` | 32 | كتب وملخصات للبني آدم. البوت مش بيقراها |
| `docs/` | 31 | وثائق قديمة ومعمارية، وفيها `docs/ai/` (الملفات دي) |
| `analytics/` | 25 | تحليلات وطبقة الحقيقة وجسر الـ CSV. للقراءة، مش بتتداول |
| `tools/` | 24 | صيانة وفحص وترحيلات |
| `tests/` | 21 | اختبارات انحدار بـ pytest |
| `brain/` | 19 | العقل وترتيب الإشارات وقاعدة المعرفة |
| `testing/` | 12 | باك تستر وسيناريوهات |
| `scripts/` | 11 | سكربتات تشغيل وفحص |
| `replay_backtest/` | 10 | هارنس إعادة التشغيل على شموع حقيقية |
| `ml/` | 8 | نماذج تعلّم آلة. استشارية، وزنها صفر في القرار |
| `config/` | 6 | إعدادات قديمة. المصدر الحقيقي `core/settings.py` |
| `certification/` | 6 | شهادة الجاهزية بمستوياتها |
| `execution/` | 4 | سلّم الأهداف والإغلاقات الجزئية |
| `risk/` | 2 | سقف المخاطرة الصلب والإيقاف الطارئ |
| `fer3on/` | 2 | غلاف `python -m fer3on`، بيعرض الأوامر وينادي السكربتات الأصلية |
| `ORDERS/` | 2 | ملف أمر لكل مهمة كوبايلوت |
| `dashboards/` | 1 | `performance_dashboard.html`، صفحة عرض للقراءة |
| `.github/` | 1 | CI ظلي: `shadow_backtest_gate.yml` |

## الجذر
- `main.py` (5627 سطر): قلب المشروع. الحلقة الرئيسية، بناء صورة السوق، الراوتر، مسارات الاستراتيجيات، التنفيذ، وإدارة المراكز والتقرير الدوري.
- `dashboard.py` (572 سطر): لوحة streamlit للقراءة من الذاكرة والتحليلات، مش بتتداول.
- `check_open_trades.py` (63 سطر): يعرض المراكز المفتوحة على XAUUSD من MT5.
- `data_audit.py` (182 سطر): فحص جودة البيانات المجمعة.
- `run_backtest.py` (232 سطر): باك تست. لو مفيش MT5 بيرجع لبيانات اصطناعية، والتقرير بيقول `data_source`. نتيجة `SYNTHETIC` مش دليل جدوى، التفاصيل في `BACKTEST_VALIDITY_NOTICE.md`.
- `run_faie_backtest.py` / `run_faie_self_audit.py` / `run_faie_shadow.py` (62 / 66 / 84 سطر): تشغيلات منظومة FAIE: باك تست، تدقيق ذاتي، وضع ظل.
- `run_masr.py` (4 أسطر): مدخل حلقة MASR الحية.
- `run_ml_train.py` (114 سطر): تدريب نماذج ML من السجل.
- `run_weight_review.py` (309 أسطر): مراجعة أوزان التعلّم التكيفي قبل اعتمادها.
- `install.bat` / `install.ps1`: إنشاء `.venv` وتثبيت `requirements.txt`.
- `run_fast.bat` / `run_fast.ps1`: تشغيل سريع لـ `main.py`، و`run_fast.bat test` بيشغّل اختبارات سريعة الأول.
- `run_full.bat` / `run_full.ps1`: تشغيل كامل، بتنظيف وفحص قبل `main.py`.
- `run_trading.ps1`: تشغيل بعدد دورات محدود (10 افتراضي) وبيفتح `FER3ON_TRADING_ENABLED=True`.
- `run_shadow.ps1`: تشغيل في وضع الظل.
- `config.env.example` (18 سطر): قالب بيانات الدخول والأعلام. `config.env` نفسه ممنوع يترفع.
- `requirements.txt` (22 سطر): المكتبات، و`MetaTrader5` ويندوز بس، و`numpy<2.5` عشان نماذج joblib القديمة.
- `README.md` (312 سطر): العرض المعماري للمشروع (فلسفة V100). `README_MASR.md` (94 سطر): نظرة عربية على منصة MASR.
- `QUICKSTART.md` (95 سطر): تشغيل سريع وآمن.
- `CHANGELOG.md` (168 سطر): الشانجلوج الرسمي الوحيد في الجذر، وفيه معرّفات زي `[SLTP-1]` مستخدمة في تعليقات الكود. التاريخ الكامل في `docs/history/FER3ON_FINAL_CHANGELOG.md`.
- `CONTROL.md` (8 أسطر): لوحة الأوامر المشتركة. اللي على `main` لسه بيعرض نافذة 30 نوفمبر وسجل التنفيذ فاضي، يعني قديم.
- `PHASE_2_SAFETY_BOUNDARY.md` (117 سطر): حدود طبقة ذكاء الأداء (تحليلات بس).
- `BACKTEST_VALIDITY_NOTICE.md` (51 سطر): حدود التحقق من الباك تست.
- `TESTS_REGISTER_final-75fc6248.md.txt` (73 سطر): سجل الاختبارات #1 لحد #55.
- `certification_framework.md` / `certification_status.md`: إطار الشهادة وحالتها.
- `PROJECT_STRUCTURE.md` (24 سطر): خريطة قديمة وقاصرة، بتذكر `runtime/` و`archive/` مش موجودين. مش مرجع.
- `GO_LIVE_NOW_2026_08_31.md` / `LIVE_TRADING_STARTUP_GUIDE_2026_08_31.md`: وثائق تشغيل تاريخية، الأولى معلَّمة كـ Deprecated.
- ستة تقارير قديمة من 19 لـ 29 أغسطس (`FER3ON_*_CHANGELOG.md`): سجل مراحل قديمة، تاريخ بس.
- `.gitignore` (59 سطر): بيستثني `config.env` ومجلدات `data/`، بس 50 ملف من `data/` متتبَّعين من قبل القاعدة.

## جوه `core/`، اللي بيتداول فعلاً
- `core/settings.py` (1482 سطر): المصدر الوحيد لكل الإعدادات والحدود والماجيكات.
- `core/smc_entry_engine.py` (394 سطر): بوابة دخول SMC ودرجاتها. `ENTRY_GRADE_SCORE` من سطر 15، والتأكيد في `check_smc_entry_sequence` من سطر 242.
- `core/impulse_retest_strategy.py` (270 سطر): IMPULSE_RETEST. مجمّد، ما يتلمسش.
- `core/fer3on_plus2_strategy.py` (151 سطر): فرعون بلس 2، نفس كاشف IMPULSE_RETEST مع نافذة inside bar يومية.
- `core/fer3on_plus4_strategy.py` (199 سطر): فرعون 4+، إجماع إشارتين على الأقل.
- `core/tsm_strategy.py` (531 سطر): TSM.
- `core/daily/signal.py` (125 سطر) و`core/daily_macro_engine.py` (168 سطر): DAILY.
- `core/market_structure.py` (502 سطر): الانحياز من سوينج H1. `core/market_regime.py` (83 سطر): الريجيم من EMA/ATR على M15.
- `core/portfolio_risk_authority.py` (694 سطر): سلطة المخاطرة الوحيدة، بتقرر المخاطرة ومش بتحدد اتجاه.
- `core/sl_tp_finalizer.py` (250 سطر): تثبيت الوقف والهدف. `core/structural_stop.py` (135 سطر): الوقف الهيكلي.
- `core/trade_executor.py` (1905 سطر): إرسال الأمر لـ MT5، وفيه `as_order_result` من سطر 191 و`submit_pending_smc_order` من سطر 212.
- `core/position_manager.py` (57 سطر): واجهة إدارة المراكز، بتشغّل التريلينج وسلّم الأهداف بالترتيب. `core/position_trailing.py` (361 سطر): الـ break-even والتريلينج، وبترجع قرار لكل مركز مفتوح. `core/trailing_stop.py` (3 أسطر): سطر إعادة تصدير بس.
- `core/loss_pause_guard.py` (466 سطر): حارس الخسارتين. `core/daily_loss_guard.py` (143 سطر): حارس الخسارة اليومية. `core/strategy_kill_switch.py` (313 سطر): إيقاف الاستراتيجية الخسرانة.
- `core/weekly_close_manager.py` (232 سطر): الإغلاق الأسبوعي. `core/news_filter.py` (58 سطر): فلتر الأخبار.
- `core/mt5_history_sync.py` (1242 سطر): مزامنة الصفقات المقفولة من MT5. `core/mt5_time.py` (305 سطر): فرق توقيت السيرفر.
- `core/trade_logger.py` (78 سطر) و`core/ai_memory.py` (675 سطر) و`core/data_integrity.py` (367 سطر): تسجيل الصفقات وشكل الأعمدة والذاكرة.
- `core/trade_identity.py` (84 سطر): الماجيكات واسم كل استراتيجية. `core/trading_execution.py` (21 سطر) و`core/account_protection.py` (7 أسطر): بوابة fail-closed قبل أي أمر.
- `core/strategy_change_policy.py` (86 سطر): بوابة "مفيش تغيير استراتيجية من غير إذن".
- `core/risk_manager.py` (918 سطر) و`core/decision_engine.py` (257 سطر) و`core/unified_decision.py` (836 سطر): طبقات قرار قديمة، شغالة بس أغلبها استشاري.
- الباقي في `core/` (حوالي 120 ملف) طبقات قرار وثقة وتعلّم وتحليلات قديمة، أغلبها استشاري أو ظل ومش بيتداول. التفصيل في أقسام 5.3 لحد 5.9 من `PROJECT_MAP.md`.

## باقي المجلدات
- `execution/`: `tp_monitor.py` (166 سطر) سلّم الأهداف، `multi_tp.py` (276 سطر)، `scale_in.py` (129 سطر).
- `brain/`: العقل وترتيب الإشارات وقاعدة المعرفة وذاكرة الأخبار، و`faie/`. `master_brain.py` 554 سطر.
- `analytics/`: طبقة الحقيقة (`truth_layer.py` 412 سطر)، جسر الـ CSV (`csv_truth_bridge.py` 265 سطر)، تحليلات الأداء والظل. قراءة وتحليل بس.
- `ml/`: `ml_manager.py` (341 سطر) و`ml_orchestrator.py` و`feature_engine.py` والنماذج. الملفات المدربة مش موجودة، والنظام بيرجع نتيجة محايدة 50.
- `risk/`: `hard_risk_cap.py`، سقف يومي وإيقاف طارئ يدوي.
- `config/`: إعدادات قديمة وشيمات توافقية. أي حد مخاطرة بيتقرا من `core/settings.py` بس.
- `fer3on_masr/`: منصة MASR كاملة (api, kernel, intelligence, learning, director, optimization, strategy_ai, explainability, integration, lab).
- `docs/`: `OPERATIONAL_RUNBOOK.md`، `RISK_POLICY.md`، `TSM_STRATEGY.md`، `architecture_audit.md`، `FAIE/`، `history/`، `reports/`، و`docs/ai/` (الملفات دي).
- `tests/` و`testing/`: اختبارات انحدار pytest، وباك تستر وسيناريوهات.
- `tools/` و`scripts/`: صيانة وفحص وترحيلات وتنظيف.
- `certification/`: `framework.py` و`level1/2/3.py` و`self_audit.py`.
- `replay_backtest/`: الهارنس (10 ملفات) و`README.md` و`RESULTS.md`. الشموع نفسها مش في الريبو، بتتقرا من `replay_backtest/data/xauusd_m1.pkl` على جهاز التشغيل.
- `learning_center/`: كتب وملخصات ومخططات، للبني آدم.
- `data/`: سجل الصفقات (`history/trades.csv`)، ذاكرة (`memory/`)، حالة الحُرّاس (`memory/loss_pause_guard.json`)، تحليلات (`analytics/`)، معرفة (`knowledge/`). السجلات دي تشغيلية، مش كود.

## اللي مش في الريبو
`config.env` (بيانات الحساب والمفاتيح)، وشموع الباك تست، وملفات نماذج ML المدربة. البوت الشغال على جهاز التشغيل هو `main` عند `3d13fdd`، والفرق المسموح الوحيد بينه وبين الريبو هو `config.env` المحلي.
