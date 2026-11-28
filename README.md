# Medical & Lab Report Translator 🩺

نظام متكامل ثنائي اللغة (العربية / الإنجليزية) لتبسيط قراءة التحاليل المخبرية وتقارير الأشعة والملاحظات الطبية، ومقارنتها بالمعدلات المرجعية حسب العمر والجنس، وربط المؤشرات المتداخلة، وتوليد أسئلة ذكية ومرتبة للطبيب المختص مع حفظ السجلات محلياً في `SQLite`.

---

> ⚠️ **تنويه طبي إلزامي (Important Medical Disclaimer):**
>
> هذه الأداة مخصّصة لأغراض **التوعية الصحية وتبسيط المصطلحات والرموز الطبية وتحضير الأسئلة المناسبة لمناقشتها مع الطبيب فقط**. النتائج والتفسيرات والروابط الواردة في هذا النظام **لا تُعدّ تشخيصاً طبياً أو خطة علاجية**، ولا تغني بأي حال عن استشارة الطبيب المختص وتقييمه السريري المباشر.
>
> *This tool is strictly intended for health literacy, simplifying medical/laboratory terminology, and preparing physician consultation questions. It is NOT a medical diagnostic tool and does not replace professional medical advice.*

---

## المزايا الرئيسية

1. **استخراج مرن وآمن للبيانات (`Parser Engine`):**
   - يدعم النصوص الحرة، الجداول المنسوخة من المختبرات، ملفات `CSV` / `TXT` / `JSON`، والملاحظات المختلطة (تحاليل + أشعة + اختصارات سريرية ولاتينية).
   - يستخرج العمر والجنس وتاريخ التقرير تلقائياً عند وجودها في النص، وينقي المدخلات من المحارف غير الآمنة.
2. **معرفة طبية ومعدلات مرجعية ديموغرافية (`Reference Knowledge`):**
   - يغطي أكثر من **36 مؤشراً مخبرياً** عبر: صورة الدم (`CBC`)، المؤشرات الالتهابية (`CRP`, `ESR`)، السكر والدهون (`GLU`, `HbA1c`, `CHOL`, `LDL`, `HDL`, `TG`)، وظائف الكبد (`ALT`, `AST`, `ALP`, `GGT`, `TBIL`, `DBIL`, `ALB`, `TP`)، الكلى والأملاح (`CREAT`, `BUN`, `UREA`, `eGFR`, `URIC`, `NA`, `K`, `CA`)، الفيتامينات ومخزون الحديد (`VitD`, `B12`, `Folate`, `Ferritin`, `Iron`, `TIBC`)، والغدة الدرقية (`TSH`, `FT4`, `FT3`).
   - يغطي **28+ مصطلحاً طبياً وإشعاعياً ولاتينياً** شائعاً (مثل `Hepatomegaly`, `Hepatic Steatosis`, `Pleural Effusion`, `Atelectasis`, `Cardiomegaly`, `Hydronephrosis`, `WNL`, `NPO`, `PRN`, `BID/TID`, `R/O`).
   - تحويل تلقائي للوحدات الدولية (`mmol/L`, `umol/L`, `mmol/mol`, `g/L`, `pmol/L`, `nmol/L`).
   - مراعاة العمر والجنس (مثل اختلاف مرجع `HGB`, `RBC`, `HCT`, `CREAT`, `ALT`, `HDL`, `Ferritin`, `ESR`, و`ALP` لدى الأطفال).
3. **تصنيف واضح وربط منطقي (`Translator & Correlator Engines`):**
   - تصنيف كل مؤشر إلى: `normal` / `low` / `high` / `borderline` / `needs_context`.
   - ربط المؤشرات ببعضها (مثل: نمط فقر الدم والحديد، تداخل الفيريتين مع الالتهاب الحاد، تأثير فقر الدم على `ESR`، الترابط الأيضي مع الكبد الدهني، توازن السوائل مقابل وظائف الكلى، ومحور الغدة الدرقية والدهون).
   - توليد قائمة أسئلة مرتبة حسب الأولوية لطرحها على الطبيب، مع إمكانية تنزيلها بصيغة `Markdown`.
4. **تتبع تاريخي ومقارنة في `SQLite` + واجهة `FastAPI` و`Streamlit`:**
   - حفظ التقارير والقياسات في `data/medical_reports.db`.
   - مقارنة أي تقريرين محفوظين وحساب الفروقات ونسب التغير، وعرض منحنيات تطور المؤشرات عبر الزمن.

---

## هيكل المشروع

```text
medical-lab-translator/
├── app/
│   ├── __init__.py
│   ├── config.py                # الإعدادات، المسارات، ونصوص التنويه الطبي الإلزامي
│   ├── models.py                # نماذج Pydantic للمدخلات والمخرجات والمقارنات
│   ├── reference_knowledge.py   # قاموس المؤشرات، التحويلات، والمصطلحات الإشعاعية واللاتينية
│   ├── parser_engine.py         # محرك الاستخراج والتطبيع من النصوص والملفات
│   ├── translator_engine.py     # محرك التقييم المرجعي والشرح الإنساني
│   ├── correlator_engine.py     # محرك ربط المؤشرات وتوليد أسئلة الطبيب
│   ├── database.py              # طبقة SQLite والتتبع الزمني والمقارنات
│   └── main.py                  # تطبيق FastAPI ومسارات الـ API
├── dashboard/
│   ├── __init__.py
│   └── app.py                   # واجهة Streamlit التفاعلية ثنائية اللغة
├── tests/
│   ├── conftest.py
│   ├── test_parser_engine.py
│   ├── test_translator_and_correlator.py
│   └── test_database_and_api.py
├── requirements.txt
└── README.md
```

---

## التشغيل السريع (Windows PowerShell)

### 1. تفعيل البيئة الافتراضية
```powershell
cd C:\Users\haror\.gemini\antigravity\scratch\medical-lab-translator
.\.venv\Scripts\Activate.ps1
```

### 2. تشغيل واجهة برمجة التطبيقات (`FastAPI`)
```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```
- الوثائق التفاعلية (Swagger UI): `http://127.0.0.1:8000/docs`
- فحص الحالة: `http://127.0.0.1:8000/health`

### 3. تشغيل الواجهة التفاعلية (`Streamlit`)
في نافذة طرفية ثانية:
```powershell
cd C:\Users\haror\.gemini\antigravity\scratch\medical-lab-translator
.\.venv\Scripts\python.exe -m streamlit run dashboard/app.py
```

---

## نقاط النهاية الرئيسية (`FastAPI Endpoints`)

| المسار | الطريقة | الوصف |
|---|---|---|
| `/health` | `GET` | فحص جاهزية الخادم وقاعدة البيانات وعدد المؤشرات والمصطلحات |
| `/api/v1/reports/analyze` | `POST` | تحليل نص تقرير مخبري/طبي وحفظه اختيارياً |
| `/api/v1/reports/upload` | `POST` | رفع ملف تقرير نصي (`.txt`, `.csv`, `.tsv`, `.json`, `.md`, `.log`) |
| `/api/v1/reports` | `GET` | استعراض سجل التقارير المحفوظة |
| `/api/v1/reports/{report_id}` | `GET` / `DELETE` | عرض تفاصيل تقرير محفوظ أو حذفه |
| `/api/v1/reports/compare/{previous_id}/{current_id}` | `GET` | مقارنة مؤشرات تقريرين عبر الزمن |
| `/api/v1/markers/{marker_code}/trend` | `GET` | تتبع القراءات التاريخية لمؤشر محدد |
| `/api/v1/knowledge/markers` | `GET` | استعراض والبحث في قاموس المؤشرات المرجعية |

---

## تشغيل الاختبارات

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
