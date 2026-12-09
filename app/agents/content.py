"""Content Creator agent: channel-specific copy grounded in brand knowledge (RAG).

LIVE:      Azure OpenAI writes the copy from the brief + retrieved guidelines.
SIMULATED: deterministic templates that weave in the brief's key messages and the
           retrieved product facts. Key messages are used verbatim on purpose: if
           the brief contains risky claims, the Compliance agent must catch them.
"""
from __future__ import annotations

import re

from app import llm, rag
from app.agents import compliance

CHANNEL_LABELS = {
    "email": "Email", "linkedin": "LinkedIn post", "x": "X post", "instagram": "Instagram caption",
    "sms": "SMS", "web_banner": "Web banner", "blog": "Blog intro",
}


def _first_sentence(text: str) -> str:
    return re.split(r"(?<=[.!?])\s+", text.strip())[0] if text else ""


def grounding(campaign: dict) -> dict:
    product = campaign.get("product") or "Zava"
    facts = rag.search(f"{product} approved claim", 2)
    product_fact = next((h for h in facts if product.lower() in h["section"].lower()), facts[0] if facts else None)
    channel_specs = rag.search("channel specifications characters", 3)
    voice = rag.search("voice principles warm confident clear", 1)
    return {"product_fact": product_fact, "channel_specs": channel_specs, "voice": voice}


def _local_copy(campaign: dict, channel: str, g: dict) -> tuple[str, str]:
    product = campaign.get("product") or "Zava"
    audience = campaign.get("audience") or "homeowners"
    objective = (campaign.get("objective") or "discover what's new").rstrip(".")
    msgs = [m.strip().rstrip(".!? ") for m in (campaign.get("key_messages") or []) if m.strip()]
    lead = msgs[0] if msgs else f"{product} makes everyday living a little easier"
    second = msgs[1] if len(msgs) > 1 else ""
    fact = _first_sentence(g["product_fact"]["text"]) if g.get("product_fact") else ""

    if channel == "email":
        title = f"{product}: {lead}"
        body = (f"Hi there,\n\n{lead}. {fact}\n\n" + (f"{second}.\n\n" if second else "")
                + f"Built for {audience}, so you can {objective.lower()}.\n\nLearn more at zava.example.\n\nThe Zava team")
    elif channel == "linkedin":
        title = f"{product} for {audience}"
        body = (f"{lead}. {fact} " + (f"{second}. " if second else "")
                + f"We designed {product} for {audience} who want to {objective.lower()}. "
                  "Learn more at zava.example. #SmartHome #Zava")
    elif channel == "x":
        title = f"{product} on X"
        body = f"{lead}. " + (f"{second}. " if second else "") + "Learn more: zava.example #SmartHome"
    elif channel == "instagram":
        title = f"{product} lifestyle caption"
        body = f"{lead}. " + (f"{second}. " if second else "") + "Discover more via the link in bio. #ZavaHome #SmartHome"
    elif channel == "sms":
        title = f"{product} SMS"
        body = f"Zava: {lead}. Learn more at zava.example. Reply STOP to opt out."
    elif channel == "web_banner":
        title = product
        body = f"{lead}. Shop now."
    else:  # blog
        title = f"How {product} helps {audience} {objective.lower()}"
        body = (f"{lead}. {fact}\n\n" + (f"{second}. " if second else "")
                + f"In this post we look at how {audience} are using {product} day to day, "
                  f"and what that means for anyone who wants to {objective.lower()}.\n\nDiscover the full story at zava.example.")
    return title.strip(), body.strip()


async def generate(campaign: dict, channel: str) -> dict:
    g = grounding(campaign)
    sources = [h["citation"] for h in ([g["product_fact"]] if g.get("product_fact") else []) + g["channel_specs"] + g["voice"]]
    ctx = "\n".join(f"- {h['citation']}: {h['text']}" for h in
                    ([g["product_fact"]] if g.get("product_fact") else []) + g["channel_specs"] + g["voice"])
    result = await llm.chat_json(
        "You are the Zava content creator. Write on-brand marketing copy for ONE channel. Follow the brand "
        "guidelines and channel limits in the context. Use only approved claims. "
        'Return JSON {"title": "...", "body": "..."}. For email the title is the subject line.',
        f"Guidelines:\n{ctx}\n\nCampaign: {campaign.get('name')}\nProduct: {campaign.get('product')}\n"
        f"Audience: {campaign.get('audience')}\nObjective: {campaign.get('objective')}\n"
        f"Key messages: {campaign.get('key_messages')}\nChannel: {CHANNEL_LABELS.get(channel, channel)}",
        temperature=0.7)
    if result and result.get("body"):
        return {"title": str(result.get("title", ""))[:200], "body": str(result["body"]),
                "mode": "azure-openai", "sources": sources}
    title, body = _local_copy(campaign, channel, g)
    return {"title": title, "body": body, "mode": "local-template", "sources": sources}


async def revise(title: str, body: str, channel: str, findings: list[dict], feedback: str = "") -> dict:
    """Self-correction: rewrite copy to resolve compliance findings and/or reviewer feedback."""
    issues = "\n".join(f"- [{f['severity']}] {f['message']} Fix: {f['suggestion']}" for f in findings)
    result = await llm.chat_json(
        "You are the Zava content editor. Rewrite the copy to resolve every listed issue and the reviewer "
        "feedback while keeping the message and channel format. Never invent statistics or sources. "
        'Return JSON {"title": "...", "body": "...", "changes": ["..."]}.',
        f"Channel: {channel}\nTitle: {title}\nBody: {body}\n\nIssues:\n{issues}\n\nReviewer feedback: {feedback or 'none'}",
        temperature=0.3)
    if result and result.get("body"):
        return {"title": str(result.get("title", title)), "body": str(result["body"]),
                "changes": result.get("changes", []), "mode": "azure-openai"}
    new_title, new_body, applied = compliance.auto_fix(title, body, channel, findings)
    changes = [f"Applied {r}: {compliance.RULES_BY_ID[r].name}" for r in applied]
    if feedback:
        changes.append("Reviewer feedback recorded (local mode applies policy fixes only; edit copy manually for "
                       "free-form feedback).")
    return {"title": new_title, "body": new_body, "changes": changes, "mode": "local-policy-fixer"}
