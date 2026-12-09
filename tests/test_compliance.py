import asyncio

import pytest

from app.agents import compliance


@pytest.fixture(autouse=True)
def _index(client):  # build the RAG index so findings carry citations
    yield


def rules_fired(title, body, channel="linkedin"):
    return {f["rule_id"] for f in compliance.run_rules(title, body, channel)}


def test_clean_copy_passes():
    body = "The Zava Thermostat learns your schedule in about a week. Learn more at zava.example."
    assert rules_fired("Zava Thermostat", body) == set()


@pytest.mark.parametrize("text,rule", [
    ("The best camera you can buy. Learn more.", "CLM-001"),
    ("100% unhackable video. Learn more.", "CLM-002"),
    ("Guaranteed savings every month. Learn more.", "CLM-002"),
    ("Cut energy use by 40% this winter. Learn more.", "CLM-003"),
    ("Get 20% off today. Shop now.", "LEG-001"),
    ("Smarter than Fabrikam. Learn more.", "LEG-002"),
    ("Our eco-friendly hub. Learn more.", "LEG-003"),
    ("Email jane.doe@example.com to learn more.", "PRV-001"),
    ("ZAVA makes life easy. Learn more.", "BRD-001"),
    ("Meet the Zava home hub. Learn more.", "BRD-002"),
    ("Wow! Amazing! Learn more.", "TON-001"),
    ("This is AMAZING tech. Learn more.", "TON-002"),
    ("Cheap smart home tech. Learn more.", "TON-003"),
    ("Hey guys, learn more.", "INC-001"),
    ("A smart home for you.", "EFF-001"),
])
def test_each_rule_detects_violation(text, rule):
    assert rule in rules_fired("", text)


def test_discount_percentage_is_not_a_statistic():
    assert "CLM-003" not in rules_fired("", "Get 20% off. Terms apply. Shop now.")


def test_channel_limits_and_sms_rules():
    fired = rules_fired("", "x" * 200, "sms")
    assert {"CHN-001", "CHN-002"} <= fired
    long_subject = "A" * 61
    assert "CHN-001" in rules_fired(long_subject, "Learn more.", "email")


def test_finding_messages_quote_trimmed_match():
    msgs = [f["message"] for f in compliance.run_rules("", "100% secure. Learn more.", "linkedin")]
    assert "Prohibited absolute claim '100%'." in msgs


def test_findings_cite_knowledge_base():
    findings = compliance.run_rules("", "The best camera. Learn more.", "linkedin")
    assert findings[0]["citation"], "every finding should cite the governing guideline"


def test_score_and_pass_threshold():
    assert compliance.score_findings([{"severity": "critical"}]) == 65
    assert compliance.score_findings([{"severity": "low"}] * 50) == 0


def test_review_blocks_critical():
    review = asyncio.run(compliance.review("", "100% guaranteed results. Learn more.", "linkedin"))
    assert review["has_critical"] and not review["passed"] and review["requires_legal"]


def test_auto_fix_resolves_violations():
    text = "Hey guys, the best Zava hub is 100% unhackable!! Email me at a@b.com. Get 20% off"
    findings = compliance.run_rules("", text, "linkedin")
    title, fixed, applied = compliance.auto_fix("", text, "linkedin", findings)
    remaining = compliance.run_rules(title, fixed, "linkedin")
    assert compliance.score_findings(remaining) >= compliance.PASS_SCORE
    assert not any(f["severity"] == "critical" for f in remaining)
    assert "Terms apply." in fixed and "a@b.com" not in fixed and fixed[0].isupper()


def test_auto_fix_uses_approved_source_from_knowledge_base():
    text = "Save up to 23% on heating and cooling. Learn more."
    _, fixed, _ = compliance.auto_fix("", text, "email", compliance.run_rules("", text, "email"))
    assert "Zava internal study of 1,200 homes" in fixed
    assert "CLM-003" not in rules_fired("", fixed, "email")


def test_auto_fix_keeps_cta_when_trimming_banner():
    text = "A highly rated security camera for every room of the house, day and night, all year round. Shop now."
    _, fixed, _ = compliance.auto_fix("Zava SecureCam", text, "web_banner",
                                      compliance.run_rules("Zava SecureCam", text, "web_banner"))
    assert len(fixed) <= 90 and "Shop now." in fixed
