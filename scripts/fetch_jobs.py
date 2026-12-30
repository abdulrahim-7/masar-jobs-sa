#!/usr/bin/env python3
"""
Daily job feed updater for Abdulrahim Jobs (Abdulrahim Almalki, Assoc CIPD).

Uses ONLY sanctioned, public, and user-authorized sources:
1. Public RSS/Atom feeds listed in `scripts/feeds.json` (or RSS_FEEDS env var).
2. Optional user-authorized IMAP inbox reader for official LinkedIn / Indeed / Bayt
   Job Alert emails (configured via ALERT_EMAIL, ALERT_IMAP_HOST, ALERT_APP_PASSWORD).
3. Optional Telegram morning digest (TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID).

Standard library only — no third-party dependencies needed.
"""

from __future__ import annotations

import datetime as dt
import email
import email.header
import hashlib
import html
import imaplib
import json
import os
import re
import ssl
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DATA_PATH = ROOT / "data" / "jobs.json"
FEEDS_PATH = ROOT / "scripts" / "feeds.json"

MAX_AGE_DAYS = int(os.getenv("MAX_JOB_AGE_DAYS", "45"))
MAX_TOTAL_JOBS = int(os.getenv("MAX_TOTAL_JOBS", "80"))

# Programs excluded due to age eligibility (user is over 30)
EXCLUDED_KEYWORDS = [
    "tamheer", "تمهير", "neom grow", "grow program",
]

# Relevance keywords tailored to Abdulrahim Almalki (CIPD Level 5, entry-level HR / GDP)
ROLE_KEYWORDS = [
    "hr coordinator", "hr assistant", "hr officer", "hr generalist",
    "hr specialist", "hr operations", "hr associate", "hr intern",
    "human resources", "people and culture", "people & culture",
    "employee relations", "talent acquisition", "cipd",
    "graduate development", "gdp", "fresh graduate",
    "موارد بشرية", "منسق موارد", "مساعد موارد", "أخصائي موارد", "تطوير الخريجين",
]

LOCATION_KEYWORDS = [
    "saudi", "ksa", "riyadh", "jeddah", "taif", "makkah", "mecca",
    "dammam", "khobar", "dhahran", "eastern province", "neom", "red sea",
    "al-kharj", "alkharj", "diriyah", "qiddiya",
    "السعودية", "الرياض", "جدة", "الطائف", "مكة", "الدمام", "الخبر", "الظهران", "نيوم", "البحر الأحمر",
]

ENTRY_HINTS = [
    "0-1", "0–1", "0 - 1", "0-2", "0–2", "0 - 2", "1 year", "entry", "entry-level",
    "fresh graduate", "graduate", "gdp", "intern", "trainee",
    "coordinator", "assistant", "associate", "officer", "junior", "حديث تخرج", "منسق", "مساعد",
]

STRETCH_HINTS = [
    "director", "head of", "vp ", "chief ", "5+", "6+", "7+", "8+", "10+",
    "5 - 7", "5-7", "4-5", "4–5", "senior manager", "hrbp manager", "manager",
]


def clean_text(raw: str) -> str:
    txt = html.unescape(raw or "")
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt


def normalize_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        return ""
    parsed = urllib.parse.urlparse(url)
    # Strip tracking query parameters for reliable deduplication
    qs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=False)
    filtered = [(k, v) for k, v in qs if not k.lower().startswith(("utm_", "trk", "ref", "fbclid", "gclid"))]
    return urllib.parse.urlunparse((
        parsed.scheme.lower(),
        parsed.netloc.lower(),
        parsed.path.rstrip("/"),
        "",
        urllib.parse.urlencode(filtered),
        "",
    ))


def job_id_from_url(url: str) -> str:
    return "auto_" + hashlib.sha1(normalize_url(url).encode("utf-8")).hexdigest()[:12]


def is_excluded(title: str, summary: str) -> bool:
    blob = f"{title} {summary}".lower()
    return any(k in blob for k in EXCLUDED_KEYWORDS)


def is_relevant(title: str, summary: str) -> bool:
    if is_excluded(title, summary):
        return False
    blob = f"{title} {summary}".lower()
    has_role = any(k in blob for k in ROLE_KEYWORDS)
    has_loc = any(k in blob for k in LOCATION_KEYWORDS)
    return has_role and (has_loc or "cipd" in blob or "saudi" in blob)


def classify_job(title: str, summary: str) -> tuple[str, str, int, list[str], bool, bool]:
    blob = f"{title} {summary}".lower()
    is_gdp = any(k in blob for k in ["graduate development", "gdp", "graduate program", "تطوير الخريجين"])
    is_saudi = any(k in blob for k in ["saudi national", "saudi only", "saudis only", "للسعوديين", "توطين"])
    tags: list[str] = []

    if is_saudi:
        tags.append("للسعوديين")
    if is_gdp:
        tags.append("برنامج خريجين")
    if "cipd" in blob:
        tags.append("CIPD")

    if any(h in blob for h in STRETCH_HINTS) and not is_gdp:
        level = "stretch"
        exp_label = "متقدم / توسّع"
        score = 72
    elif any(h in blob for h in ENTRY_HINTS) or is_gdp:
        level = "entry"
        exp_label = "دخول / حديث تخرج"
        score = 92
    else:
        level = "mid"
        exp_label = "متوسط (راجع الخبرة المطلوبة)"
        score = 81

    if is_saudi:
        score += 3
    if "cipd" in blob:
        score += 2
    if is_gdp:
        score += 2
    score = min(98, score)

    if not tags:
        tags.append("موارد بشرية")
    return level, exp_label, score, tags, is_saudi, is_gdp


def detect_region(text: str) -> tuple[str, str]:
    low = text.lower()
    if any(k in low for k in ["red sea", "shura", "البحر الأحمر"]):
        return "البحر الأحمر", "البحر الأحمر"
    if any(k in low for k in ["jeddah", "makkah", "mecca", "جدة", "مكة"]):
        return "جدة ومكة", "جدة ومكة"
    if any(k in low for k in ["taif", "الطائف"]):
        return "الطائف", "الطائف"
    if any(k in low for k in ["dammam", "khobar", "dhahran", "eastern", "الدمام", "الخبر", "الظهران", "الشرقية"]):
        return "الشرقية", "الشرقية"
    if any(k in low for k in ["neom", "نيوم"]):
        return "نيوم", "نيوم"
    if any(k in low for k in ["riyadh", "الرياض"]):
        return "الرياض", "الرياض"
    return "المملكة العربية السعودية", "الرياض"


def parse_rss_date(raw: str | None) -> str:
    if not raw:
        return dt.date.today().isoformat()
    raw = raw.strip()
    try:
        parsed = email.utils.parsedate_to_datetime(raw)
        return parsed.date().isoformat()
    except Exception:
        pass
    m = re.search(r"(\d{4}-\d{2}-\d{2})", raw)
    if m:
        return m.group(1)
    return dt.date.today().isoformat()


def fetch_rss_feeds() -> list[dict[str, Any]]:
    feeds: list[dict[str, str]] = []
    if FEEDS_PATH.exists():
        try:
            cfg = json.loads(FEEDS_PATH.read_text(encoding="utf-8"))
            feeds.extend([f for f in cfg.get("feeds", []) if f.get("url", "").strip()])
        except Exception as exc:
            print(f"[warn] Could not read feeds.json: {exc}")

    env_feeds = os.getenv("RSS_FEEDS", "").strip()
    if env_feeds:
        for u in [x.strip() for x in env_feeds.split(",") if x.strip()]:
            feeds.append({"name": "RSS", "source": "RSS Feed", "url": u})

    found: list[dict[str, Any]] = []
    for feed in feeds:
        url = feed["url"].strip()
        source = feed.get("source") or feed.get("name") or "RSS Feed"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "AbdulrahimJobsDigest/1.0 (+personal-job-tracker)"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                xml_bytes = resp.read()
            root = ET.fromstring(xml_bytes)
        except Exception as exc:
            print(f"[warn] RSS fetch failed for {url}: {exc}")
            continue

        # Support both RSS <item> and Atom <entry>
        items = root.findall(".//item")
        if not items:
            items = root.findall(".//{http://www.w3.org/2005/Atom}entry")

        for item in items:
            title = clean_text(
                item.findtext("title")
                or item.findtext("{http://www.w3.org/2005/Atom}title")
                or ""
            )
            link = (item.findtext("link") or "").strip()
            if not link:
                link_el = item.find("{http://www.w3.org/2005/Atom}link")
                if link_el is not None:
                    link = (link_el.attrib.get("href") or "").strip()
            # Unwrap Google Alerts redirect URLs if present
            if "google.com/url?" in link:
                qs = urllib.parse.parse_qs(urllib.parse.urlparse(link).query)
                if "url" in qs:
                    link = qs["url"][0]

            desc = clean_text(
                item.findtext("description")
                or item.findtext("{http://www.w3.org/2005/Atom}summary")
                or item.findtext("{http://www.w3.org/2005/Atom}content")
                or ""
            )
            pub_raw = (
                item.findtext("pubDate")
                or item.findtext("{http://www.w3.org/2005/Atom}updated")
                or item.findtext("{http://www.w3.org/2005/Atom}published")
            )
            if not title or not link or not is_relevant(title, desc):
                continue

            level, exp_label, score, tags, is_saudi, is_gdp = classify_job(title, desc)
            city, region = detect_region(f"{title} {desc}")
            found.append({
                "id": job_id_from_url(link),
                "title": title[:140],
                "titleEn": title[:140],
                "company": feed.get("name", "Employer"),
                "city": city,
                "region": region,
                "source": source,
                "url": link,
                "postedDate": parse_rss_date(pub_raw),
                "level": level,
                "expLabel": exp_label,
                "score": score,
                "tags": tags,
                "isSaudi": is_saudi,
                "isGdp": is_gdp,
                "whyFit": "وظيفة جديدة مضافة تلقائياً عبر تنبيهات RSS — راجع التفاصيل وتقدّم بخطاب التقديم الإنجليزي الجاهز.",
                "summary": desc[:320],
            })
    return found


def decode_mime_header(value: str) -> str:
    parts = email.header.decode_header(value or "")
    out = []
    for text, charset in parts:
        if isinstance(text, bytes):
            out.append(text.decode(charset or "utf-8", errors="replace"))
        else:
            out.append(text)
    return "".join(out)


def fetch_imap_alerts() -> list[dict[str, Any]]:
    """
    Optional: reads official LinkedIn / Indeed / Bayt job alert emails from
    the user's own mailbox when ALERT_EMAIL, ALERT_APP_PASSWORD, and
    ALERT_IMAP_HOST are configured as GitHub Secrets.
    """
    addr = os.getenv("ALERT_EMAIL", "").strip()
    pwd = os.getenv("ALERT_APP_PASSWORD", "").strip()
    host = os.getenv("ALERT_IMAP_HOST", "imap.gmail.com").strip()
    if not addr or not pwd:
        return []

    found: list[dict[str, Any]] = []
    since_date = (dt.date.today() - dt.timedelta(days=3)).strftime("%d-%b-%Y")
    url_re = re.compile(r'https?://[^\s"\'<>)]+')

    try:
        ctx = ssl.create_default_context()
        with imaplib.IMAP4_SSL(host, 993, ssl_context=ctx) as mail:
            mail.login(addr, pwd)
            mail.select("INBOX")
            status, data = mail.search(None, f'(SINCE "{since_date}")')
            if status != "OK":
                return []
            ids = data[0].split()[-40:]
            for msg_id in ids:
                st, msg_data = mail.fetch(msg_id, "(RFC822)")
                if st != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                    continue
                msg = email.message_from_bytes(msg_data[0][1])
                sender = decode_mime_header(msg.get("From", "")).lower()
                subject = decode_mime_header(msg.get("Subject", ""))
                if not any(s in sender for s in ["linkedin", "indeed", "bayt", "naukrigulf", "sabbar", "google alerts"]):
                    continue

                body_text = ""
                if msg.is_multipart():
                    for part in msg.walk():
                        ctype = part.get_content_type()
                        if ctype in ("text/plain", "text/html"):
                            payload = part.get_payload(decode=True)
                            if payload:
                                body_text += "\n" + payload.decode(part.get_content_charset() or "utf-8", errors="replace")
                else:
                    payload = msg.get_payload(decode=True)
                    if payload:
                        body_text = payload.decode(msg.get_content_charset() or "utf-8", errors="replace")

                source = "Job Alert"
                if "linkedin" in sender:
                    source = "LinkedIn"
                elif "indeed" in sender:
                    source = "Indeed SA"
                elif "bayt" in sender:
                    source = "بيت.كوم (Bayt)"
                elif "naukrigulf" in sender:
                    source = "Naukrigulf"
                elif "sabbar" in sender:
                    source = "صبّار (Sabbar)"

                links = [u for u in url_re.findall(body_text) if any(k in u.lower() for k in ["job", "career", "vacancy", "viewjob"])]
                if not links:
                    continue
                primary_link = links[0].rstrip(".,;")
                plain_summary = clean_text(body_text)[:300]
                if not is_relevant(subject, plain_summary):
                    continue
                level, exp_label, score, tags, is_saudi, is_gdp = classify_job(subject, plain_summary)
                city, region = detect_region(f"{subject} {plain_summary}")
                found.append({
                    "id": job_id_from_url(primary_link),
                    "title": clean_text(subject)[:140],
                    "titleEn": clean_text(subject)[:140],
                    "company": source,
                    "city": city,
                    "region": region,
                    "source": source,
                    "url": primary_link,
                    "postedDate": dt.date.today().isoformat(),
                    "level": level,
                    "expLabel": exp_label,
                    "score": score,
                    "tags": tags,
                    "isSaudi": is_saudi,
                    "isGdp": is_gdp,
                    "whyFit": "تم استخراجها تلقائياً من تنبيه البريد الرسمي في صندوقك.",
                    "summary": plain_summary,
                })
    except Exception as exc:
        print(f"[warn] IMAP alert read failed: {exc}")
    return found


def send_telegram_digest(new_jobs: list[dict[str, Any]]) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id or not new_jobs:
        return

    top = new_jobs[:10]
    lines = [f"Abdulrahim Jobs — تم العثور على {len(new_jobs)} وظيفة جديدة مناسبة اليوم:"]
    for i, j in enumerate(top, 1):
        lines.append(f"\n{i}. {j['title']}\n   {j['company']} · {j['city']} ({j['source']})\n   {j['url']}")
    text = "\n".join(lines)[:3900]

    payload = urllib.parse.urlencode({"chat_id": chat_id, "text": text, "disable_web_page_preview": "true"}).encode("utf-8")
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=payload, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            print(f"[ok] Telegram sent (HTTP {resp.status})")
    except Exception as exc:
        print(f"[warn] Telegram send failed: {exc}")


def main() -> None:
    existing_data: dict[str, Any] = {"jobs": []}
    if DATA_PATH.exists():
        existing_data = json.loads(DATA_PATH.read_text(encoding="utf-8"))

    existing_jobs: list[dict[str, Any]] = existing_data.get("jobs", [])
    seen_urls = {normalize_url(j.get("url", "")) for j in existing_jobs if j.get("url")}
    seen_keys = {f"{j.get('company','').strip().lower()}|{j.get('title','').strip().lower()}" for j in existing_jobs}

    candidates = fetch_rss_feeds() + fetch_imap_alerts()
    new_jobs: list[dict[str, Any]] = []
    for job in candidates:
        u_key = normalize_url(job.get("url", ""))
        t_key = f"{job.get('company','').strip().lower()}|{job.get('title','').strip().lower()}"
        if not u_key or u_key in seen_urls or t_key in seen_keys:
            continue
        seen_urls.add(u_key)
        seen_keys.add(t_key)
        new_jobs.append(job)

    today = dt.date.today()
    merged = new_jobs + existing_jobs

    # Prune very old non-official-portal listings
    kept: list[dict[str, Any]] = []
    for j in merged:
        if j.get("source") == "بوابة رسمية" or j.get("isGdp"):
            kept.append(j)
            continue
        try:
            d = dt.date.fromisoformat(str(j.get("postedDate", ""))[:10])
            if (today - d).days <= MAX_AGE_DAYS:
                kept.append(j)
        except Exception:
            kept.append(j)

    rank = {"entry": 0, "mid": 1, "stretch": 2}
    kept.sort(key=lambda j: (rank.get(j.get("level", "mid"), 1), -(j.get("score") or 80), str(j.get("postedDate", ""))), reverse=False)
    # Within same level, sort newest first
    kept.sort(key=lambda j: (rank.get(j.get("level", "mid"), 1), -dt.date.fromisoformat(str(j.get("postedDate", today.isoformat()))[:10]).toordinal() if re.match(r"^\d{4}-\d{2}-\d{2}", str(j.get("postedDate", ""))) else 0))
    kept = kept[:MAX_TOTAL_JOBS]

    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = {
        "lastUpdated": now_utc,
        "lastUpdatedLabel": today.isoformat(),
        "profileOwner": "Abdulrahim Almalki, Assoc CIPD",
        "jobs": kept,
    }
    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    DATA_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"[ok] Existing: {len(existing_jobs)} | New added: {len(new_jobs)} | Total kept: {len(kept)}")
    send_telegram_digest(new_jobs)


if __name__ == "__main__":
    main()
