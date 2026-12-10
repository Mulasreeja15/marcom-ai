"""Compliance Reviewer agent.

Two layers:
1. Deterministic policy engine (always on): rules derived from the brand
   knowledge base, each finding cites the governing guideline via RAG.
2. Azure OpenAI "second opinion" (when configured): catches subtler issues such
   as implied claims or off-brand tone. LLM findings can add risk, never remove it.

Each rule also carries a deterministic fixer, used by the Content agent's
self-correction loop when no LLM is configured.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from app import llm, rag

SEVERITY_WEIGHT = {"critical": 35, "high": 15, "medium": 8, "low": 3}
PASS_SCORE = 70
I = re.IGNORECASE

CHANNEL_LIMITS = {  # channel -> (title limit, body limit)
    "email": (60, None), "x": (None, 280), "sms": (None, 160), "web_banner": (40, 90),
    "linkedin": (None, 700), "instagram": (None, 300),
}
PRODUCTS = ["Zava Home Hub", "Zava Thermostat", "Zava SecureCam", "Zava Energy Insights"]
CAPS_ALLOW = {"HVAC", "STOP", "USB", "WIFI", "HDR", "LED", "FAQ", "MATTER", "FDIC", "FINRA"}


@dataclass
class Hit:
    excerpt: str
    message: str
    suggestion: str


@dataclass
class Rule:
    id: str
    name: str
    category: str
    severity: str
    citation_query: str
    check: Callable[[str, str, str], list[Hit]]          # (title, body, channel) -> hits
    fix: Callable[[str, str, str], tuple[str, str]] | None = None
    requires_legal: bool = False


def _excerpt(text: str, m: re.Match, pad: int = 30) -> str:
    s, e = max(m.start() - pad, 0), min(m.end() + pad, len(text))
    return ("…" if s else "") + text[s:e].replace("\n", " ") + ("…" if e < len(text) else "")


def _sub_map(mapping: dict[str, str]) -> Callable[[str, str, str], tuple[str, str]]:
    """Fixer that replaces each regex key with its replacement in title and body."""
    def fix(title: str, body: str, channel: str) -> tuple[str, str]:
        for pat, rep in mapping.items():
            title = re.sub(pat, rep, title, flags=I)
            body = re.sub(pat, rep, body, flags=I)
        return title, body
    return fix


def _pattern_check(pattern: str, message: str, suggestion: str, flags: int = I):
    rx = re.compile(pattern, flags)

    def check(title: str, body: str, channel: str) -> list[Hit]:
        text = f"{title}\n{body}"
        seen, hits = set(), []
        for m in rx.finditer(text):
            key = m.group(0).lower()
            if key in seen:
                continue
            seen.add(key)
            word = m.group(0).strip()
            hits.append(Hit(_excerpt(text, m), message.format(m=word), suggestion.format(m=word)))
        return hits
    return check


# ---------------------------------------------------------------- rule checks
SUPERLATIVES = {
    r"\bbest[- ]in[- ]class\b": "highly rated", r"\bthe best\b": "a highly rated",
    r"(?<!\w)#1\b": "highly rated", r"\bnumber one\b": "highly rated", r"\bno\. ?1\b": "highly rated",
    r"\bworld'?s leading\b": "trusted", r"\bfastest\b": "fast", r"\bbest\b": "great",
}
ABSOLUTES = {
    r"\bguaranteed savings\b": "savings designed for your home", r"\bguaranteed\b": "designed to help",
    r"\bguarantees?\b": "aims", r"(?<![\w#])100% ?": "", r"\bnever fails\b": "is built to be reliable",
    r"\brisk[- ]free\b": "easy to try", r"\bcompletely secure\b": "designed with privacy first",
    r"\bunhackable\b": "protected with end-to-end encryption", r"\bcures?\b": "helps with",
}
GREEN = {
    r"\beco[- ]friendly\b": "energy-aware", r"\benvironmentally friendly\b": "energy-aware",
    r"\bcarbon[- ]neutral\b": "designed to help you reduce energy use",
    r"\bplanet[- ]friendly\b": "energy-aware", r"\bzero emissions\b": "lower energy use",
    r"\bsustainable\b": "energy-conscious", r"\bgreen(er)?\b": "energy-smart",
}
AVOID_TONE = {r"\bcheap\b": "affordable", r"\bkiller\b": "standout", r"\brevolutionary\b": "smarter",
              r"\binsane(ly)?\b": "remarkable"}
INCLUSIVE = {r"\bhey guys\b": "hi everyone", r"\bguys\b": "everyone", r"\bmanpower\b": "workforce",
             r"\bblacklist\b": "blocklist", r"\bwhitelist\b": "allowlist",
             r"\bmaster bedroom\b": "primary bedroom", r"\bcrazy\b": "remarkable",
             r"\bgrandfathered\b": "legacy", r"\bclick here\b": "learn more"}
COMPETITORS = r"\b(Fabrikam|Northwind(?: Traders)?|Contoso|Litware)\b"
STAT = re.compile(r"(?<![\w#$£€])(?!100%)\d+(?:\.\d+)?\s?(?:%(?!\s?(?:off|APR)\b)|x\b|times\b)", I)
PROMO = re.compile(r"[$£€]\s?\d|\d+%\s?off|\bdiscount|\bfree (?:trial|shipping)|\bsale\b|\bpromo(?:tion)?\b"
                   r"|\bspecial offer\b|\blimited[- ]time\b|\bcoupon\b", I)
EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b")
PHONE = re.compile(r"(?<!\w)\+?\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}(?!\w)")
CTA = re.compile(r"\b(learn more|shop now|get started|discover|try it free|sign up|buy now|shop|explore|"
                 r"find out|book|register|download|reply stop)\b", I)


def _stats_check(title: str, body: str, channel: str) -> list[Hit]:
    text = f"{title}\n{body}"
    m = STAT.search(text)
    if not m:
        return []
    if re.search(r"source:\s*\[to be confirmed", text, I):
        return [Hit(_excerpt(text, m), "Statistic uses a placeholder source that Legal must confirm.",
                    "Replace the placeholder with the documented source from the approved fact sheet.")]
    if re.search(r"\*\s*source:", text, I):
        return []
    return [Hit(_excerpt(text, m), f"Numeric claim '{m.group(0).strip()}' has no footnote or source line.",
                "Add a '*' marker and a '*Source: …' line, and use 'up to' wording for savings.")]


def approved_source(stat: str) -> str | None:
    """RAG-grounded fix: look up the approved source line for this exact statistic
    in the product fact sheet instead of inventing one."""
    number = re.sub(r"[^\d.%x]", "", stat.lower())
    for hit in rag.search(f"{number} approved claim source", 4):
        if number and number in hit["text"].replace(" ", ""):
            m = re.search(r'"(\*Source:[^"]+)"', hit["text"])
            if m:
                return m.group(1)
    return None


def _stats_fix(title: str, body: str, channel: str) -> tuple[str, str]:
    text = f"{title}\n{body}"
    m = STAT.search(text)
    if not m or re.search(r"\*\s*source:", text, I):
        return title, body
    source = approved_source(m.group(0)) or "*Source: [to be confirmed by Legal]."
    body = STAT.sub(lambda x: x.group(0).rstrip() + "*", body, count=1)
    if "*" not in body:  # stat was in the title
        title = STAT.sub(lambda x: x.group(0).rstrip() + "*", title, count=1)
    sep = " " if channel in ("sms", "x", "web_banner") else "\n\n"
    return title, body.rstrip() + f"{sep}{source}"


def _promo_check(title: str, body: str, channel: str) -> list[Hit]:
    text = f"{title}\n{body}"
    m = PROMO.search(text)
    if m and not re.search(r"terms apply", text, I):
        return [Hit(_excerpt(text, m), f"Promotional language ('{m.group(0)}') without the 'Terms apply.' disclaimer.",
                    "Append 'Terms apply.' and the offer end date; route to Legal.")]
    return []


def _append(suffix: str) -> Callable[[str, str, str], tuple[str, str]]:
    def fix(title: str, body: str, channel: str) -> tuple[str, str]:
        sep = "\n\n" if "\n" in body else " "
        return title, body.rstrip() + sep + suffix
    return fix


def _pii_check(title: str, body: str, channel: str) -> list[Hit]:
    text = f"{title}\n{body}"
    hits = [Hit(_excerpt(text, m), f"Personal data detected ({kind}).",
                "Remove personal contact details; point to zava.example/support instead.")
            for kind, rx in (("e-mail address", EMAIL), ("phone number", PHONE)) for m in rx.finditer(text)]
    return hits


def _pii_fix(title: str, body: str, channel: str) -> tuple[str, str]:
    for rx in (EMAIL, PHONE):
        body = rx.sub("zava.example/support", body)
        title = rx.sub("zava.example/support", title)
    return title, body


def _brand_case_check(title: str, body: str, channel: str) -> list[Hit]:
    text = f"{title}\n{body}"
    rx = re.compile(r"\b(ZAVA|zava|ZaVa)\b(?!\.example)")
    return [Hit(_excerpt(text, m), f"Brand name written as '{m.group(0)}'.", "Write the brand as 'Zava'.")
            for m in rx.finditer(text)][:3]


def _brand_case_fix(title: str, body: str, channel: str) -> tuple[str, str]:
    rx = re.compile(r"\b(ZAVA|zava|ZaVa)\b(?!\.example)")
    return rx.sub("Zava", title), rx.sub("Zava", body)


_PRODUCT_RX = re.compile(r"\bzava\s+(home\s*hub|thermostat|secure\s?cam|energy\s+insights)\b", I)


def _canonical(match: str) -> str:
    key = re.sub(r"\s+", "", match.lower())
    for p in PRODUCTS:
        if re.sub(r"\s+", "", p.lower()) == key:
            return p
    return match


def _product_check(title: str, body: str, channel: str) -> list[Hit]:
    text = f"{title}\n{body}"
    return [Hit(_excerpt(text, m), f"Trademarked product name written as '{m.group(0)}'.",
                f"Write it exactly as '{_canonical(m.group(0))}'.")
            for m in _PRODUCT_RX.finditer(text) if m.group(0) != _canonical(m.group(0))]


def _product_fix(title: str, body: str, channel: str) -> tuple[str, str]:
    f = lambda s: _PRODUCT_RX.sub(lambda m: _canonical(m.group(0)), s)  # noqa: E731
    return f(title), f(body)


def _exclaim_check(title: str, body: str, channel: str) -> list[Hit]:
    n = f"{title}\n{body}".count("!")
    return [Hit(f"{n} exclamation marks", f"Uses {n} exclamation marks (max 1).",
                "Keep at most one exclamation mark; let the benefit carry the energy.")] if n > 1 else []


def _exclaim_fix(title: str, body: str, channel: str) -> tuple[str, str]:
    title = title.replace("!", "")
    first = body.find("!")
    if first >= 0:
        body = body[: first + 1] + body[first + 1:].replace("!", ".")
    return title, body


_CAPS = re.compile(r"\b[A-Z]{4,}\b")


def _caps_check(title: str, body: str, channel: str) -> list[Hit]:
    text = f"{title}\n{body}"
    words = sorted({m.group(0) for m in _CAPS.finditer(text)} - CAPS_ALLOW - {"ZAVA"})
    return [Hit(", ".join(words), f"ALL-CAPS emphasis: {', '.join(words)}.",
                "Use sentence case; reserve capitals for acronyms.")] if words else []


def _caps_fix(title: str, body: str, channel: str) -> tuple[str, str]:
    f = lambda s: _CAPS.sub(lambda m: m.group(0) if m.group(0) in CAPS_ALLOW else m.group(0).capitalize(), s)  # noqa: E731
    return f(title), f(body)


def _length_check(title: str, body: str, channel: str) -> list[Hit]:
    t_lim, b_lim = CHANNEL_LIMITS.get(channel, (None, None))
    hits = []
    if t_lim and len(title) > t_lim:
        hits.append(Hit(title[:60], f"{channel} headline/subject is {len(title)} chars (limit {t_lim}).",
                        f"Shorten to {t_lim} characters or fewer."))
    if b_lim and len(body) > b_lim:
        hits.append(Hit(body[:60] + "…", f"{channel} copy is {len(body)} chars (limit {b_lim}).",
                        f"Shorten to {b_lim} characters or fewer."))
    return hits


def _shorten(text: str, limit: int, keep_tail: str = "") -> str:
    if len(text) <= limit:
        return text
    budget = limit - len(keep_tail) - (1 if keep_tail else 0)
    rest = text
    for part in keep_tail.split(". "):
        rest = rest.replace(part.rstrip(".") + ".", "")
    sentences = re.split(r"(?<=[.!?])\s+", rest.strip())
    out = ""
    for s in sentences:
        if len(out) + len(s) + 1 > budget:
            break
        out = f"{out} {s}".strip()
    if not out:
        out = text[: max(budget - 1, 0)].rsplit(" ", 1)[0] + "…"
    return f"{out} {keep_tail}".strip() if keep_tail else out


def _length_fix(title: str, body: str, channel: str) -> tuple[str, str]:
    t_lim, b_lim = CHANNEL_LIMITS.get(channel, (None, None))
    if t_lim and len(title) > t_lim:
        title = _shorten(title, t_lim)
    if b_lim and len(body) > b_lim:
        sentences = re.split(r"(?<=[.!?])\s+", body.strip())
        keep = [x for x in ("Terms apply.", "Reply STOP to opt out.") if x in body]
        cta = next((s_ for s_ in reversed(sentences) if CTA.search(s_) and s_ not in keep and len(s_) < 40), None)
        tail = " ".join(([cta] if cta else []) + keep)
        body = _shorten(body, b_lim, tail)
    return title, body


def _sms_check(title: str, body: str, channel: str) -> list[Hit]:
    if channel != "sms":
        return []
    hits = []
    if not re.search(r"reply stop to opt out", body, I):
        hits.append(Hit(body[:50], "SMS is missing the 'Reply STOP to opt out' instruction.",
                        "Append 'Reply STOP to opt out.'"))
    if not re.search(r"\bzava\b", body, I):
        hits.append(Hit(body[:50], "SMS does not identify Zava as the sender.", "Start with 'Zava:'."))
    return hits


def _sms_fix(title: str, body: str, channel: str) -> tuple[str, str]:
    if channel != "sms":
        return title, body
    if not re.search(r"\bzava\b", body, I):
        body = "Zava: " + body
    if not re.search(r"reply stop to opt out", body, I):
        body = body.rstrip() + " Reply STOP to opt out."
    return title, body


def _cta_check(title: str, body: str, channel: str) -> list[Hit]:
    if CTA.search(f"{title}\n{body}"):
        return []
    return [Hit(body[:50], "No clear call to action.", "Add one approved CTA such as 'Learn more' or 'Get started'.")]


# ---------------------------------------------------------------- financial services / insurance
REGULATORY = (r"\b(?:FCA|SEC|FINRA|FDIC|regulator|government|federally|state)[- ]"
              r"(?:approved|endorsed|backed|certified|insured|guaranteed)\b"
              r"|\b(?:approved|endorsed|backed|certified) by (?:the )?(?:FCA|SEC|FINRA|FDIC|regulators?|government)\b"
              r"|\bfully regulated\b")
FIN_OVERSTATE = {r"\bcovers everything\b": "helps protect your home", r"\bfully covered\b": "covered within your policy limits",
                 r"\bno exclusions\b": "clear policy terms", r"\bevery claim (?:is )?paid\b": "a straightforward claims process",
                 r"\bclaims? (?:are |is )?always paid\b": "a straightforward claims process",
                 r"\binstant payouts?\b": "a fast claims process", r"\bno credit checks?\b": "credit subject to status",
                 r"\bguaranteed approval\b": "credit subject to status"}
CREDIT = re.compile(r"\bAPR\b|\binterest[- ]free\b|\bpay monthly\b|\bfinanc(?:e|ing)\b|\bspread the cost\b"
                    r"|\bmonthly payments?\b|\bbuy now,? pay later\b", I)
INSURANCE = re.compile(r"\binsurance\b|\binsured\b|\bHome Protect\b|\bcoverage\b|\bpremiums?\b|\bclaims? process\b", I)
CREDIT_DISCLOSURE = "Credit subject to status. Representative example at zava.example/finance. Terms apply."
INSURANCE_DISCLOSURE = "Policy terms, limits and exclusions apply."


def _disclosure_check(trigger: re.Pattern, required: str, what: str, line: str):
    def check(title: str, body: str, channel: str) -> list[Hit]:
        text = f"{title}\n{body}"
        m = trigger.search(text)
        if m and not re.search(required, text, I):
            return [Hit(_excerpt(text, m), f"{what} ('{m.group(0)}') without the required disclosure.",
                        f"Add the approved line: '{line}'")]
        return []
    return check


def _regulatory_fix(title: str, body: str, channel: str) -> tuple[str, str]:
    """Remove the unsupported regulatory claim; never substitute another regulatory statement."""
    f = lambda s: re.sub(r"\s*[-\u2013\u2014,]?\s*(?:and |is |are )?(?:" + REGULATORY + r")", "", s, flags=I)  # noqa: E731
    return f(title), f(body)


def _competitor_fix(title: str, body: str, channel: str) -> tuple[str, str]:
    def f(s: str) -> str:
        s = re.sub(r"\b(?:than|like|vs\.?|versus)\s+" + COMPETITORS, "than before", s, flags=I)
        return re.sub(COMPETITORS, "other brands", s, flags=I)
    return f(title), f(body)


RULES: list[Rule] = [
    Rule("CLM-001", "Unsubstantiated superlative", "claims", "high", "superlative claim best number one substantiation",
         _pattern_check("|".join(SUPERLATIVES), "Unsubstantiated superlative '{m}'.",
                        "Remove or soften (e.g. 'highly rated', 'designed to') unless Legal holds evidence."),
         _sub_map(SUPERLATIVES), requires_legal=True),
    Rule("CLM-002", "Absolute / guaranteed claim", "claims", "critical", "absolute claims guaranteed 100% prohibited",
         _pattern_check("|".join(ABSOLUTES), "Prohibited absolute claim '{m}'.",
                        "Replace with outcome-hedged wording such as 'designed to help'."),
         _sub_map(ABSOLUTES), requires_legal=True),
    Rule("CLM-003", "Statistic without source", "claims", "high", "statistics numeric claims footnote source",
         _stats_check, _stats_fix, requires_legal=True),
    Rule("LEG-001", "Promotion without disclaimer", "legal", "high", "pricing promotions trials disclaimer terms apply",
         _promo_check, _append("Terms apply."), requires_legal=True),
    Rule("LEG-002", "Competitor named", "legal", "critical", "competitor references never name competitors",
         _pattern_check(COMPETITORS, "Competitor '{m}' is named in copy.",
                        "Remove the competitor reference; comparative claims need Legal approval."),
         _competitor_fix, requires_legal=True),
    Rule("LEG-003", "Environmental claim (greenwashing risk)", "legal", "high", "environmental claims eco-friendly greenwashing",
         _pattern_check("|".join(GREEN), "Vague environmental claim '{m}'.",
                        "Use a specific, verifiable statement such as 'helps you track and reduce energy use'."),
         _sub_map(GREEN), requires_legal=True),
    Rule("PRV-001", "Personal data in copy", "privacy", "critical", "privacy personal data email phone",
         _pii_check, _pii_fix, requires_legal=True),
    Rule("BRD-001", "Brand name misspelled", "brand", "medium", "brand name trademarks capital Z",
         _brand_case_check, _brand_case_fix),
    Rule("BRD-002", "Product trademark misuse", "brand", "medium", "product names trademarks written exactly",
         _product_check, _product_fix),
    Rule("TON-001", "Too many exclamation marks", "tone", "low", "punctuation exclamation mark emphasis",
         _exclaim_check, _exclaim_fix),
    Rule("TON-002", "ALL-CAPS emphasis", "tone", "low", "ALL CAPS emphasis punctuation",
         _caps_check, _caps_fix),
    Rule("TON-003", "Off-brand wording", "tone", "medium", "words we avoid cheap killer hype words",
         _pattern_check("|".join(AVOID_TONE), "Off-brand word '{m}'.", "Use the approved alternative from the tone guide."),
         _sub_map(AVOID_TONE)),
    Rule("INC-001", "Non-inclusive language", "inclusivity", "medium", "inclusive language terms to replace",
         _pattern_check("|".join(INCLUSIVE), "Non-inclusive or inaccessible term '{m}'.",
                        "Use the inclusive alternative from the language standard."),
         _sub_map(INCLUSIVE)),
    Rule("CHN-001", "Channel length limit", "channel", "medium", "channel specifications characters limit",
         _length_check, _length_fix),
    Rule("CHN-002", "SMS compliance", "channel", "high", "SMS opt out reply STOP identify sender",
         _sms_check, _sms_fix, requires_legal=True),
    Rule("FIN-001", "Unsupported regulatory claim", "financial", "critical",
         "regulatory endorsement claims approved backed regulator government",
         _pattern_check(REGULATORY, "Unsupported regulatory/endorsement claim '{m}'.",
                        "Remove it. Regulatory status is not an approved marketing claim; Legal supplies any required statement."),
         _regulatory_fix, requires_legal=True),
    Rule("FIN-002", "Credit promotion without disclosure", "financial", "high",
         "credit financing promotions APR pay monthly approved credit disclosure",
         _disclosure_check(CREDIT, r"representative example", "Credit/financing promotion", CREDIT_DISCLOSURE),
         _append(CREDIT_DISCLOSURE), requires_legal=True),
    Rule("FIN-003", "Insurance promotion without disclosure", "financial", "high",
         "insurance promotions cover premiums claims policy terms limits exclusions",
         _disclosure_check(INSURANCE, r"exclusions apply", "Insurance promotion", INSURANCE_DISCLOSURE),
         _append(INSURANCE_DISCLOSURE), requires_legal=True),
    Rule("FIN-004", "Overstated cover or credit terms", "financial", "critical",
         "never overstate cover covers everything no exclusions claims always paid no credit check",
         _pattern_check("|".join(FIN_OVERSTATE), "Misleading financial/insurance claim '{m}'.",
                        "Replace with accurate wording; cover and credit are always subject to terms."),
         _sub_map(FIN_OVERSTATE), requires_legal=True),
    Rule("EFF-001", "Missing call to action", "effectiveness", "low", "calls to action approved one primary",
         _cta_check, _append("Learn more.")),
]
RULES_BY_ID = {r.id: r for r in RULES}


def score_findings(findings: list[dict]) -> int:
    return max(0, 100 - sum(SEVERITY_WEIGHT.get(f["severity"], 0) for f in findings))


def run_rules(title: str, body: str, channel: str) -> list[dict]:
    findings = []
    for rule in RULES:
        hits = rule.check(title, body, channel)
        if not hits:
            continue
        top = rag.search(rule.citation_query, 1)
        citation = top[0]["citation"] if top else ""
        for h in hits:
            findings.append({"rule_id": rule.id, "rule_name": rule.name, "category": rule.category,
                             "severity": rule.severity, "message": h.message, "excerpt": h.excerpt,
                             "suggestion": h.suggestion, "citation": citation, "source": "policy-engine",
                             "requires_legal": rule.requires_legal})
    return findings


async def llm_second_opinion(title: str, body: str, channel: str) -> list[dict]:
    # Retrieve guidance relevant to THIS copy (e.g. the financial-promotions standard for credit/insurance copy).
    guidance = rag.search(f"{channel} tone claims {title} {body[:300]}", 4)
    ctx = "\n".join(f"- {g['citation']}: {g['text'][:400]}" for g in guidance)
    result = await llm.chat_json(
        "You are a strict brand-compliance reviewer. Using ONLY the guidelines provided, list subtle issues "
        "a regex engine would miss (implied claims, fear-based messaging, off-brand tone). "
        'Return JSON {"findings":[{"severity":"low|medium|high","category":"tone|claims|brand",'
        '"message":"...","excerpt":"...","suggestion":"..."}]}. Return an empty list if none.',
        f"Guidelines:\n{ctx}\n\nChannel: {channel}\nTitle: {title}\nBody: {body}", temperature=0.0)
    if not result:
        return []
    out = []
    for f in result.get("findings", [])[:5]:
        sev = f.get("severity") if f.get("severity") in ("low", "medium", "high") else "low"
        out.append({"rule_id": "AI-REVIEW", "rule_name": "AI reviewer", "category": f.get("category", "tone"),
                    "severity": sev, "message": str(f.get("message", ""))[:300],
                    "excerpt": str(f.get("excerpt", ""))[:200], "suggestion": str(f.get("suggestion", ""))[:300],
                    "citation": guidance[0]["citation"] if guidance else "", "source": llm.used(),
                    "requires_legal": f.get("category") == "claims"})
    return out


async def review(title: str, body: str, channel: str) -> dict:
    findings = run_rules(title, body, channel)
    findings += await llm_second_opinion(title, body, channel)
    reviewer = llm.used()
    score = score_findings(findings)
    critical = any(f["severity"] == "critical" for f in findings)
    return {
        "score": score,
        "passed": score >= PASS_SCORE and not critical,
        "has_critical": critical,
        "requires_legal": any(f["requires_legal"] for f in findings),
        "findings": findings,
        "mode": f"policy-engine+{reviewer}" if reviewer != "local" else "policy-engine",
        "rules_evaluated": len(RULES),
    }


def auto_fix(title: str, body: str, channel: str, findings: list[dict]) -> tuple[str, str, list[str]]:
    """Apply deterministic fixers for every rule that fired. Returns (title, body, applied_rule_ids)."""
    fired = {f["rule_id"] for f in findings}
    applied = []
    # Content fixes first, length last so trimming sees the final text.
    for rule in sorted((RULES_BY_ID[r] for r in fired if r in RULES_BY_ID), key=lambda r: r.id == "CHN-001"):
        if rule.fix:
            title, body = rule.fix(title, body, channel)
            applied.append(rule.id)
    title, body = _tidy(title), _tidy(body)
    if "CHN-001" not in applied:
        title, body = _length_fix(title, body, channel)
    return title, body, applied


def _tidy(s: str) -> str:
    s = re.sub(r"[ \t]{2,}", " ", s)
    s = re.sub(r"[ \t]+([.,!?])", r"\1", s)
    s = re.sub(r"([.!?])[.!?]+", r"\1", s)
    # Re-capitalise sentence starts after phrase replacements (skip URLs like zava.example).
    s = re.sub(r"(^|[.!?]\s+|\n)([a-z])(?![a-z]*\.[a-z])", lambda m: m.group(1) + m.group(2).upper(), s)
    s = re.sub(r"\b(a) ([aeiou])", lambda m: ("an" if m.group(1).islower() else "An") + " " + m.group(2), s, flags=I)
    return s.strip()
