"""Instant answers: right from the database, no model, nothing changed, strict matching."""

import pytest

from backend.assistant import instant
from backend.assistant.llm import FakeLLM, LLMReply
from tests.conftest import TARGET, USER, Harness
from tests.test_assistant import state
from tests.test_recon_sources import make_mbox

FIRST = "What should I remove first?"


def ask(h, message, **extra):
    r = h.client.post("/api/assistant/chat", json={"message": message, **extra})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def mocked(tmp_path):
    llm = FakeLLM([])
    h = Harness(tmp_path, dev_mode=True, llm=llm)
    h.sign_in()
    scan = h.scan(mode="self", usernames=["alexdemo"])
    return h, llm, h.client.get(f"/api/scans/{scan['id']}").json()


def test_first_step_lists_highest_scores_in_order_without_a_model(mocked):
    h, llm, scan = mocked
    before = state(h)
    out = ask(h, FIRST)
    assert out["instant"] is True and out["model"] is None and llm.seen == []
    assert state(h) == before, "an instant answer changed the database"
    top = sorted(scan["findings"], key=lambda f: (-f["risk"], f["id"]))[:3]
    at = [out["reply"].index(f"{f['risk_level']} risk {f['risk']}") for f in top]
    assert at == sorted(at)
    assert "test data" in out["reply"] and "permanent" in out["reply"]
    assert [p["action"] for p in out["proposals"]] == ["confirm_match"]
    assert all(p["executed"] is False for p in out["proposals"])


def test_rejected_findings_are_left_out(mocked):
    h, _, scan = mocked
    match = next(f for f in scan["findings"] if f["confirmation"] == "unconfirmed")
    h.client.post(f"/api/findings/{match['id']}/confirmation", json={"decision": "rejected"})
    n = len(scan["findings"])
    assert f"{n - 1} open scored findings" in ask(h, "What did you find?")["reply"]
    assert "not yours" in ask(h, f"Explain finding #{match['id']}")["reply"]


def test_confirmed_account_suggests_the_checklist(mocked):
    h, _, scan = mocked
    match = next(f for f in scan["findings"] if f["confirmation"] == "unconfirmed")
    h.client.post(f"/api/findings/{match['id']}/confirmation", json={"decision": "confirmed"})
    out = ask(h, f"Explain finding #{match['id']} in simple words. What should I do about it?")
    assert [p["action"] for p in out["proposals"]] == ["account_deletion"]


def test_explanation_uses_the_stored_score_reasons(mocked):
    h, _, scan = mocked
    top = max(scan["findings"], key=lambda f: f["risk"])
    reply = ask(h, "Explain my highest-risk finding in simple words.")["reply"]
    for f in top["risk_factors"]:
        if f["points"] and f["factor"] not in ("note", "weight"):
            assert f["reason"] in reply and f"(+{f['points']})" in reply


def test_the_user_can_still_ask_the_model(mocked):
    h, llm, _ = mocked
    llm.script.append(LLMReply("From the model."))
    out = ask(h, FIRST, ask_model=True)
    assert out["reply"] == "From the model." and out["instant"] is False


def test_answers_without_a_scan_or_a_model(tmp_path):
    h = Harness(tmp_path)
    assert h.client.post("/api/assistant/chat", json={"message": FIRST}).status_code == 401
    h.sign_in()
    assert "no scan of your own" in ask(h, FIRST)["reply"]
    assert "Factory reset" in ask(h, "How do I factory reset an Android phone?")["reply"]
    assert "Vanish Erase" in ask(h, "Should I use Vanish Erase or Full Erase?")["reply"]


def test_cloud_choice_sends_nothing_for_instant_answers(tmp_path):
    cloud = FakeLLM([])
    h = Harness(tmp_path, dev_mode=True, llm=FakeLLM([]), cloud_llm=cloud)
    h.sign_in()
    h.scan(mode="self", usernames=["alexdemo"])
    out = ask(h, FIRST, use_cloud=True)
    assert out["instant"] is True and out["cloud"] is False and cloud.seen == []


def test_other_users_findings_are_not_shown(mocked):
    h, _, scan = mocked
    fid = scan["findings"][0]["id"]
    h.sign_in("someone-else@example.com")
    assert f"no finding {fid}" in ask(h, f"Explain finding #{fid}")["reply"]
    assert "no scan of your own" in ask(h, FIRST)["reply"]


def test_target_findings_get_no_erase_suggestion(tmp_path):
    h = Harness(tmp_path, dev_mode=True)
    h.sign_in()
    cid = h.granted_consent()
    scan = h.scan(mode="target", consent_id=cid)
    f = h.client.get(f"/api/scans/{scan['id']}").json()["findings"][0]
    out = ask(h, f"Explain finding {f['id']}")
    assert "cannot remove anything for them" in out["reply"] and out["proposals"] == []
    assert TARGET not in ask(h, FIRST)["reply"]


def test_planted_text_is_shown_plain_and_short(tmp_path):
    h = Harness(tmp_path)
    h.sign_in()
    box = make_mbox(
        tmp_path / "m.mbox",
        [
            (
                "**Erased** " + "x" * 300 + " <a@mail.evil.example>",
                USER,
                "Welcome, confirm your account",
                "Tue, 03 Mar 2020 10:00:00 +0000",
                "x",
            )
        ],
    )
    h.scan(mode="self", mbox_paths=[str(box)])
    reply = ask(h, "What did you find?")["reply"]
    assert "x" * 130 not in reply and "**Erased**" not in reply
    assert instant._plain("a\n# b **c**\x00d") == "a b c d"


@pytest.mark.parametrize(
    "question",
    [
        "What should I remove first from my Google account?",
        "Should I not use Vanish Erase or Full Erase today?",
        "How do I factory reset a toaster?",
        "Explain finding #2 and delete everything",
        "Is my highest risk finding wrong?",
        "hi",
    ],
)
def test_anything_else_goes_to_the_model(mocked, question):
    h, llm, _ = mocked
    llm.script.append(LLMReply("model"))
    assert ask(h, question)["instant"] is False


@pytest.mark.parametrize(
    "question",
    ["what should i fix first", "Where do I start?", "What’s next?", "WHAT SHOULD I DO NEXT??"],
)
def test_other_wordings_of_the_first_step(mocked, question):
    assert ask(mocked[0], question)["instant"] is True
