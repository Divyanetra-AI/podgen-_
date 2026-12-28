"""
WhatsApp interactive content — the single definition of the Twilio
Content templates the WhatsApp pipeline sends (buttons and the topic list).

The button / row ids and the {{n}} variable order here must match what
whatsapp_workflow_routes.py fills in and what main.py's webhook maps back
(_INTERACTIVE_REPLIES) — change them together.

    python whatsapp_content_templates.py            # print the definitions (no API calls)
    python whatsapp_content_templates.py --create   # create them in Twilio, print the env lines
    python whatsapp_content_templates.py --create --only TWILIO_CONTENT_TOPIC_PICKER_P1_SID,...
                                                    # create just the named ones (env names)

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
    # ── Topic Engine v2, Phase 3 (TOPIC_PICKER_V2): two pages + Change focus ──
    # Row ids are read by main.py's webhook via topic_picker.parse_*: p1_tN /
    # p2_tN give the topic's absolute number, p1_more / p2_focus / f1-f3 /
    # f_cancel are the actions. 16 variables each for the two pages:
    # {{1}} business, {{2}}-{{6}} numbered full titles in the message,
    # {{7}}-{{11}} row names, {{12}}-{{16}} row descriptions.
    {
        "env": "TWILIO_CONTENT_TOPIC_PICKER_P1_SID",
        "needs_meta_approval": False,
        # v2 (PR #7) adds the p1_own "Write your own" row: 7 rows of the 10
        # WhatsApp allows, same 16 variables. Created as a NEW template (Twilio
        # content can't be edited); the v1 SID keeps working as the rollback.
        "friendly_name": "netrasocial_topic_picker_p1_v2",
        "language": "en",
        "variables": {
            "1": "Swareach",
            **{str(2 + i): f"Full title of topic {i + 1}" for i in range(5)},
            **{str(7 + i): f"Topic {i + 1}" for i in range(5)},
            **{str(12 + i): f"Short description {i + 1}" for i in range(5)},
        },
        "types": {
            "twilio/list-picker": {
                "body": "Here are this week's topic ideas for {{1}}:\n\n"
                        + "\n".join("%d. {{%d}}" % (i + 1, 2 + i) for i in range(5))
                        + "\n\nTap Choose a topic, or reply with a number (1-5). "
                          "Reply MORE for 5 more ideas, or OWN to write your own topic.",
                "button": "Choose a topic",
                "items": [
                    {"id": f"p1_t{i + 1}", "item": "{{%d}}" % (7 + i), "description": "{{%d}}" % (12 + i)}
                    for i in range(5)
                ] + [{"id": "p1_more", "item": "More topics", "description": "See 5 more ideas"},
                     {"id": "p1_own", "item": "Write your own", "description": "Your own topic or a news story"}],
            }
        },
    },
    {
        "env": "TWILIO_CONTENT_TOPIC_PICKER_P2_SID",
        "needs_meta_approval": False,
        "friendly_name": "netrasocial_topic_picker_p2_v1",
        "language": "en",
        "variables": {
            "1": "Swareach",
            **{str(2 + i): f"Full title of topic {i + 6}" for i in range(5)},
            **{str(7 + i): f"Topic {i + 6}" for i in range(5)},
            **{str(12 + i): f"Short description {i + 6}" for i in range(5)},
        },
        "types": {
            "twilio/list-picker": {
                "body": "5 more topic ideas for {{1}}:\n\n"
                        + "\n".join("%d. {{%d}}" % (i + 6, 2 + i) for i in range(5))
                        + "\n\nTap Choose a topic, or reply with a number (1-10). "
                          "Reply FOCUS for topics on a different angle.",
                "button": "Choose a topic",
                "items": [
                    {"id": f"p2_t{i + 1}", "item": "{{%d}}" % (7 + i), "description": "{{%d}}" % (12 + i)}
                    for i in range(5)
                ] + [{"id": "p2_focus", "item": "Change focus", "description": "New topics on another angle"}],
            }
        },
    },
    {
        "env": "TWILIO_CONTENT_FOCUS_PICKER_SID",
        "needs_meta_approval": False,
        "friendly_name": "netrasocial_focus_picker_v1",
        "language": "en",
        # {{1}} business, {{2}}-{{4}} suggested focus row names, {{5}}-{{7}} their descriptions.
        "variables": {"1": "Swareach", "2": "CRM integrations", "3": "Call compliance", "4": "Voice quality",
                      "5": "Connecting voice agents to HubSpot and Salesforce",
                      "6": "TCPA and consent rules for AI calls",
                      "7": "How natural AI voices sound on live calls"},
        "types": {
            "twilio/list-picker": {
                "body": "Which angle should this week's topics for {{1}} focus on? "
                        "Tap one, or just type your own focus in a few words.",
                "button": "Pick a focus",
                "items": [
                    {"id": f"f{i + 1}", "item": "{{%d}}" % (2 + i), "description": "{{%d}}" % (5 + i)}
                    for i in range(3)
                ] + [{"id": "f_cancel", "item": "Keep current topics", "description": "Go back to the list"}],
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
    only = set()
    if "--only" in sys.argv:
        i = sys.argv.index("--only")
        only = {x.strip() for x in (sys.argv[i + 1] if i + 1 < len(sys.argv) else "").split(",") if x.strip()}
        unknown = only - {t["env"] for t in TEMPLATES}
        if not only or unknown:
            sys.exit(f"--only needs env names from this file; unknown: {sorted(unknown) or '(none given)'}")
    lines = []
    for t in TEMPLATES:
        if only and t["env"] not in only:
            continue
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
