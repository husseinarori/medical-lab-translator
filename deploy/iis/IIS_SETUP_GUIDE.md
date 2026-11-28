# دليل نشر Medical & Lab Report Translator على IIS (Windows / Windows Server)

نظراً لأن واجهة **Streamlit** تعتمد على اتصال **WebSockets** المستمر، ونواة **FastAPI** تعتمد على خادم **ASGI (Uvicorn)**، فإن الطريقة القياسية والمعتمدة لرفعهما على **IIS** هي استخدام **IIS كـ Reverse Proxy** عبر وحدتي `URL Rewrite` و`Application Request Routing (ARR)`، مع تشغيل تطبيقي بايثون في الخلفية على `127.0.0.1`.

> ملاحظة: لا تستخدم `wfastcgi` القديمة؛ لأنها متوقفة ولا تدعم WebSockets الخاصة بـ Streamlit أو ASGI الخاصة بـ FastAPI.

---

## الخطوة 1: تجهيز مكونات IIS المطلوبة

1. **تفعيل IIS + WebSocket Protocol** من:
   `Turn Windows features on or off` (أو Server Manager في Windows Server):
   - `Internet Information Services`
   - `World Wide Web Services` -> `Application Development Features` -> فعّل **`WebSocket Protocol`** (مهم جداً لكي لا يعلق Streamlit على شاشة التحميل!).
2. **تثبيت إضافتَي IIS الرسميتين من مايكروسوفت:**
   - **URL Rewrite 2.1**
   - **Application Request Routing (ARR 3.0)**
3. **تفعيل Proxy داخل ARR:**
   - افتح **IIS Manager**.
   - اضغط على اسم السيرفر في الشجرة اليسرى (مستوى السيرفر الرئيسي).
   - افتح **Application Request Routing Cache**.
   - من القائمة اليمنى اضغط **Server Proxy Settings...**.
   - ضع علامة صح على **Enable proxy** ثم اضغط **Apply**.

---

## الخطوة 2: تشغيل FastAPI و Streamlit في الخلفية (كخدمات Windows)

تم تجهيز ملفين جاهزين للتشغيل داخل `deploy\iis\`:
- `deploy\iis\run_fastapi.bat` — يشغّل FastAPI على `127.0.0.1:8001`
- `deploy\iis\run_streamlit.bat` — يشغّل Streamlit على `127.0.0.1:8501` ويربطه تلقائياً بـ `http://127.0.0.1:8001`

### الطريقة الموصى بها للإنتاج (باستخدام NSSM):
حمّل أداة [NSSM](https://nssm.cc/) وثبّت الخدمتين من موجه أوامر **كمدير (Administrator)**:

```powershell
# خدمة FastAPI
nssm install MedicalTranslatorAPI "C:\Users\haror\.gemini\antigravity\scratch\medical-lab-translator\deploy\iis\run_fastapi.bat"
nssm set MedicalTranslatorAPI AppDirectory "C:\Users\haror\.gemini\antigravity\scratch\medical-lab-translator"
nssm start MedicalTranslatorAPI

# خدمة Streamlit
nssm install MedicalTranslatorUI "C:\Users\haror\.gemini\antigravity\scratch\medical-lab-translator\deploy\iis\run_streamlit.bat"
nssm set MedicalTranslatorUI AppDirectory "C:\Users\haror\.gemini\antigravity\scratch\medical-lab-translator"
nssm start MedicalTranslatorUI
```

*(للتجربة السريعة قبل تثبيت NSSM، يمكنك تشغيل ملفي `.bat` يدوياً في نافذتين).*

---

## الخطوة 3: إنشاء الموقع في IIS وربط `web.config`

1. افتح **IIS Manager** -> كلك يمين على **Sites** -> **Add Website...**
2. أدخل:
   - **Site name:** `MedicalLabTranslator`
   - **Physical path:** `C:\Users\haror\.gemini\antigravity\scratch\medical-lab-translator\deploy\iis`
     *(هذا المجلد يحتوي بالفعل على ملف `web.config` الجاهز!)*
   - **Port / Host name:** مثلاً المنفذ `80` أو `8080` أو اسم الدومين/الـ IP الخاص بالسيرفر.
3. تأكد أن حساب التشغيل (`NSSM` / `LocalSystem` أو حساب المستخدم) يملك صلاحية قراءة وكتابة على مجلد `data\` لحفظ قاعدة بيانات `SQLite` (`data\medical_reports.db`).

---

## الخطوة 4: تجربة الموقع بعد النشر

بعد تشغيل الخدمتين والموقع في IIS:
- افتح الواجهة عبر IIS: `http://localhost/` (أو `http://your-server-ip:port/`)
- افتح فحص الـ API: `http://localhost/health`
- افتح وثائق Swagger: `http://localhost/docs`

---

## استكشاف الأخطاء الشائعة

| المشكلة | السبب والحل |
|---|---|
| صفحة Streamlit تبقى على `Please wait...` | تأكد من تفعيل **WebSocket Protocol** في ميزات IIS وأن المنفذ `8501` يعمل. |
| خطأ `502.3 Bad Gateway` | خدمة FastAPI (`8001`) أو Streamlit (`8501`) غير شغالة، أو لم يتم تفعيل `Enable proxy` في ARR. |
| خطأ `500.50` في URL Rewrite | أضف `HTTP_X_FORWARDED_HOST` و`HTTP_X_FORWARDED_PROTO` في `Allowed Server Variables` داخل IIS، أو أزل قسم `<serverVariables>` من `web.config`. |
| النشر تحت مسار فرعي مثل `/medical/` بدلاً من الجذر | أضف `--server.baseUrlPath=/medical` إلى أمر Streamlit في `run_streamlit.bat` وعدّل قاعدة `web.config` لتمرر المسار. |
