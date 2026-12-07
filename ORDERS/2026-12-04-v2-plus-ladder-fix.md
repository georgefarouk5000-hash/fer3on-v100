مهمة لكوبايلوت: تفعيل V2 لبوابة SMC + إصلاح سلّم الأهداف عند أقل لوت — فرع جانبي فقط، ولم تُنفَّذ على أي جهاز لحد الآن

- التاريخ: 2026-12-04
- الحالة: جاهزة للمراجعة. **مفيش تنفيذ اتعمل على جهاز المستخدم.**
- الفرع: feature/smc-v2-enable-2026-12-04 متفرّع من 5806465
- الحجم: 4 ملفات، +47 سطر، -9 سطر
- الملف الجاهز: fer3on-v2-ladder-2026-12-04.patch (git format-patch، يتطبق على 5806465 بالظبط)

## 0. قواعد ثابتة قبل أي حاجة
- الفرع الجانبي بس. ممنوع main وممنوع push لأي فرع تاني.
- البوت الشغال لايف ممنوع يتقفل أو يتعاد تشغيله في خطوات الكود دي. التشغيل في القسم 7 بس، وبعد ما بوابة التحقق في القسم 6 تعدّي.
- ممنوع لمس: IMPULSE_RETEST، main.py، core/risk*، المضاعفات، أي حاجة في إدارة رأس المال.
- التغييرين منفصلين ومستقلين. كل واحد له بصمة في اللوج (القسم 5) عشان لو واحد بوّظ نعرف مين بسرعة.

## 1. الخلاصة
تغييران، كل واحد ليه أثر مستقل:
1. **V2 لبوابة دخول SMC** (core/smc_entry_engine.py): الزون اللي اترجع لها السعر ومفيش عليها توافق مع الفريم الأكبر ومفيش sweep، بدل ما كانت بتترمي، بقت بتدخل باسم UNALIGNED.
2. **إصلاح سلّم الأهداف عند أقل لوت** (execution/tp_monitor.py): عند 0.01 لوت نصيب TP1 (نص الصفقة) بيتقرّب لفوق لـ 0.01 = الصفقة كلها، فالصفقة بتقفل كلها عند 1.2R والهدف النهائي ما بيتوصلش. الإصلاح: لو الجزئي المقرّب هياخد الصفقة كلها ولسه فيه هدف بعده، يتخطى الجزئي ويكمّل للهدف اللي بعده.

الأرقام المرجعية:
- حملة 29 نوفمبر (RESULTS.md): SMC 198 صفقة، **195 منهم قفلوا عند TP1** و3 بس عند الهدف الكامل. UNMANAGED +$128.79 PF 1.04، FULL -$222.10 PF 0.92. الفرق 350.89 دولار في نفس الصفقات، سببه السلّم مش الاستراتيجية.
- الريبلاي الطويل (كوبايلوت، معتمد): البوابة الصارمة 503 صفقة SMC +$128.47 PF 1.04. V2: **784 صفقة +$1,115.95 PF 1.21**، صفر إخفاقات تدقيق.
- إعادة إنتاجي المستقلة (بيانات منظّفة، 663,200 شمعة M1): البوابة الصارمة 501 صفقة +$152.56 PF 1.04، V2 781 صفقة +$1,111.26 PF 1.21. الاتجاه واحد، الأرقام المطلقة مختلفة شوية بسبب التنظيف.
- التكلفة: V2 بعد عمولة 7 دولار/لوت راوند تريب: +$1,056.59 PF 1.19 على الكل، والصفقات الجديدة لوحدها +$873.87 PF 1.47.

## 2. الملف الأول: core/smc_entry_engine.py — بوابة V2

### 2.1 قبل (السطور اللي بتقرر مصير الزون)
```
    if zone_type and higher_timeframe_aligned:
        details["setup_type"] = "CONTINUATION"
    elif zone_type and details["sweep"]:
        details["setup_type"] = "REVERSAL"
    else:
        zone_type, zone = None, None
```

### 2.2 بعد
```
    if zone_type and higher_timeframe_aligned:
        details["setup_type"] = "CONTINUATION"
    elif zone_type and details["sweep"]:
        details["setup_type"] = "REVERSAL"
    elif zone_type:
        # V2 [2026-12-04]: a retested zone with neither HTF alignment nor a
        # sweep is admitted as UNALIGNED instead of being discarded.
        details["setup_type"] = "UNALIGNED"
```
ملاحظة: مفيش شرط جديد ولا رقم جديد. الزون لازم تكون لسه عدّت على نفس شروط الريتيست القديمة (السعر دخل الزون وقفل جوّاها)، الفرق الوحيد إنها ما بتترميش خلاص.

### 2.3 قبل (سطر التأكيد)
```
    confirmed = bool(confirmed and details["setup_type"])
```

### 2.4 بعد
```
    confirmed = bool(confirmed)
```
سبب ده: setup_type بقى ممكن يكون UNALIGNED، والشرط القديم كان بيرجع False لأي قيمة غير CONTINUATION/REVERSAL، فكان هيرمي الصفقات الجديدة كلها ويخلي التعديل بلا أثر. تأكد إن باقي شروط confirmed زي ما هي، السطر ده بس هو اللي بيتغير.

### 2.5 بصمة اللوج (سطرين في أول الملف، بعد الاستيرادات، مش منطق)
```
SMC_ENGINE_REVISION = "v2-unaligned-2026-12-04"
print(f"[SMC_ENGINE] revision={SMC_ENGINE_REVISION} setup_gate=UNALIGNED_ALLOWED")
```
مهم: برنت الاستيراد ده مش بيتنفذ في الريبلاي (الريبلاي بيستورد نسخة معدّلة من المحرك). عشان كده تأكيد إن V2 شغال في البوت بيكون من اللوج، والريبلاي بيتأكد من الكود نفسه.

## 3. الملف الثاني: execution/tp_monitor.py — حارس أقل لوت

### 3.1 المشكلة بالأرقام
- MULTI_TP_PROFILE لـ SMC: TP1 نص الصفقة عند 1.2R، TP2 30% عند 2.5R، TP3 20% عند 4.0R (وهو نفسه TP_FINAL اللي بيروح للبروكر).
- `_round_volume` بتعمل: `steps = int((vol + 1e-9) // step); return max(step, round(steps*step, 2))`.
- عند 0.01 لوت: 0.5 × 0.01 = 0.005 ← خطوة واحدة 0.01 ← `close_vol = 0.01` = الصفقة كلها.
- النتيجة: `process_tp_ladders` بتقفل الصفقة كلها عند 1.2R. ده مش رأي، ده 195 صفقة من 198 في حملة 29 نوفمبر.

### 3.2 قبل (السطرين اللي بيتحسب فيهم الحجم)
```
                close_vol = _round_volume(symbol, min(total_vol, target_volume))

                if close_vol <= 0.0 or total_vol <= 0.0:
```

### 3.3 بعد
```
                close_vol = _round_volume(symbol, min(total_vol, target_volume))

                if total_vol > 0.0 and close_vol >= total_vol - 1e-9:
                    later_levels = [
                        lv for lv in levels
                        if lv.get('label') != next_level.get('label')
                        and lv.get('label') not in set(closed or [])
                    ]
                    if later_levels:
                        mark_target_closed(ticket, next_level['label'])
                        print(
                            "[TP_PARTIAL_SKIPPED_MINLOT] ticket="
                            f"{ticket} label={next_level['label']} "
                            f"vol={total_vol} wanted={target_volume:.4f}"
                        )
                        continue

                if close_vol <= 0.0 or total_vol <= 0.0:
```
(مع تعليق الشرح فوق البلوك زي ما في الباتش)

### 3.4 يعني إيه بالظبط
- لو الجزئي المقرّب = الصفقة كلها، وفيه هدف تاني لسه ما ضربهوش: ما بنقفلش، بنعلّم المستوى الحالي كإنه خلص، وبنكمّل. الصفقة بتكمل لحد TP2 وTP3، والبروكر عنده TP_FINAL مسجّل، فمفيش صفقة بتفضل مفتوحة بدون هدف.
- لو اللوت كبر (0.02 وأكثر): 0.5 × 0.02 = 0.01 وهو أصغر من الصفقة، فالحارس ما بيشتغلش والسلّم بيرجع طبيعي لوحده، بدون أي تعديل تاني.
- لو الجزئي ده هو آخر مستوى: ما بنتخطاهش، بنقفل بيه عادي (يعني السلوك القديم في الحالة الأخيرة بس).
- الصفقة اللي حجمها أصغر من خطوة واحدة عمرها ما توصل هنا، لأن total_vol <= 0.0 بيتفلتر قبلها.

### 3.5 بصمة اللوج (سطرين في أول الملف)
```
TP_LADDER_GUARD_REVISION = "minlot-skip-2026-12-04"
print(f"[TP_LADDER] revision={TP_LADDER_GUARD_REVISION} minlot_guard=on")
```

## 4. الملفين التالت والرابع: SMC مفعّل افتراضيًا

### 4.1 core/settings.py قبل
```
# SMC disabled by default 2026-12-01: replay with documented definitions showed
# no edge at real cost. Code stays in place; set FER3ON_SMC_ENABLED=True to re-enable.
SMC_RUNTIME_ENABLED = os.getenv(
    'FER3ON_SMC_ENABLED', 'False'
).lower() in ('true', '1', 'yes')
```

### 4.2 بعد
```
# SMC enabled by default 2026-12-04: the V2 entry gate (UNALIGNED setups
# admitted) passed the last-chance replay: unmanaged 784 trades, +$1,115.95,
# PF 1.21 against the strict gate's 503 / +$128.47 / PF 1.04.
# Set FER3ON_SMC_ENABLED=False to disable.
SMC_RUNTIME_ENABLED = os.getenv(
    'FER3ON_SMC_ENABLED', 'True'
).lower() in ('true', '1', 'yes')
```
القاعدة الثابتة عند المستخدم: البوت بيتشحن مفعّل، والتعطيل بقى قرار صريح في config.env مش العكس.

### 4.3 config.env.example قبل
```
# SMC strategy: disabled by default (2026-12-01, no replay edge at real cost).
# Code remains in place; set to True to re-enable.
FER3ON_SMC_ENABLED=False
```

### 4.4 بعد
```
# SMC strategy: enabled by default (2026-12-04, V2 entry gate passed the replay).
# Set to False to disable.
FER3ON_SMC_ENABLED=True
```

### 4.5 مهم جدًا عند التشغيل
`core/settings.py` بيقرا الأعلام مرة واحدة وقت الاستيراد. يعني لو `config.env` على جهازه فيه `FER3ON_SMC_ENABLED=False` أو الـ shell فيه المتغير ده، البوت هيقوم بـ SMC مقفول مهما عملنا في الكود. قبل التشغيل لازم:
```
grep -n FER3ON_SMC_ENABLED config.env
env | grep FER3ON_SMC
```
والاتنين لازم يكونوا True أو مش موجودين خالص. السطر اللي في config.env بيكسب الافتراضي اللي في الكود.

## 5. فصل التغييرين (لو واحد منهم بوّظ)
- `[SMC_ENGINE] revision=v2-unaligned-2026-12-04 setup_gate=UNALIGNED_ALLOWED` ← V2 شغال.
- `[TP_LADDER] revision=minlot-skip-2026-12-04 minlot_guard=on` ← الحارس شغال.
- `[TP_PARTIAL_SKIPPED_MINLOT] ticket=... label=TP1 vol=0.01 wanted=0.0050` ← حارس اشتغل على صفقة فعلية.
- الصفقات الجديدة من V2 بتبان في اللوج كـ `🎯 SMC_ENTRY ... Grade:... | Adv:...` بنفس شكل القديم، بس العدد بيرتفع. مفيش علامة setup_type في اللوج اللايف (main.py مش بيسجلها)، فالفصل العملي بين التغييرين بيتم من الريبلاي (القسم 6) مش من اللوج اللايف.
- لو حصلت مشكلة وV2 هو السبب: `FER3ON_SMC_ENABLED=False` في config.env + إعادة تشغيل، وده بيرجّع البوت لسلوك ما قبل V2 بدون لمس الكود.
- لو حصلت مشكلة والحارس هو السبب: revert للكوميت بتاع tp_monitor بس (`git revert -n <commit>` بعدين checkout للملف)، أو رجوع الفرع كله (القسم 8).

## 6. بوابة التحقق — لازم تعدّي قبل أي لمس للبوت
كلها على الريبلاي، بنفس بيانات حملة 29 نوفمبر ونفس التكاليف (0.01 لوت، 1000 دولار، سبريد 0.30 دولار/أونصة)، والنسخة FULL (الإدارة اللايف كاملة) هي الحكم:

| # | الفحص | النجاح | الفشل |
|---|---|---|---|
| 1 | عدد صفقات SMC في FULL = عددها في V2 غير المُدار | 784 ± 2 (الدخول ما اتغيرش، الخروج بس) | أي فرق أكبر من كده يعني الحارس بيأثر على الدخول، وده غلط |
| 2 | صفقات SMC اللي بتقفل عند TP1 | 0 (كانت 195) | أي رقم أكبر من صفر |
| 3 | صفقات SMC اللي بتوصل الهدف الكامل | = كل صفقات SMC (كانت 3) | أي رقم أقل |
| 4 | صافي SMC في FULL | > 0 وPF >= 1.00 (كان -$222.10 PF 0.92) | لو طلع <= 0، الشغل ده مش بيتشحن |
| 5 | إخفاقات التدقيق | 0 fills غير مصنّفة، 0 passive failures | أي إخفاق |
| 6 | الحارس على البيع والشراء | الحارس بيتخطى مستويات في الاتجاهين، وعدد مرات التخطي = عدد الصفقات اللي مستواها الأول أصغر من خطوة | تخطي في اتجاه واحد بس |
| 7 | صفقة بدون هدف | 0 صفقات مفتوحة بدون TP مسجّل وبدون SL | أي صفقة كده |
| 8 | البيسلاين | البوابة الصارمة لسه بتطلع 503 صفقة +$128.47 PF 1.04 بهامش صغير | لو البيسلاين نفسه اتحرك، الحارس بيأثر في حاجة تانية، وقّف |

تحذير لازم يتقال بصراحة: النتيجة المتوقعة من الحارس إن الصفقة كلها تمشي لحد 4.0R (TP_FINAL) أو تضرب الوقف. يعني التوزيع بيتحول من 1.2R لنهاية 4R، وده مش نفس UNMANAGED (اللي بيقفل عند هدف الاستراتيجية الأساسي). فحتى لو كل الفحوصات التانية عدّت، الفحص 4 هو اللي بيقرر. لو الفحص 4 فشل، البديل المطروح (تغيير سطر واحد إضافي، مش في الباتش ده): عند أقل لوت يتخطى السلّم كله ويرجع لهدف الاستراتيجية الأساسي. الاختيار بين الاتنين بيتم بأرقام الريبلاي، مش بالرأي.

## 7. النشر (بعد ما القسم 6 يعدّي)
1. `git fetch` ثم `git checkout feature/smc-v2-enable-2026-12-04` على نسخة الشغل، أو `git am` للباتش على 5806465.
2. `grep -n FER3ON_SMC_ENABLED config.env` (القسم 4.5).
3. `python3 -m py_compile core/smc_entry_engine.py execution/tp_monitor.py core/settings.py`.
4. إعادة تشغيل البوت (بقرار المستخدم: الحساب الحالي ولا حساب تجريبي تاني — لسه مفتوح).
5. في أول دقيقة من اللوج: لازم يبان السطرين `[SMC_ENGINE] revision=v2-...` و`[TP_LADDER] revision=minlot-...`. لو واحد منهم مش موجود، البوت شغال بكود قديم، وقّف.
6. أول صفقة SMC جديدة: اتأكد إنها اتفتحت بـ TP_FINAL مسجّل عند البروكر، وإن أول إغلاق جزئي (لو حصل) مش بيقفل الصفقة كلها.
7. أول مرة يطلع `[TP_PARTIAL_SKIPPED_MINLOT]`: قارن الـ ticket بحجم الصفقة. لو الحجم أكبر من 0.01، ده باج، وقّف.

## 8. الرجوع
- أسرع رجوع بدون كود: `FER3ON_SMC_ENABLED=False` في config.env + إعادة تشغيل. البوت بيرجع لسلوك 1 ديسمبر (SMC مقفول، DAILY بيكمل).
- رجوع كامل: `git revert` للكوميت ده على الفرع، أو `git checkout 5806465 -- core/smc_entry_engine.py execution/tp_monitor.py core/settings.py config.env.example`.
- الباتش reversible بالكامل: `git apply -R fer3on-v2-ladder-2026-12-04.patch`.
- مفيش migrations ولا ملفات بيانات بتتغير. كل حاجة في 4 ملفات نصية.

## 9. اللي مش بنلمسه
- IMPULSE_RETEST: زي ما هو.
- main.py، بوابة الدخول العامة، إدارة المخاطر، MAX_OPEN_TRADES، المضاعفات.
- main: ممنوع. الفرع ده بيتدمج بقرار المستخدم بس.
