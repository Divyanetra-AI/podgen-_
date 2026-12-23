"""
WhatsApp interactive content — the single definition of the five Twilio
Content templates the WhatsApp pipeline sends (buttons and the topic list).

The button / row ids and the {{n}} variable order here must match what
whatsapp_workflow_routes.py fills in and what main.py's webhook maps back
(_INTERACTIVE_REPLIES) — change them together.

    python whatsapp_content_templates.py            # print the definitions (no API calls)
    python whatsapp_content_templates.py --create   # create them in Twilio, print the env lines

--create only creates the Content resources. It never submits anything to
Meta: submit the two approval templates (opening, draft_reminder) from the
Twilio Console (Content Template Builder → the template → Submit for WhatsApp
approval, category Utility). The three in-session ones need no approval.
Reads TWILIO_ACCOUNT_SID / TWILIO_AUTH_TOKEN from .env; prints no secrets.
"""
from __future__ import annotations

import json
import sys

APPROVE_REJECT = [
    {"id": "approve", "title": "Approve and publish"},
    {"id": "reject", "title": "Reject"},
]

TEMPLATES = [
    {
        "env": "TWILIO_TEMPLATE_OPENING_SID",
        "needs_meta_approval": True,
        "friendly_name": "netrasocial_opening_v1",
        "language": "en",
        # {{1}} = greeting + first name ("Good morning Riya"), {{2}} = business.
        # The body must not start with a variable (Meta rejects it), hence the
        # fixed emoji in front.
        "variables": {"1": "Good morning Riya", "2": "Swareach"},
        "types": {
            "twilio/quick-reply": {
                "body": "👋 {{1}}! Your weekly content plan for {{2}} is ready for review. "
                        "Would you like to see this week's topic ideas?",
                "actions": [
                    {"id": "show_topics", "title": "Show my topics"},
                    {"id": "not_this_week", "title": "Not this week"},
                ],
            }
        },
    },
    {
        "env": "TWILIO_TEMPLATE_DRAFT_REMINDER_SID",
        "needs_meta_approval": True,
        "friendly_name": "netrasocial_draft_reminder_v1",
        "language": "en",
        # {{1}} = draft title, {{2}} = business.
        "variables": {"1": "5 Ways AI Agents Cut Support Costs", "2": "Swareach"},
        "types": {
            "twilio/quick-reply": {
                "body": "Reminder: your draft \"{{1}}\" for {{2}} is still waiting for your approval. "
                        "Tap Approve and publish to post it, or Reject to discard it.",
                "actions": APPROVE_REJECT,
            }
        },
    },
    {
        "env": "TWILIO_CONTENT_TOPIC_PICKER_SID",
        "needs_meta_approval": False,
        "friendly_name": "netrasocial_topic_picker_v1",
        "language": "en",
        # {{1}} = business, {{2}}-{{6}} = row names, {{7}}-{{11}} = row descriptions.
        "variables": {
            "1": "Swareach",
            **{str(2 + i): f"Topic {i + 1}" for i in range(5)},
            **{str(7 + i): f"Full title of topic {i + 1}" for i in range(5)},
        },
        "types": {
            "twilio/list-picker": {
                "body": "Here are 5 topic ideas for {{1}} this week. "
                        "Tap Choose a topic to pick one, or reply with a number from 1 to 5.",
                "button": "Choose a topic",
                "items": [
                    {"id": f"topic_{i + 1}", "item": "{{%d}}" % (2 + i), "description": "{{%d}}" % (7 + i)}
                    for i in range(5)
                ],
            }
        },
    },
    {
        "env": "TWILIO_CONTENT_DECISION_SID",
        "needs_meta_approval": False,
        "friendly_name": "netrasocial_publish_decision_v1",
        "language": "en",
        # {{1}} = post title, {{2}} = workflow ref.
        "variables": {"1": "5 Ways AI Agents Cut Support Costs", "2": "WF-ABC123"},
        "types": {
            "twilio/quick-reply": {
                "body": "Ready to publish \"{{1}}\"?\n\n"
                        "Tap Approve and publish to post it everywhere, or Reject to discard it. "
                        "You can also reply REJECT with a reason.\n\nRef: #{{2}}",
                "actions": APPROVE_REJECT,
            }
        },
    },
    {
        "env": "TWILIO_CONTENT_AD_PROPOSAL_SID",
        "needs_meta_approval": False,
        "friendly_name": "netrasocial_ad_proposal_v1",
        "language": "en",
        # {{1}} summary, {{2}} platform, {{3}} daily budget, {{4}} start, {{5}} end, {{6}} campaign ref.
        "variables": {"1": "Promote this post to founders in Bengaluru.", "2": "metaads",
                      "3": "500", "4": "2027-01-05", "5": "2027-01-12", "6": "AC-ABC12345"},
        "types": {
            "twilio/quick-reply": {
                "body": "📈 Want to boost this as an ad?\n\n{{1}}\n\n"
                        "Platform: {{2}}\nBudget: ₹{{3}}/day, {{4}} to {{5}}\n\nRef: #{{6}}",
                "actions": [
                    {"id": "approve_ad", "title": "Launch ad"},
                    {"id": "set_budget", "title": "Change budget"},
                    {"id": "reject_ad", "title": "Skip"},
                ],
            }
        },
    },
]


def _payload(t: dict) -> dict:
    return {k: t[k] for k in ("friendly_name", "language", "variables", "types")}


def main() -> None:
    # The bodies hold emoji; the Windows console's default code page can't print them.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if "--create" not in sys.argv:
        for t in TEMPLATES:
            print(f"# {t['env']}  (Meta approval: {'REQUIRED' if t['needs_meta_approval'] else 'not needed'})")
            print(json.dumps(_payload(t), ensure_ascii=False, indent=2))
            print()
        return

    import requests
    from dotenv import dotenv_values
    env = dotenv_values(".env")
    auth = (env.get("TWILIO_ACCOUNT_SID", ""), env.get("TWILIO_AUTH_TOKEN", ""))
    if not all(auth):
        sys.exit("TWILIO_ACCOUNT_SID / TWILIO_AUTH_TOKEN missing from .env")
    lines = []
    for t in TEMPLATES:
        r = requests.post("https://content.twilio.com/v1/Content", json=_payload(t), auth=auth, timeout=30)
        if r.status_code not in (200, 201):
            print(f"FAILED {t['friendly_name']}: HTTP {r.status_code} {r.text[:300]}")
            continue
        sid = r.json()["sid"]
        note = "submit for WhatsApp approval (Utility)" if t["needs_meta_approval"] else "no approval needed"
        print(f"created {t['friendly_name']}: {sid}  — {note}")
        lines.append(f"{t['env']}={sid}")
    print("\nEnv lines (set the two *_TEMPLATE_* ones only after Meta approves them):")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
