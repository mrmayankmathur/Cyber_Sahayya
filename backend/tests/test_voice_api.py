"""Citizen-facing HTTP contract, including PostgreSQL lock and replay behaviour."""

from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from threading import Event
from uuid import UUID, uuid4
import json
import re
import wave

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.models import Approval, DemoSession, DraftArtifact, VoiceTurn


@pytest.fixture
def client(postgres_url):
    from app.main import app

    with TestClient(app, base_url="http://localhost:8000", headers={"Origin": "http://localhost:8000"}) as client:
        yield client


@pytest.fixture(autouse=True)
def offline_providers(monkeypatch):
    for variable in ("SARVAM_API_KEY", "LITELLM_BASE_URL", "LITELLM_MODEL", "LITELLM_API_KEY"):
        monkeypatch.delenv(variable, raising=False)


class Citizen:
    def __init__(self, client):
        self.client = client
        response = client.post("/v1/sessions", headers={"X-CSRF-Token": "create"})
        assert response.status_code == 201, response.text
        created = response.json()
        self.session_id = UUID(created["session_id"])
        self.headers = {"Cookie": "nagrik_session=" + response.cookies["nagrik_session"],
                        "X-CSRF-Token": created["csrf_token"]}
        # Multiple simulated citizens share a transport in the concurrent-lock tests.
        client.cookies.clear()
        self.revision = created["revision"]

    def state(self):
        response = self.client.get("/v1/sessions/current", headers=self.headers)
        assert response.is_success, response.text
        return response.json()

    def request(self, text):
        return {"turn_id": str(uuid4()), "expected_revision": self.revision, "text": text}

    def post(self, payload):
        return self.client.post("/v1/voice-turns", headers=self.headers, json=payload)

    def say(self, text):
        response = self.post(self.request(text))
        assert response.is_success, (text, response.text)
        turn = response.json()
        assert {"transcript", "system_action", "changed_fields", "revision", "display_text",
                "tts_text"} <= turn.keys()
        assert turn["transcript"] == text
        assert turn["display_text"] and turn["tts_text"]
        self.revision = turn["revision"]
        return turn

    def review(self):
        response = self.client.post("/v1/review", headers=self.headers,
                                    json={"expected_revision": self.revision})
        assert response.is_success, response.text
        review = response.json()
        self.revision = review["revision"]
        return review

    def approve(self, review, **overrides):
        body = {"revision": review["revision"], "snapshot_hash": review["snapshot_hash"],
                "confirm": True, **overrides}
        return self.client.post("/v1/approve", headers=self.headers, json=body)

    def download(self, kind):
        return self.client.get(f"/v1/artifacts/{kind}", headers=self.headers)


def test_session_discovers_service_then_locality_without_defaulting_either(client):
    citizen = Citizen(client)
    assert citizen.state()["service_id"] is None and citizen.state()["jurisdiction_id"] is None
    review = citizen.review()
    assert review["missing_fields"] == ["locale", "service"] and not review["payload"]["sources"]
    opening = citizen.say("Hindi")
    assert opening["display_text"] == "आप क्या करवाना चाहते हैं?"
    for answer in ("हाँ", "मुझे पासपोर्ट बनवाना है"):
        assert citizen.say(answer)["changed_fields"] == {}
        assert citizen.state()["pending_context"]["field"] == "service"
    service = citizen.say("मुझे बेटी की छात्रवृत्ति के लिए आय प्रमाण पत्र बनवाना है")
    assert service["display_text"] == "आप किस इलाके में रहते हैं?"
    assert citizen.state()["service_id"] == "income_certificate" and citizen.state()["jurisdiction_id"] is None
    for answer in ("हाँ", "दिल्ली", "मैं द्वारका में रहती हूँ"):
        assert not citizen.say(answer)["changed_fields"] and citizen.state()["jurisdiction_id"] is None
    assert citizen.review()["payload"]["config_hash"] is None
    citizen.say("जारी रखो")
    citizen.say("मैं बुराड़ी से हूँ")
    state = citizen.state()
    assert state["jurisdiction_id"] == "delhi.north.burari" and state["pending_context"]["field"] == "applicant_name"
    assert citizen.review()["payload"]["config_hash"]


def test_first_spoken_goal_and_locality_survive_language_confirmation(client, monkeypatch):
    from app.providers import Recognition

    citizen = Citizen(client)
    transcript = "मैं बुराड़ी में रहती हूँ। मुझे आय प्रमाण पत्र चाहिए।"
    monkeypatch.setattr("app.providers.transcribe", lambda *_: Recognition(transcript, "hi-IN", "test-stt"))
    first = client.post("/v1/voice-turns", headers=citizen.headers,
                        data={"turn_id": str(uuid4()), "expected_revision": 0},
                        files={"audio": ("first.wav", b"synthetic first utterance", "audio/wav")})
    assert first.is_success and first.json()["system_action"] == "confirm_language"
    assert not citizen.state()["fields"] and citizen.state()["service_id"] is None
    accepted = citizen.say("हाँ")
    assert set(accepted["changed_fields"]) == {"service", "jurisdiction"}
    assert citizen.state()["pending_context"]["field"] == "applicant_name"


def test_old_default_ids_and_suggested_service_are_unselected_on_resume(client, pg_engine):
    from sqlalchemy import update

    citizen = Citizen(client)
    with pg_engine.begin() as conn:
        conn.execute(update(DemoSession).where(DemoSession.session_id == citizen.session_id).values(
            locale="hi-IN", service_id="income_certificate", jurisdiction_id="delhi.north.burari",
            pending_context={"phase": "COLLECT", "field": "service", "awaiting_confirmation": "service",
                             "previous_question": "क्या आप आय प्रमाण पत्र का आवेदन तैयार करना चाहते हैं?"},
        ))
    state = citizen.state()
    assert state["service_id"] is None and state["jurisdiction_id"] is None
    assert state["pending_context"]["previous_question"] == "आप क्या करवाना चाहते हैं?"
    assert not citizen.say("हाँ")["changed_fields"] and not citizen.state()["fields"]


def test_voice_flow_correction_review_approval_and_deletion(client, pg_engine):
    from pypdf import PdfReader

    citizen, other = Citizen(client), Citizen(client)
    for answer in ("Hindi", "Aay praman patra", "Main Burari se hoon", "Mera naam Asha Udaharan hai",
                   "Beti ki scholarship ke liye", "Gali 5, Burari, Delhi",
                   "Meri khud ki kamai", "Silai"):
        citizen.say(answer)

    citizen.say("Pichhle mahine pandrah hazaar kamaye")
    fields = citizen.state()["fields"]
    assert fields["last_month_income_inr"]["value"] == 15_000
    assert fields["last_month_income_inr"]["confirmed"]
    assert "annual_family_income_inr" not in fields

    correction = citizen.request("Pandrah nahi, baarah hazaar the")
    first_correction = citizen.post(correction)
    assert first_correction.is_success, first_correction.text
    citizen.revision = first_correction.json()["revision"]
    fields = citizen.state()["fields"]
    assert fields["last_month_income_inr"]["value"] == 12_000
    assert fields["last_month_income_inr"]["confirmed"] is True
    assert fields["income_period"]["confirmed"] is True
    # A replay must neither reapply the correction nor rewind the question.
    before_replay = citizen.state()
    replay = citizen.post({**correction, "text": "  Pandrah   nahi, baarah hazaar the  "})
    assert replay.is_success and replay.json() == first_correction.json(), replay.text
    assert citizen.state() == before_replay

    citizen.say("har mahine")
    citizen.say("ek lakh bees hazaar")
    final = citizen.say("pata nahi")
    assert final["system_action"] == "review" and "बारह हज़ार" in final["tts_text"]
    reviewed = final["review"]
    assert reviewed["complete"] is True and not reviewed["missing_fields"]
    fields = reviewed["payload"]["fields"]
    assert fields["last_month_income_inr"]["value"] == 12_000
    assert fields["annual_family_income_inr"]["value"] == 120_000
    assert fields["document_availability"]["value"] == "UNKNOWN"
    assert fields["applicant_name"]["confirmed"] is True
    canonical = json.dumps(
        {"session_id": str(citizen.session_id), "revision": reviewed["revision"], "payload": reviewed["payload"]},
        sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False,
    )
    assert reviewed["snapshot_hash"] == sha256(canonical.encode()).hexdigest()

    citizen.post(citizen.request("haan"))
    assert citizen.download("demo_slip").status_code in (404, 409)
    assert not citizen.approve(reviewed, confirm=False).is_success
    assert citizen.approve(reviewed, snapshot_hash="0" * 64).status_code == 409
    assert not other.approve(reviewed).is_success
    accepted = citizen.approve(reviewed)
    assert accepted.is_success, accepted.text
    approval = accepted.json()
    assert approval["revision"] == reviewed["revision"]
    assert citizen.approve(reviewed).json()["approval_id"] == approval["approval_id"]
    for kind in ("filled_application", "demo_slip"):
        document = citizen.download(kind)
        assert document.status_code == 200
        assert document.headers["content-type"] == "application/pdf"
        assert "no-store" in document.headers["cache-control"]
        assert document.content.startswith(b"%PDF-")
        pdf_text = " ".join(page.extract_text() or "" for page in PdfReader(BytesIO(document.content)).pages)
        if kind == "filled_application":
            amounts = re.sub(r"[\s,]", "", pdf_text)
            assert re.search(r"(?<!\d)12000(?!\d)", amounts)
            assert re.search(r"(?<!\d)120000(?!\d)", amounts)
            assert not re.search(r"(?<!\d)15000(?!\d)", amounts)
        else:
            assert "government portal par submit nahi hua" in " ".join(pdf_text.split())
        assert other.download(kind).status_code in (403, 404, 409)
        assert client.get(approval["artifacts"][kind], headers=other.headers).status_code in (404, 409)
        assert client.get(f"/v1/artifacts/{kind}").status_code == 401

    citizen.say("Saalana family income 1,20,000 nahi, 1,30,000 thi")
    assert citizen.state()["fields"]["annual_family_income_inr"]["value"] == 130_000
    assert citizen.approve(reviewed).status_code == 409
    for kind in ("filled_application", "demo_slip"):
        assert citizen.download(kind).status_code in (404, 409)
    updated = citizen.review()
    assert updated["revision"] > reviewed["revision"] and updated["snapshot_hash"] != reviewed["snapshot_hash"]
    final_turn = citizen.post({**citizen.request("Main approve karti hoon"),
                               "snapshot_hash": updated["snapshot_hash"]})
    assert final_turn.is_success, final_turn.text
    replacement = final_turn.json()["approval"]
    assert replacement["approval_id"] != approval["approval_id"]
    for url in approval["artifacts"].values():
        assert client.get(url, headers=citizen.headers).status_code == 404
    replaced_pdf = client.get(replacement["artifacts"]["filled_application"], headers=citizen.headers)
    amounts = "".join(page.extract_text() or "" for page in PdfReader(BytesIO(replaced_pdf.content)).pages)
    assert "1,30,000" in amounts and "12,000" in amounts and "1,20,000" not in amounts

    def remove(confirmed):
        return client.request("DELETE", "/v1/sessions/current", headers=citizen.headers,
                              json={"confirm": confirmed})

    assert not remove(False).is_success
    assert citizen.download("demo_slip").status_code == 200
    with pg_engine.connect() as conn:
        approvals = list(conn.scalars(select(Approval.approval_id).where(
            Approval.session_id == citizen.session_id)))
    assert len(approvals) == 2
    assert remove(True).status_code == 204
    for url in final_turn.json()["approval"]["artifacts"].values():
        assert client.get(url, headers=citizen.headers).status_code == 401
    assert other.state()["fields"] == {}
    with pg_engine.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(DraftArtifact).where(
            DraftArtifact.approval_id.in_(approvals))) == 0


def test_volunteered_amount_then_monthly_correction(client):
    citizen = Citizen(client)
    citizen.say("Hindi")
    initial = citizen.say("Meri income 1 lakh hai")
    assert initial["changed_fields"]["last_month_income_inr"]["value"] == 100_000
    assert "1,00,000" in initial["display_text"] and "एक लाख" in initial["tts_text"]
    assert citizen.state()["pending_context"]["field"] == "income_period"

    correction = citizen.request("Nahi meri income 1 lakh 20 hazaar hai mahine ki")
    reply = citizen.post(correction)
    assert reply.is_success, reply.text
    result = reply.json()
    citizen.revision = result["revision"]
    assert result["system_action"] == "corrected"
    assert "1,20,000" in result["display_text"]
    fields = citizen.state()["fields"]
    amount = fields["last_month_income_inr"]
    assert (amount["value"], amount["type"], amount["confirmed"]) == (120_000, "integer", True)
    assert fields["income_period"]["value"] == "one month"
    assert fields["income_frequency"]["value"] == "monthly"
    assert "annual_family_income_inr" not in fields
    assert citizen.state()["pending_context"]["awaiting_confirmation"] != "last_month_income_inr"
    assert citizen.post(correction).json() == result
    review_fields = citizen.review()["payload"]["fields"]
    assert {key: v["value"] for key, v in review_fields.items()} == {key: v["value"] for key, v in fields.items()}


@pytest.mark.parametrize("choice, expected", [("हाँ", 100_000), ("English", None)])
def test_opening_recording_keeps_income_only_after_accepting_its_language(client, monkeypatch, choice, expected):
    from app.providers import Recognition

    citizen = Citizen(client)
    monkeypatch.setattr("app.providers.transcribe",
                        lambda *args: Recognition("मेरी इनकम एक लाख है।", "hi-IN", "sarvam/test"))
    first = client.post("/v1/voice-turns", headers=citizen.headers,
                        data={"turn_id": str(uuid4()), "expected_revision": 0},
                        files={"audio": ("speech.wav", b"synthetic opening", "audio/wav")})
    assert first.is_success and first.json()["system_action"] == "confirm_language"
    assert not citizen.state()["fields"]
    citizen.say(choice)
    state = citizen.state()
    assert state["fields"].get("last_month_income_inr", {}).get("value") == expected
    if expected:
        assert state["pending_context"]["field"] == "income_period"


def test_partial_review_and_unrelated_input_preserve_fields(client, pg_engine, monkeypatch):
    citizen = Citizen(client)
    citizen.say("Hindi")
    citizen.say("income certificate")
    citizen.say("Burari")
    citizen.say("Mera naam Asha Udaharan hai")
    fields = citizen.state()["fields"]
    revision = citizen.revision
    repeat = citizen.say("Phir bolo")
    assert repeat["revision"] == revision and citizen.state()["fields"] == fields
    def malformed_proposal(*_args, **_kwargs):
        with pg_engine.begin() as conn:
            conn.execute(select(DemoSession.session_id).where(DemoSession.session_id == citizen.session_id)
                         .with_for_update(nowait=True)).one()
        return {"fields": "malformed"}

    monkeypatch.setattr("app.providers.propose", malformed_proposal)
    unrelated = citizen.say("cricket ka score kya hai?")
    assert unrelated["revision"] == revision and citizen.state()["fields"] == fields

    partial = citizen.review()
    assert partial["complete"] is False and partial["missing_fields"]
    assert not citizen.approve(partial).is_success
    citizen.post(citizen.request("haan"))
    assert citizen.download("filled_application").status_code in (404, 409)
    with pg_engine.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(Approval).where(
            Approval.session_id == citizen.session_id)) == 0


def test_example_profile_discloses_form_sections_only_after_opt_in(client):
    citizen = Citizen(client)
    for answer in ("Hindi", "आय प्रमाण पत्र", "बुराड़ी"):
        citizen.say(answer)
    fields = citizen.state()["fields"]
    assert "applicant_name" not in fields and "address" not in fields
    turn = citizen.say("example profile use karo")
    display = turn["display_text"]
    assert "3" in display and "10" in display
    fields = citizen.state()["fields"]
    for key in ("applicant_name", "address"):
        assert fields[key]["origin"] == "example_profile"
        assert fields[key]["confirmed"] is False
    assert "annual_family_income_inr" not in fields


def test_idempotency_precedes_conflicts_and_busy_lock(client, pg_engine):
    citizen = Citizen(client)
    original = citizen.request("Hindi")
    response = citizen.post(original)
    assert response.is_success, response.text
    citizen.revision = response.json()["revision"]
    assert citizen.revision > original["expected_revision"]
    fresh = citizen.request("haan")
    stale = {**fresh, "turn_id": str(uuid4()), "expected_revision": original["expected_revision"]}

    acquired, release = Event(), Event()

    def hold_row():
        with pg_engine.begin() as blocker:
            blocker.execute(select(DemoSession.session_id).where(DemoSession.session_id == citizen.session_id)
                            .with_for_update()).one()
            acquired.set()
            # Bound a regression to a failing assertion rather than wedging the suite.
            release.wait(timeout=5)

    with ThreadPoolExecutor(max_workers=1) as executor:
        blocker = executor.submit(hold_row)
        try:
            assert acquired.wait(timeout=5)
            replay = citizen.post({**original, "text": "  Hindi  "})
            assert replay.status_code == 200 and replay.json() == response.json()
            assert citizen.post({**original, "text": "English"}).status_code == 409
            assert citizen.post(stale).status_code == 409
            assert citizen.post(fresh).status_code == 423
        finally:
            release.set()
            blocker.result(timeout=5)

    resumed = citizen.post(fresh)
    assert resumed.status_code == 200, resumed.text
    with pg_engine.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(VoiceTurn).where(
            VoiceTurn.session_id == citizen.session_id)) == 2


def test_audio_digest_replay_and_provider_calls_outside_db_lock(client, pg_engine, monkeypatch):
    citizen, other = Citizen(client), Citizen(client)
    calls = []

    def assert_row_unlocked():
        with pg_engine.begin() as conn:
            conn.execute(select(DemoSession.session_id).where(DemoSession.session_id == citizen.session_id)
                         .with_for_update(nowait=True)).one()

    def transcribe(audio, content_type, locale):
        assert_row_unlocked()
        calls.append(audio)
        from app.providers import Recognition
        return Recognition("Hindi", "hi-IN", "test-stt")

    synthesized = b64encode(b"synthetic temporary reply").decode()

    def synthesize(text, locale):
        assert_row_unlocked()
        return synthesized

    monkeypatch.setattr("app.providers.transcribe", transcribe)
    monkeypatch.setattr("app.providers.synthesize", synthesize)
    monkeypatch.setattr("app.providers.tts_path", lambda locale: "test-tts")
    turn_id = str(uuid4())
    stream = BytesIO()
    with wave.open(stream, "wb") as wav:
        wav.setparams((1, 2, 16_000, 0, "NONE", "not compressed"))
        wav.writeframes(b"\x01\x00" * 160)
    audio = stream.getvalue()

    def send(data, **params):
        return client.post("/v1/voice-turns", headers=citizen.headers,
                           data={"turn_id": turn_id, "expected_revision": 0, **params},
                           files={"audio": ("citizen.wav", data, "audio/wav")})

    original = send(audio)
    assert original.is_success, original.text
    assert original.json()["transcript"] == "Hindi"
    assert original.json()["system_action"] == "confirm_language"
    assert citizen.state()["locale"] is None
    voice_url = original.json()["audio"]["url"]
    reply = client.get(voice_url, headers=citizen.headers)
    assert reply.is_success and reply.content == b"synthetic temporary reply"
    assert client.get(voice_url, headers=other.headers).status_code in (403, 404)
    assert client.get(voice_url).status_code == 401
    assert send(audio).json() == original.json()
    assert send(audio[:-1] + b"\x01").status_code == 409
    assert send(audio, text="Hindi").status_code == 422
    assert calls == [audio]
    with pg_engine.connect() as conn:
        outcome = conn.scalar(select(VoiceTurn.response_json).where(
            VoiceTurn.session_id == citizen.session_id, VoiceTurn.turn_id == UUID(turn_id)))
        assert b64encode(audio).decode() not in str(outcome)
        assert synthesized not in str(outcome)
        assert voice_url not in str(outcome)


def test_expiry_blocks_both_downloads_before_cascading_purge(client, pg_engine, monkeypatch, blank_pdf):
    from sqlalchemy import update
    from app.main import sweep
    from app.models import ReviewSnapshot

    monkeypatch.setattr("app.main.sweep", lambda: None)
    monkeypatch.setattr("app.engine.render_artifacts", lambda *args, **kwargs: (blank_pdf, blank_pdf))
    citizen = Citizen(client)
    for text in ("Hindi", "Aay praman patra", "Main Burari se hoon", "Mera naam Asha Udaharan hai",
                 "Beti ki scholarship ke liye", "Gali 5, Burari, Delhi", "Meri khud ki kamai", "Silai",
                 "Pichhle mahine baarah hazaar kamaye", "har mahine", "ek lakh bees hazaar", "pata nahi"):
        citizen.say(text)
    approval = citizen.approve(citizen.review()).json()
    artifact_id = UUID(approval["approval_id"])
    links = list(approval["artifacts"].values())
    assert len(links) == 2
    assert all(client.get(url, headers=citizen.headers).status_code == 200 for url in links)
    with pg_engine.begin() as conn:
        conn.execute(update(DemoSession).where(DemoSession.session_id == citizen.session_id)
                     .values(expires_at=func.clock_timestamp()))
    assert all(client.get(url, headers=citizen.headers).status_code == 401 for url in links)
    assert citizen.post(citizen.request("Hindi")).status_code == 401
    pdfs = select(func.count()).select_from(DraftArtifact).where(DraftArtifact.approval_id == artifact_id)
    with pg_engine.connect() as conn:
        assert conn.scalar(pdfs) == 2
    sweep()
    with pg_engine.connect() as conn:
        assert conn.scalar(pdfs) == 0
        for model in (DemoSession, Approval, ReviewSnapshot, VoiceTurn):
            assert not conn.scalar(select(model.session_id).where(model.session_id == citizen.session_id).limit(1))


def test_microphone_upload_remains_in_memory(client, monkeypatch):
    from tempfile import SpooledTemporaryFile
    from app.providers import Recognition
    from app.turn_input import MAX_MULTIPART

    citizen = Citizen(client)
    monkeypatch.setattr(SpooledTemporaryFile, "rollover", lambda *_: pytest.fail("Audio reached disk"))
    monkeypatch.setattr("app.providers.transcribe", lambda *_: Recognition("Hindi", "hi-IN", "test-stt"))

    def upload(size):
        return client.post("/v1/voice-turns", headers=citizen.headers,
                           data={"turn_id": str(uuid4()), "expected_revision": citizen.revision},
                           files={"audio": ("synthetic.wav", b"x" * size, "audio/wav")})

    assert upload(1024 * 1024 + 4096).is_success
    before = citizen.state()
    assert upload(MAX_MULTIPART + 1).status_code == 413
    assert citizen.state() == before


def test_private_endpoints_require_session_secret(client):
    citizen, other = Citizen(client), Citizen(client)
    body = citizen.request("Hindi")
    assert client.post("/v1/voice-turns", json=body).status_code == 401
    assert client.post("/v1/review", json={"expected_revision": 0}).status_code == 401
    assert client.post("/v1/approve", json={"revision": 0, "snapshot_hash": "a" * 64,
                                           "confirm": True}).status_code == 401
    assert client.request("DELETE", "/v1/sessions/current", json={"confirm": True}).status_code == 401
    assert client.get("/v1/sessions/current").status_code == 401
    other.post({**body, "session_id": str(citizen.session_id)})
    assert citizen.state()["fields"] == {}
    assert citizen.state()["locale"] is None


def test_late_transcript_cannot_answer_a_changed_question(client, pg_engine, monkeypatch):
    citizen = Citizen(client)
    citizen.say("Hindi")
    started, resume = Event(), Event()
    turn_id = uuid4()

    def transcribe(*args):
        started.set()
        assert resume.wait(timeout=5)
        from app.providers import Recognition
        return Recognition("हाँ", "hi-IN", "test-stt")

    monkeypatch.setattr("app.providers.transcribe", transcribe)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(
            client.post, "/v1/voice-turns", headers=citizen.headers,
            data={"turn_id": str(turn_id), "expected_revision": citizen.revision},
            files={"audio": ("reply.wav", b"synthetic recording", "audio/wav")},
        )
        try:
            assert started.wait(timeout=5)
            before = citizen.revision
            assert citizen.say("pause")["revision"] == before
        finally:
            resume.set()
        assert pending.result(timeout=5).status_code == 409
    assert citizen.state()["pending_context"]["phase"] == "PAUSED"
    assert citizen.state()["fields"] == {}
    with pg_engine.connect() as conn:
        receipt = conn.scalar(select(VoiceTurn.response_json).where(
            VoiceTurn.session_id == citizen.session_id, VoiceTurn.turn_id == turn_id,
        ))
        assert "system_action" not in receipt and receipt["recognition_stage"] == "recognized"


def test_model_can_propose_only_an_unconfirmed_grounded_answer(client, pg_engine, monkeypatch):
    citizen = Citizen(client)
    for phrase in ("English", "Income certificate", "Burari"):
        citizen.say(phrase)
    calls = []

    def propose(text, context, locale):
        with pg_engine.begin() as conn:
            conn.execute(select(DemoSession.session_id).where(DemoSession.session_id == citizen.session_id)
                         .with_for_update(nowait=True)).one()
        calls.append(context["field"])
        return {"intent": "propose_field", "field": "applicant_name",
                "value": "Asha Udaharan", "evidence": "Asha Udaharan"}

    monkeypatch.setattr("app.providers.propose", propose)
    citizen.say("Please write Asha Udaharan on the form")
    assert calls == ["applicant_name"]
    field = citizen.state()["fields"]["applicant_name"]
    assert field["value"] == "Asha Udaharan" and field["confirmed"] is False


def test_judge_fixture_replays_and_upgrades_only_its_original_turn(client, pg_engine):
    import yaml
    from sqlalchemy import delete, update

    from app.registry import FIXTURE_DIR
    from app.seed import seed
    from app.storage import hash_secret

    with (FIXTURE_DIR / "sessions.v1.yaml").open(encoding="utf-8") as stream:
        scenarios = yaml.safe_load(stream)["sessions"]
    judge = next(item for item in scenarios if item["scenario"] == "judge_before_correction")
    recorded = judge["recorded_turns"][0]
    from app.session_cookie import csrf_token
    headers = {"Cookie": "nagrik_session=" + judge["test_secret"], "X-CSRF-Token": csrf_token(judge["test_secret"])}
    request = {"turn_id": recorded["turn_id"], "expected_revision": recorded["expected_revision"],
               "text": recorded["user_text"]}
    turn_key = (VoiceTurn.session_id == UUID(judge["session_id"]), VoiceTurn.turn_id == UUID(request["turn_id"]))
    session_key = DemoSession.session_id == UUID(judge["session_id"])

    def replay():
        response = client.post("/v1/voice-turns", headers=headers, json=request)
        assert response.status_code == 200
        return response.json()

    seed()
    original = replay()
    assert original == {
        "transcript": request["text"], "system_action": "field_proposed",
        "changed_fields": {"last_month_income_inr": {"type": "integer", "value": 15_000, "confirmed": False}},
        "revision": 1, "locale": "hi-IN", "audio": None,
        "display_text": recorded["reply"]["reply_text"], "tts_text": recorded["reply"]["reply_text"],
    }
    legacy = {"payload_hash": sha256(request["text"].encode()).hexdigest(),
              "response_json": recorded["reply"]}
    with pg_engine.begin() as conn:
        conn.execute(update(VoiceTurn).where(*turn_key).values(**legacy))
    correct = {"turn_id": str(uuid4()), "expected_revision": 1, "text": judge["next_utterance"]}
    assert client.post("/v1/voice-turns", headers=headers, json=correct).status_code == 200
    state = client.get("/v1/sessions/current", headers=headers).json()
    assert state["fields"]["last_month_income_inr"]["value"] == 12_000
    seed()
    assert replay() == original
    assert client.get("/v1/sessions/current", headers=headers).json() == state

    # A colliding turn under an unrelated owner's session must stay byte-for-byte intact.
    with pg_engine.begin() as conn:
        conn.execute(update(DemoSession).where(session_key).values(token_hash=sha256(uuid4().bytes).digest()))
        conn.execute(update(VoiceTurn).where(*turn_key).values(**legacy))
    seed()
    with pg_engine.begin() as conn:
        assert conn.scalar(select(VoiceTurn.response_json).where(*turn_key)) == legacy["response_json"]
        conn.execute(update(DemoSession).where(session_key).values(token_hash=hash_secret(judge["test_secret"])))
        conn.execute(update(VoiceTurn).where(*turn_key).values(payload_hash="f" * 64))
    seed()
    with pg_engine.begin() as conn:
        assert conn.scalar(select(VoiceTurn.payload_hash).where(*turn_key)) == "f" * 64
        # Release the two fixed fixture IDs in this run's disposable test database.
        conn.execute(delete(DemoSession).where(DemoSession.session_id.in_(
            [UUID(scenario["session_id"]) for scenario in scenarios])))


def test_consent_language_and_one_stt_call_under_retry(client, monkeypatch):
    from app.providers import Recognition

    citizen = Citizen(client)
    calls = []
    started, release = Event(), Event()

    def recognize(audio, content_type, locale):
        calls.append((audio, locale))
        started.set()
        assert release.wait(timeout=5)
        return Recognition("मेरा नाम कविता है।", "hi-IN", "sarvam/test")

    monkeypatch.setattr("app.providers.stt_path", lambda locale: "sarvam/test")
    monkeypatch.setattr("app.providers.transcribe", recognize)
    turn_id = uuid4()

    def send():
        return client.post("/v1/voice-turns", headers=citizen.headers,
                           data={"turn_id": str(turn_id), "expected_revision": 0},
                           files={"audio": ("record.wav", b"test recording", "audio/wav")})

    assert send().status_code == 403
    assert not calls and citizen.state()["locale"] is None
    url = "/v1/sessions/current/voice-consent"
    assert client.post(url, headers=citizen.headers, json={"allow": True}).is_success
    with ThreadPoolExecutor(max_workers=1) as pool:
        original = pool.submit(send)
        try:
            assert started.wait(timeout=5)
            assert send().status_code == 423
        finally:
            release.set()
        first = original.result(timeout=5)
    assert first.is_success and first.json()["system_action"] == "confirm_language"
    assert first.json()["speech_meta"]["speech_locale"] == "hi-IN"
    assert first.json()["revision"] == 0 and citizen.state()["locale"] is None
    assert send().json() == first.json() and len(calls) == 1
    result = citizen.say("हाँ")
    assert result["locale"] == "hi-IN" and citizen.state()["fields"] == {}
    assert client.post(url, headers=citizen.headers, json={"allow": False}).is_success
    assert citizen.state()["consents"]["external_voice"]["choice"] is False


def test_failed_recognition_has_no_application_effect_or_second_stt(client, monkeypatch):
    from app.providers import UnclearSpeech

    citizen = Citizen(client)
    citizen.say("English")
    calls = []

    def unclear(*args):
        calls.append(1)
        raise UnclearSpeech

    monkeypatch.setattr("app.providers.transcribe", unclear)
    state = citizen.state()
    data = {"turn_id": str(uuid4()), "expected_revision": citizen.revision}
    for _ in range(2):
        response = client.post("/v1/voice-turns", headers=citizen.headers, data=data,
                               files={"audio": ("clip.wav", b"unrecognized audio", "audio/wav")})
        assert response.status_code == 422 and "repeat" in response.json()["detail"]
    assert calls == [1] and citizen.state() == state


def test_sarvam_outage_replays_once_and_allows_typed_correction(client, monkeypatch):
    import httpx
    from app import local_speech, providers

    citizen = Citizen(client)
    citizen.say("Hindi")
    citizen.say("Meri income 15 hazaar hai")
    consent = client.post("/v1/sessions/current/voice-consent", headers=citizen.headers, json={"allow": True})
    assert consent.is_success
    before = citizen.state()
    assert before["fields"]["last_month_income_inr"]["value"] == 15_000

    monkeypatch.setenv("SARVAM_API_KEY", "synthetic-test-key")
    monkeypatch.setattr(providers, "verified_stt", {"hi-IN"})
    calls = []

    def unavailable(url, **kwargs):
        calls.append(url)
        return httpx.Response(503, request=httpx.Request("POST", url))

    monkeypatch.setattr(providers.httpx, "post", unavailable)
    data = {"turn_id": str(uuid4()), "expected_revision": citizen.revision}
    files = {"audio": ("recording.wav", local_speech.sample_bytes("hi-income"), "audio/wav")}
    first = client.post("/v1/voice-turns", headers=citizen.headers, data=data, files=files)
    replay = client.post("/v1/voice-turns", headers=citizen.headers, data=data, files=files)
    assert first.status_code == replay.status_code == 503
    assert first.json() == replay.json()
    assert first.json()["speech_meta"]["stt_path"] == providers.stt_path("hi-IN")
    assert calls == ["https://api.sarvam.ai/speech-to-text"]
    assert citizen.state() == before

    correction = citizen.say("Nahi meri income 12 hazaar hai mahine ki")
    assert correction["speech_meta"]["stt_path"] == "text"
    assert citizen.state()["fields"]["last_month_income_inr"]["value"] == 12_000


def test_spoken_language_confirmation_uses_hint_before_pin(client, monkeypatch):
    from app.providers import Recognition

    citizen = Citizen(client)
    seen = []

    def recognize(audio, content_type, locale):
        seen.append(locale)
        return Recognition("मेरा नाम कमला है" if locale is None else "हाँ, सही है।", "hi-IN", "test-stt")

    monkeypatch.setattr("app.providers.transcribe", recognize)
    for index in range(2):
        response = client.post("/v1/voice-turns", headers=citizen.headers,
                               data={"turn_id": str(uuid4()), "expected_revision": 0},
                               files={"audio": ("speech.wav", bytes([index]), "audio/wav")})
        assert response.is_success
        state = citizen.state()
        assert state["fields"] == {}
        assert state["locale"] == (None if index == 0 else "hi-IN")
    assert seen == [None, "hi-IN"]


def test_spoken_language_name_overrides_wrong_detector_and_advances(client, monkeypatch):
    from app.providers import Recognition

    citizen = Citizen(client)
    hints = []
    answers = iter([("Hindi", "en-IN"), ("हाँ, सही है।", "hi-IN"), ("आय प्रमाण पत्र बनवाना है", "hi-IN")])

    def recognize(audio, content_type, locale):
        hints.append(locale)
        transcript, detected = next(answers)
        return Recognition(transcript, detected, "test-stt")

    monkeypatch.setattr("app.providers.transcribe", recognize)
    turns = []
    for _ in range(3):
        state = citizen.state()
        reply = client.post("/v1/voice-turns", headers=citizen.headers,
                            data={"turn_id": str(uuid4()), "expected_revision": state["revision"]},
                            files={"audio": ("speech.wav", b"synthetic utterance", "audio/wav")})
        assert reply.is_success, reply.text
        turns.append(reply.json())
    first, second, third = turns
    assert first["transcript"] == "Hindi" and first["locale"] is None
    assert first["system_action"] == "confirm_language" and "हिंदी" in first["tts_text"]
    assert second["system_action"] == "language_selected" and second["locale"] == "hi-IN"
    assert third["system_action"] == "field_recorded"
    assert citizen.state()["fields"]["service"]["confirmed"]
    assert len({r["display_text"] for r in turns}) == 3
    assert hints == [None, "hi-IN", "hi-IN"]


@pytest.mark.parametrize("response", ["no", "No English", "No Hindi", "I do tailoring"])
def test_wrong_english_guess_releases_hint_and_offers_direct_choices(client, monkeypatch, response):
    from app.providers import Recognition

    citizen = Citizen(client)
    hints = []
    answers = iter(["hello there", response, "I did not hear that", "हिंदी में बात कीजिए"])

    def recognize(audio, content_type, locale):
        hints.append(locale)
        return Recognition(next(answers), "en-IN", "test-stt")

    monkeypatch.setattr("app.providers.transcribe", recognize)
    for action in ["confirm_language", "choose_language", "choose_language", "language_selected"]:
        state = citizen.state()
        assert state["recognition_locale"] is None
        result = client.post("/v1/voice-turns", headers=citizen.headers,
                             data={"turn_id": str(uuid4()), "expected_revision": state["revision"]},
                             files={"audio": ("recording.wav", b"new synthetic turn", "audio/wav")}).json()
        assert result["system_action"] == action and not result["changed_fields"]
        if action == "choose_language":
            assert "Shall we continue in English?" not in result["display_text"]
            assert citizen.state()["pending_context"]["phase"] == "SELECT_LANGUAGE"
            assert result["locale"] is None and result["revision"] == 0
    assert citizen.state()["locale"] == citizen.state()["recognition_locale"] == "hi-IN"
    assert hints == [None] * 4


@pytest.mark.parametrize("request_text", ["No, Hindi please.", "नहीं हिंदी में बात कीजिए", "No please speak Hindi"])
def test_named_alternative_to_language_question_beats_english_tag(client, monkeypatch, request_text):
    from app.providers import Recognition

    citizen = Citizen(client)
    sample = client.get("/v1/voice-samples/en-income").content
    start = client.post("/v1/voice-turns", headers=citizen.headers,
                        data={"turn_id": str(uuid4()), "expected_revision": 0, "sample_id": "en-income"},
                        files={"audio": ("sample.wav", sample, "audio/wav")}).json()
    assert start["system_action"] == "confirm_language"
    monkeypatch.setattr("app.providers.transcribe", lambda *args: Recognition(request_text, "en-IN", "test-stt"))
    result = client.post("/v1/voice-turns", headers=citizen.headers,
                         data={"turn_id": str(uuid4()), "expected_revision": 0},
                         files={"audio": ("correction.wav", b"synthetic", "audio/wav")}).json()
    assert result["system_action"] == "language_selected" and result["locale"] == "hi-IN"
    citizen.revision = result["revision"]
    assert citizen.say("आय प्रमाण पत्र चाहिए")["changed_fields"]["service"]["confirmed"]


def test_non_stt_transient_retry_is_bounded(monkeypatch):
    from app import providers
    import httpx

    attempts = []

    def once_unavailable(*args, **kwargs):
        attempts.append(1)
        return httpx.Response(503 if len(attempts) == 1 else 200, json={"ok": True},
                              request=httpx.Request("POST", "https://provider.invalid"))

    monkeypatch.setattr(providers.httpx, "post", once_unavailable)
    assert providers._post("https://provider.invalid", retry=True) == {"ok": True}
    assert len(attempts) == 2
    attempts.clear()
    with pytest.raises(httpx.HTTPStatusError):
        providers._post("https://provider.invalid")
    assert len(attempts) == 1


def test_labelled_sample_requires_its_bytes_and_localizes_detection(client, monkeypatch):
    citizen = Citizen(client)
    config = client.get("/v1/voice-config").json()
    sample = next(s for s in config["samples"] if s["id"] == "ta-income")
    data = client.get(sample["url"]).content
    assert sha256(data).hexdigest() == sample["sha256"]
    monkeypatch.setattr("app.providers.transcribe", lambda *args: pytest.fail("Example invoked live STT"))

    def submit(recording, sample_id, turn_id):
        return client.post("/v1/voice-turns", headers=citizen.headers,
                           data={"turn_id": str(turn_id), "expected_revision": 0, "sample_id": sample_id},
                           files={"audio": ("clip.wav", recording, "audio/wav")})

    before = citizen.state()
    assert submit(data[:-1], sample["id"], uuid4()).status_code == 422
    assert citizen.state() == before
    turn_id = uuid4()
    result = submit(data, sample["id"], turn_id).json()
    assert result["transcript"] == sample["transcript"] and result["system_action"] == "confirm_language"
    assert result["speech_meta"]["stt_path"] == "sample-replay"
    assert result["locale"] is None and result["speech_meta"]["speech_locale"] == "ta-IN"
    assert "தமிழ்" in result["tts_text"] or "தமிழி" in result["tts_text"]
    assert submit(data, sample["id"], turn_id).json() == result
    assert submit(data, "hi-income", turn_id).status_code == 409
    assert citizen.say("ஆம்")["locale"] == "ta-IN"


def test_full_review_over_bulbul_limit_preserves_all_words_and_audio(monkeypatch):
    from app import providers

    clip = BytesIO()
    with wave.open(clip, "wb") as out:
        out.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        out.writeframes(b"\x01\x00" * 256)
    chunks = []

    def get_clip(text, locale):
        assert locale == "hi-IN" and len(text) <= 2500
        chunks.append(text)
        return clip.getvalue()

    monkeypatch.setattr(providers, "_sarvam_speak", get_clip)
    text = " ".join(["कमला देवी"] * 650)
    with wave.open(BytesIO(providers._bulbul_review_audio(text, "hi-IN"))) as audio:
        assert audio.getnframes() == 256 * len(chunks)
    assert " ".join(chunks) == text


def test_spoken_rule_question_before_language_selection_cannot_supply_income(client, monkeypatch):
    from app.providers import Recognition

    citizen = Citizen(client)
    question = "₹20000 की आय पर क्या वेतन पर्ची देना ज़रूरी है"
    monkeypatch.setattr("app.providers.transcribe", lambda *_: Recognition(question, "hi-IN", "test-stt"))
    first = client.post("/v1/voice-turns", headers=citizen.headers,
                        data={"turn_id": str(uuid4()), "expected_revision": 0},
                        files={"audio": ("question.wav", b"synthetic", "audio/wav")})
    assert first.json()["system_action"] == "confirm_language"
    assert "opening_statement" not in citizen.state()["pending_context"]
    citizen.say("हाँ")
    state = citizen.state()
    assert state["locale"] == "hi-IN" and state["fields"] == {} and state["service_id"] is None


def test_offline_rules_need_citizen_scoped_service_and_area(client, monkeypatch):
    citizen = Citizen(client)
    citizen.say("Hindi")
    monkeypatch.setattr("app.providers.propose", lambda *_: pytest.fail("Rule question reached Gemini"))
    for next_answer in ("Aay praman patra", "Burari"):
        before = citizen.state()
        answer = citizen.say("Salary slip nahi hai")["knowledge"]
        assert answer["status"] == "needs_context" and not answer["citations"]
        assert citizen.state() == before
        citizen.say(next_answer)
    assert citizen.say("Salary slip nahi hai")["knowledge"]["status"] == "supported"
    assert citizen.say("Could you change my document availability?")["system_action"] == "request_edit"


def test_offline_rules_leave_document_question_review_and_approval_intact(client, pg_engine, monkeypatch):
    citizen = Citizen(client)
    for message in ("Hindi", "Aay praman patra", "Main Burari se hoon", "Mera naam Asha Udaharan hai",
                    "Beti ki scholarship ke liye", "Gali 5, Burari, Delhi", "Meri khud ki kamai", "Silai",
                    "Pichhle mahine pandrah hazaar kamaye", "har mahine", "ek lakh bees hazaar"):
        citizen.say(message)
    monkeypatch.setattr("app.providers.propose", lambda *_: pytest.fail("Rule question reached Gemini"))
    before = citizen.state()
    assert before["pending_context"]["field"] == "document_availability"
    progress = client.get("/v1/review", headers=citizen.headers).json()
    with pg_engine.connect() as db:
        updated_at = db.scalar(select(DemoSession.updated_at).where(DemoSession.session_id == citizen.session_id))
    cases = [
        ("Salary slip nahi hai", "supported", "delhi-income-family-proof"),
        ("Kya officer se attest karana hai?", "supported", "delhi-income-self-attestation"),
        ("Kya mere client ka WhatsApp message proof chalega?", "unverified", "delhi-income-family-proof"),
    ]
    for question, status, passage in cases:
        request = citizen.request(question)
        first = citizen.post(request)
        assert first.status_code == 200, first.text
        turn = first.json()
        assert turn["system_action"] == "rule_answer" and turn["changed_fields"] == {}
        assert turn["revision"] == citizen.revision and "https://" not in turn["tts_text"]
        answer = turn["knowledge"]
        assert answer["status"] == status and answer["corpus_version"]
        assert turn["display_text"].startswith(answer["text"])
        assert turn["display_text"].endswith(before["pending_context"]["previous_question"])
        assert passage in {c["id"] for c in answer["citations"]}
        for c in answer["citations"]:
            assert c["service"] == "income_certificate" and c["scope"] == "delhi"
            assert c["excerpt"] and c["section"] and c["source_url"].startswith("https://")
        if status == "unverified":
            assert "Yeh alternative verify nahi hua." in turn["display_text"]
        assert citizen.post(request).json() == turn
        assert citizen.post({**request, "text": "pata nahi"}).status_code == 409
        assert citizen.state() == before
    with pg_engine.connect() as db:
        assert updated_at == db.scalar(select(DemoSession.updated_at).where(DemoSession.session_id == citizen.session_id))
    assert progress == client.get("/v1/review", headers=citizen.headers).json()
    assert not progress["complete"]
    review = citizen.say("pata nahi")["review"]
    assert review["complete"]
    guidance = citizen.say("Kya officer se attest karana hai?")
    assert guidance["display_text"].endswith("क्या आप इस डेमो मसौदे को मंज़ूरी देते हैं?")
    assert "मंज़ूरी देते हैं" in guidance["tts_text"]
    assert citizen.approve(review).is_success
    approved = citizen.state()
    after_approval = citizen.say("Salary slip nahi hai")
    assert "मंज़ूरी देते हैं" not in after_approval["display_text"]
    assert citizen.state() == approved
    assert citizen.download("filled_application").content.startswith(b"%PDF-")
    citizen.say("मैं बुराड़ी में नहीं रहती, मैं नोएडा में रहती हूँ")
    assert citizen.state()["jurisdiction_id"] is None
    assert citizen.download("filled_application").status_code in {404, 409}
    assert citizen.approve(review).status_code == 409


def test_private_pdf_pair_retries_after_second_render_failure(client, pg_engine, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from app import engine
    from app.models import ApplicationStatus

    citizen = Citizen(client)
    for text in ("Hindi", "Aay praman patra", "Burari", "Mera naam Asha Udaharan hai",
                 "Beti ki scholarship ke liye", "Gali 5 Burari Delhi", "Meri khud ki kamai", "Silai",
                 "Pichhle mahine pandrah hazaar kamaye", "Pandrah nahi, baarah hazaar the", "har mahine",
                 "do lakh chaalis hazaar", "pata nahi"):
        citizen.say(text)
    review = citizen.review()
    assert review["complete"]
    request = {**citizen.request("मंज़ूर है"), "snapshot_hash": review["snapshot_hash"]}

    def counts():
        with pg_engine.connect() as db:
            approvals = select(Approval.approval_id).where(Approval.session_id == citizen.session_id)
            return (len(db.scalars(approvals).all()),
                    db.scalar(select(func.count()).select_from(DraftArtifact).where(DraftArtifact.approval_id.in_(approvals))))

    def fail_on_slip(*_):
        raise RuntimeError("synthetic private information in Chromium error")

    assert counts() == (0, 0)
    with monkeypatch.context() as patch:
        patch.setattr("app.artifacts._render_slip", fail_on_slip)
        failed = citizen.post(request)
    assert failed.status_code == 503 and "synthetic private" not in failed.text
    assert counts() == (0, 0)
    assert citizen.state()["status"] == ApplicationStatus.READY_FOR_REVIEW
    assert citizen.download("filled_application").status_code == 404
    assert citizen.download("demo_slip").status_code == 404

    render = engine.render_artifacts
    started, proceed = Event(), Event()

    def hold_render(*args):
        started.set()
        assert proceed.wait(15)
        return render(*args)

    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=1) as worker:
        patch.setattr(engine, "render_artifacts", hold_render)
        finished = worker.submit(citizen.post, request)
        try:
            assert started.wait(15)
            assert citizen.post(request).status_code == 423
            assert counts() == (0, 0)
        finally:
            proceed.set()
        result = finished.result(timeout=60)
    assert result.status_code == 200, result.text
    turn = result.json()
    assert counts() == (1, 2) and citizen.state()["status"] == ApplicationStatus.DRAFT_GENERATED
    assert turn["revision"] == review["revision"] and "सरकारी पोर्टल" in turn["tts_text"]
    assert turn["speech_meta"]["tts_path"].startswith("bundled/sarvam/")
    heard = client.get(turn["audio"]["url"], headers=citizen.headers)
    assert heard.is_success and heard.content[:4] == b"RIFF"
    assert client.get(turn["audio"]["url"]).status_code == 401
    patch_render = lambda *_: pytest.fail("A retry rendered the approved pair a second time")
    monkeypatch.setattr(engine, "render_artifacts", patch_render)
    assert citizen.post(request).json() == turn
    assert citizen.approve(review).json()["approval_id"] == turn["approval"]["approval_id"]
    duplicate = citizen.say("मंज़ूर है")
    assert duplicate["system_action"] == "already_generated" and duplicate["audio"] is None
    assert citizen.say("phir bolo")["speech_meta"]["tts_path"] == turn["speech_meta"]["tts_path"]
    assert counts() == (1, 2)
    citizen.say("Saalana family income ab teen lakh hai")
    assert client.get(turn["audio"]["url"], headers=citizen.headers).status_code == 404
    assert citizen.approve(review).status_code == 409


def test_gateway_malformed_envelope_abstains(monkeypatch):
    from app import providers

    monkeypatch.setenv("LITELLM_BASE_URL", "https://example.invalid")
    monkeypatch.setattr(providers, "verified_llm", True)
    monkeypatch.setattr(providers, "_post", lambda *args, **kwargs: [])
    assert providers.propose("Please write Sita", {"field": "applicant_name"}, "en-IN") is None


def test_purged_session_cannot_receive_a_late_recording_receipt(client, pg_engine, monkeypatch):
    from app.providers import Recognition

    citizen = Citizen(client)

    def recognize(*args):
        removed = client.request("DELETE", "/v1/sessions/current", headers=citizen.headers, json={"confirm": True})
        assert removed.status_code == 204
        return Recognition("हाँ", "hi-IN", "test-stt")

    monkeypatch.setattr("app.providers.transcribe", recognize)
    response = client.post("/v1/voice-turns", headers=citizen.headers,
                           data={"turn_id": str(uuid4()), "expected_revision": 0},
                           files={"audio": ("sample.wav", b"synthetic", "audio/wav")})
    assert response.status_code == 401
    with pg_engine.connect() as connection:
        assert connection.scalar(select(func.count()).where(VoiceTurn.session_id == citizen.session_id)) == 0
