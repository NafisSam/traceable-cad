"""Language detection and UI labels (interface text only; medical text comes from the KB)."""
from __future__ import annotations

from .textnorm import has_persian, tokens

FA_MISSING_TAG = "[EN — PLACEHOLDER fa]"

_FINGLISH_MARKERS = {"shab", "khab", "hast", "nist", "dalhore", "sargije", "sargijeh", "mikonam", "kardam",
                     "shodam", "mishe", "mishodam", "dashtam", "ehsas", "hoshiyari", "ghash", "az", "ro",
                     "toye", "tooye", "va", "bale", "nemidoonam", "khordam", "behtar", "hafte",
                     "ruz", "rooz", "saat", "sare", "saram", "gij", "miraft", "bimar", "doctor", "doktor"}


def detect_lang(text: str) -> str:
    """fa for Persian script or Finglish (>=2 marker words), else en."""
    if has_persian(text):
        return "fa"
    toks = set(tokens(text))
    return "fa" if len(toks & _FINGLISH_MARKERS) >= 2 else "en"


def tr(value, lang: str) -> str:
    """Pick KB text in `lang`; English-only text in a fa report is tagged as a missing translation."""
    if value is None:
        return ""
    if isinstance(value, dict):
        if value.get(lang):
            return value[lang]
        en = value.get("en") or next(iter(value.values()), "")
        return f"{en} {FA_MISSING_TAG}" if lang == "fa" else en
    return f"{value} {FA_MISSING_TAG}" if lang == "fa" and not has_persian(str(value)) else str(value)


LABELS = {
    "en": {
        "strategy_log": "Question strategy log", "top_candidates": "Top candidates by separation",
        "dir": "ltr", "title": "Traceable CAD report", "statement": "Patient statement",
        "actions": "Actions taken", "question": "Question", "answer": "Answer", "stop": "Stop reason",
        "ddx": "Differential diagnosis", "priority": "Priority (-2..+2)", "urgency": "Urgency",
        "tier": "Base tier", "for": "Evidence for", "against": "Evidence against", "prove": "How to prove",
        "rule_out": "How to rule out", "limits": "Limits", "plan": "Conditional plan", "if": "IF",
        "then": "THEN", "must_not": "Must not", "safety_net": "Safety-net (patient)", "pathways": "Safety pathways",
        "ledger": "Uncertainty ledger", "counterfactuals": "Counterfactuals", "trace": "Trace",
        "dropped": "Lines dropped by the audit gate", "manifest": "Run manifest", "rejected": "Rejected",
        "chosen": "Chosen", "none": "none", "ask_prefix": "Question", "your_answer": "Answer: ",
        "patient_prompt": "Patient statement: ", "excluded": "Excluded (blocked) hypotheses",
        "unmapped": "Unmapped phrases", "unknown": "Still unknown (never treated as absent)",
        "uncertain": "Uncertain findings", "applicability": "Applicability rejections",
        "kb_warnings": "KB warnings / PLACEHOLDERs", "rejected_obs": "Rejected observations",
        "would_fire": "would fire", "would_not_fire": "would not fire", "if_answer": "If the answer had been",
        "decision_changes": "decision changes", "report_written": "Report written to",
        "phases": "Strategies", "considered": "Considered, not prioritised", "not_indicated": "Not indicated now (and why)",
        "not_triggered": "Not triggered (source scope does not cover this patient)", "mandatory": "MANDATORY",
        "conditional": "conditional on", "cap": "priority cap", "applicability_unknown": "Applicability unknown (missing demographic) — line kept, flagged",
        "unexplained": "Unexplained findings — needs clinician review", "ai_draft": "AI-drafted, pending physician review",
    },
    "fa": {
        "strategy_log": "روش انتخاب پرسش‌ها", "top_candidates": "پرسش‌های برتر بر اساس قدرت تمایز",
        "dir": "rtl", "title": "گزارش CAD قابل ردیابی", "statement": "گفته بیمار",
        "actions": "اقدام‌های انجام‌شده", "question": "پرسش", "answer": "پاسخ", "stop": "دلیل توقف",
        "ddx": "تشخیص افتراقی", "priority": "اولویت (‎-2..+2)", "urgency": "فوریت",
        "tier": "رده پایه", "for": "شواهد موافق", "against": "شواهد مخالف", "prove": "راه اثبات",
        "rule_out": "راه رد کردن", "limits": "محدودیت‌ها", "plan": "برنامه شرطی", "if": "اگر",
        "then": "آنگاه", "must_not": "نباید", "safety_net": "هشدارهای ایمنی (بیمار)", "pathways": "مسیرهای ایمنی",
        "ledger": "دفتر عدم‌قطعیت", "counterfactuals": "حالت‌های خلاف واقع", "trace": "ردیابی",
        "dropped": "سطرهای حذف‌شده توسط دروازه ممیزی", "manifest": "مشخصات اجرا", "rejected": "ردشده",
        "chosen": "انتخاب‌شده", "none": "هیچ", "ask_prefix": "پرسش", "your_answer": "پاسخ: ",
        "patient_prompt": "گفته بیمار: ", "excluded": "فرضیه‌های مسدودشده",
        "unmapped": "عبارت‌های نگاشت‌نشده", "unknown": "هنوز نامعلوم (هرگز «منفی» فرض نمی‌شود)",
        "uncertain": "یافته‌های نامطمئن", "applicability": "رد به دلیل کاربردپذیری منبع",
        "kb_warnings": "هشدارهای پایگاه دانش / PLACEHOLDER", "rejected_obs": "مشاهده‌های ردشده",
        "would_fire": "فعال می‌شد", "would_not_fire": "فعال نمی‌شد", "if_answer": "اگر پاسخ این بود",
        "decision_changes": "تغییر تصمیم", "report_written": "گزارش ذخیره شد در",
        "phases": "مرحله‌ها", "considered": "بررسی‌شده، در اولویت نیست", "not_indicated": "فعلاً اندیکاسیون ندارد (و چرا)",
        "not_triggered": "فعال نشد (دامنه منبع این بیمار را پوشش نمی‌دهد)", "mandatory": "الزامی",
        "conditional": "مشروط به", "cap": "سقف اولویت", "applicability_unknown": "کاربردپذیری نامعلوم (داده جمعیتی ناقص) — سطر حفظ و علامت‌گذاری شد",
        "unexplained": "یافته‌های توضیح‌داده‌نشده — نیاز به بررسی پزشک", "ai_draft": "پیش‌نویس هوش مصنوعی، در انتظار بازبینی پزشک",
    },
}
