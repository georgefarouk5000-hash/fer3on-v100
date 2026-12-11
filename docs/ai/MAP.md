# خريطة الملفات

الملف ده ملخص. التفصيل الكامل، كل ملف بسطر وسطرين وأرقام السطور والأفخاخ، موجود في `PROJECT_MAP.md` على فرع `docs/project-map-2026-12-03`. الخريطة دي بتتكلم على فرع `live/test-2026-11-30` لأنه المرجع في الريبو للنسخة الشغالة.

## الجذر
- `main.py`: قلب المشروع: الحلقة الرئيسية، بناء صورة السوق، الراوتر، الاستراتيجيات، التقرير الدوري. (5554 سطر)
- `AI_DOCS/`: الفولدر ده.
- `core/`: الاستراتيجيات والمحركات والحُرّاس والتنفيذ وإدارة المراكز.
- `execution/`: سلالم الأهداف وتنفيذ الإغلاقات الجزئية.
- `brain/`: العقل والتعلّم: ترتيب الإشارات، قاعدة المعرفة، ذاكرة الأخبار.
- `analytics/`: التحليلات وطبقة الحقيقة، السجل الموحد للصفقات والمقاييس.
- `ml/`: نماذج تعلّم الآلة. استشارية، وزنها صفر في القرار.
- `risk/`: سقف المخاطرة الصلب والإيقاف الطارئ.
- `config/`: إعدادات قديمة. المصدر الحقيقي للإعدادات هو `core/settings.py`.
- `fer3on_masr/`: منصة موازية ليها مدخلها لوحدها.
- `docs/`: وثائق قديمة ومعمارية: RUNBOOK، سياسة المخاطر، TSM، FAIE.
- `tests/` و `testing/`: اختبارات الانحدار والباك تستر.
- `tools/` و `scripts/`: صيانة وترحيلات وأدوات فحص.
- `certification/`: شهادة الجاهزية بمستويات 100 و200 و500 صفقة.
- `learning_center/`: كتب وملخصات للبني آدم يقراها. البوت مش بيقراها.
- `data/`: سجلات الصفقات والذاكرة وملفات الحالة. أهمها `data/history/trades.csv` و `data/memory/loss_pause_guard.json`.
- `logs/`: لوجات التشغيل.
- `dashboards/` و `dashboard.py`: لوحات عرض للقراءة بس.
- `ORDERS/`: ملف أمر لكل مهمة كوبايلوت.
- `CONTROL.md`: اللوحة المشتركة.
- `config.env.example`: قالب بيانات الدخول. `config.env` نفسه ممنوع يترفع.
- `README.md` و `QUICKSTART.md`: التعريف والتشغيل.
- `install.bat` و `run_fast.bat` و `run_full.bat` و `run_trading.ps1`: سكربتات ويندوز.
- `run_backtest.py` و `run_ml_train.py` و `check_open_trades.py`: تشغيلات مساعدة.
- `TESTS_REGISTER*.md`: سجل الاختبارات القديم.

## جوه core/، اللي بيتداول فعلاً
- `core/settings.py`: المصدر الوحيد لكل الإعدادات والحدود والماجيكات. (1483 سطر)
- `core/impulse_retest_strategy.py`: IMPULSE_RETEST. مجمّد بأمر المالك.
- `core/smc_entry_engine.py`: بوابة دخول SMC ودرجاتها. دلوقتي على V2.
- `core/fer3on_plus2_strategy.py`: فرعون بلس 2.
- `core/fer3on_plus4_strategy.py`: فرعون 4+، إجماع إشارتين على الأقل.
- `core/tsm_strategy.py`: TSM.
- `core/daily/signal.py` و `core/daily_macro_engine.py`: DAILY.
- `core/market_structure.py`: اتجاه H1/H4. `core/market_regime.py`: الريجيم.
- `core/loss_pause_guard.py`: حارس الخسارتين. `core/daily_loss_guard.py`: حارس الخسارة اليومية. `core/strategy_kill_switch.py`: إيقاف الاستراتيجية.
- `core/portfolio_risk_authority.py`: سلطة المخاطرة الوحيدة.
- `core/trade_executor.py`: إرسال الأمر لـ MT5. `core/sl_tp_finalizer.py`: تثبيت الوقف والهدف.
- `core/mt5_history_sync.py`: مزامنة الصفقات المقفولة من MT5. `core/mt5_time.py`: فرق توقيت السيرفر.
- `core/trade_logger.py` و `core/ai_memory.py` و `core/data_integrity.py`: تسجيل الصفقات وشكل الأعمدة.
- `core/strategy_change_policy.py`: بوابة "مفيش تغيير استراتيجية من غير إذن".
- والباقي طبقات قرار وثقة وتعلّم وتحليلات قديمة، أغلبها استشاري أو ظل، ومش بيتداول.

## فرق فرع الاختبار عن باقي الريبو
- فيه FER3ON_PLUS2 موصولة في `main.py`، وهي مش موجودة على `main`.
- فيه V2 بتاعة SMC وإصلاح سلّم الأهداف عند أقل لوت.
- مفيش فيه `config.env`، عشان بيانات الدخول.
- مجلد `replay_backtest/` موجود على فروع الشغل التانية، مش على فرع الاختبار.
