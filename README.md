# Abdulrahim Jobs (PWA + Daily Auto-Updater)

تطبيق ويب قابل للتثبيت على الجوال (**iPhone & Android**) مخصّص لـ **Abdulrahim Almalki, Assoc CIPD**، يجمع وظائف الموارد البشرية وبرامج الخريجين المناسبة في السعودية، مع خطابات تقديم وملخص احترافي **باللغة الإنجليزية فقط** دون ادعاء خبرة عمل سابقة في الـ HR، ونظام تحديث يومي تلقائي عبر **GitHub Actions**.

## محتويات المشروع
- `index.html`: واجهة التطبيق (PWA) تعمل بالعربية RTL والخطابات بالإنجليزية، وتقرأ تلقائياً من `data/jobs.json`.
- `manifest.webmanifest` + `sw.js` + `icons/`: ملفات التثبيت على الشاشة الرئيسية للجوال والعمل السريع دون انقطاع.
- `data/jobs.json`: قائمة الوظائف الحقيقية (محدّثة يومياً تلقائياً).
- `scripts/fetch_jobs.py`: سكربت Python بدون مكتبات خارجية يقرأ:
  1. روابط **RSS العامة** (مثل تنبيهات Google Alerts) المضافة في `scripts/feeds.json` أو متغير `RSS_FEEDS`.
  2. (اختياري) رسائل **تنبيهات الوظائف الرسمية** (`LinkedIn / Indeed / Bayt / Sabbar / Naukrigulf`) من بريدك عبر IMAP.
  3. (اختياري) إرسال ملخص صباحي تلقائي على **Telegram**.
- `.github/workflows/update-jobs.yml`: يعمل تلقائياً **كل 6 ساعات** (6:00 صباحاً، 12:00 ظهراً، 6:00 مساءً، 12:00 منتصف الليل بتوقيت الرياض / `03:00, 09:00, 15:00, 21:00 UTC`)، يحدّث `data/jobs.json`، وينشر التطبيق مجاناً على **GitHub Pages**.

## 1) رفع التطبيق وتفعيل التحديث التلقائي (مجاني 100%)
1. أنشئ مستودع جديد (Repository) على GitHub (مثلاً `masar-jobs-sa`).
2. ارفع جميع الملفات الموجودة داخل هذا المجلد إلى فرع `main`.
3. من إعدادات المستودع: **Settings → Pages → Source: GitHub Actions**.
4. من **Settings → Actions → General → Workflow permissions**: اختر **Read and write permissions**.
5. سيظهر لك رابط تطبيقك المباشر على شكل: `https://<username>.github.io/masar-jobs-sa/`.

## 2) تثبيته كتطبيق على جوالك
- **iPhone (Safari)**: افتح الرابط في Safari ← اضغط زر المشاركة (↑) ← **إضافة إلى الشاشة الرئيسية (Add to Home Screen)**.
- **Android (Chrome)**: افتح الرابط في Chrome ← اضغط **تثبيت التطبيق** بالأعلى ← **Install**.

## 3) ربط المصادر اليومية (اختياري عبر GitHub Secrets)
من **Settings → Secrets and variables → Actions** أضف ما يناسبك:
- `RSS_FEEDS`: روابط RSS العامة مفصولة بفاصلة (مثل Google Alerts RSS لوظائف HR entry-level في السعودية).
- `ALERT_EMAIL` / `ALERT_IMAP_HOST` / `ALERT_APP_PASSWORD`: لقراءة تنبيهات الوظائف الرسمية من بريدك تلقائياً *(استخدم App Password مخصصاً ولا تضع كلمة مرور البريد الأساسية)*.
- `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID`: لإرسال إشعار يومي على تيليجرام بكل الوظائف الجديدة فقط.

## تشغيل يدوي للاختبار محلياً
```bash
python3 scripts/fetch_jobs.py
python3 -m http.server 8080
```
ثم افتح `http://localhost:8080`.
