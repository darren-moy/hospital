"""Unit tests: Flask routes in app.py (read-only pages)."""

import re

import pytest

from hospital.domain.allergies import add_allergy, list_allergies
from hospital.domain.conditions import add_condition, list_conditions, resolve_condition
from hospital.domain.encounters import start_encounter
from hospital.domain.patients import find_patient_by_mrn, register_patient, search_by_last_name
from hospital.domain.vitals import record_vitals
from hospital.web.app import app


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setitem(app.config, "WTF_CSRF_ENABLED", False)
    return app.test_client()


def test_search_page_loads_with_no_query(client):
    r = client.get("/")
    assert r.status_code == 200
    assert b"No patients found" not in r.data


def test_search_finds_patient_and_links_to_chart(client, patient):
    r = client.get("/?q=love")
    assert r.status_code == 200
    assert b"Lovelace, Ada" in r.data
    assert f'href="/patients/{patient}"'.encode() in r.data


def test_search_with_no_match_says_so(client, patient):
    assert b"No patients found" in client.get("/?q=zz").data


def test_search_too_short_shows_message_not_error(client):
    r = client.get("/?q=a")
    assert r.status_code == 200
    assert b"at least 2 letters" in r.data


def test_chart_shows_patient_details(client, patient):
    r = client.get(f"/patients/{patient}")
    assert r.status_code == 200
    assert b"Lovelace, Ada" in r.data
    assert f"MRN {patient}".encode() in r.data
    assert b"1815-12-10" in r.data


def test_empty_chart_shows_empty_messages(client, patient):
    page = client.get(f"/patients/{patient}").data
    assert b"No allergies recorded." in page
    assert b"No active problems recorded." in page
    assert b"No encounters recorded." in page
    assert b"No vitals recorded." in page


def test_chart_shows_allergies_problems_and_encounters(client, patient):
    add_allergy(patient, "Penicillin", "severe", reaction="Hives")
    add_condition(patient, "E11.9", "Type 2 diabetes", onset_date="2020-01-01")
    start_encounter(patient, "outpatient", "Annual checkup")
    page = client.get(f"/patients/{patient}").data
    for text in [
        b"Penicillin",
        b"Hives",
        b"E11.9",
        b"Type 2 diabetes",
        b"2020-01-01",
        b"Annual checkup",
    ]:
        assert text in page


def test_chart_hides_resolved_conditions(client, patient):
    resolve_condition(add_condition(patient, "J10.1", "Influenza"))
    assert b"Influenza" not in client.get(f"/patients/{patient}").data


def test_chart_links_to_the_resolved_view(client, patient):
    page = client.get(f"/patients/{patient}").data.decode()
    assert "Show resolved" in page
    assert "resolved=1" in page


def test_resolved_view_shows_resolved_conditions(client, patient):
    resolve_condition(add_condition(patient, "J11.1", "Influenza"))
    page = client.get(f"/patients/{patient}?resolved=1").data.decode()
    assert "Influenza" in page
    assert "Hide resolved" in page


def test_resolved_view_lists_active_before_resolved(client, patient):
    resolve_condition(add_condition(patient, "J11.1", "Influenza"))
    add_condition(patient, "I10", "Hypertension")
    page = client.get(f"/patients/{patient}?resolved=1").data.decode()
    assert page.index("Hypertension") < page.index("Influenza")


@pytest.mark.parametrize("value", ["", "0", "true", "yes", "2"])
def test_only_resolved_equals_1_turns_the_view_on(client, patient, value):
    resolve_condition(add_condition(patient, "J11.1", "Influenza"))
    page = client.get(f"/patients/{patient}", query_string={"resolved": value}).data.decode()
    assert "Influenza" not in page


def test_empty_resolved_view_says_no_problems(client, patient):
    page = client.get(f"/patients/{patient}?resolved=1").data.decode()
    assert "No problems recorded." in page


def test_chart_shows_vitals_and_flags(client, patient, open_encounter):
    record_vitals(open_encounter, systolic=150, diastolic=95, heart_rate=72, temperature_f=98.6)
    page = client.get(f"/patients/{patient}").data
    assert b"150/95" in page
    assert b"98.6" in page
    assert b"High blood pressure" in page


def test_chart_without_vitals_says_so(client, patient, open_encounter):
    assert b"No vitals recorded." in client.get(f"/patients/{patient}").data


def test_chart_shows_dash_for_missing_vitals_not_none(client, patient, open_encounter):
    """A vital that wasn't recorded is None in Python; the page must not print that word."""
    record_vitals(open_encounter, heart_rate=72)
    page = client.get(f"/patients/{patient}").data
    assert b"None" not in page
    assert "—".encode() in page


def test_unknown_mrn_is_404(client):
    assert client.get("/patients/999999").status_code == 404


def test_web_pages_do_not_accept_writes(client, patient):
    assert client.post("/").status_code == 405
    assert client.post(f"/patients/{patient}").status_code == 405


def test_chart_links_to_each_encounter(client, patient, open_encounter):
    page = client.get(f"/patients/{patient}").data
    assert f'href="/encounters/{open_encounter}"'.encode() in page


def test_encounter_page_shows_visit_and_patient(client, patient, open_encounter):
    page = client.get(f"/encounters/{open_encounter}").data
    assert b"Lovelace, Ada" in page
    assert f"MRN {patient}".encode() in page
    assert b"open" in page
    assert f'href="/patients/{patient}"'.encode() in page


def test_encounter_page_shows_vitals_and_flags(client, open_encounter):
    record_vitals(open_encounter, systolic=150, diastolic=95)
    page = client.get(f"/encounters/{open_encounter}").data
    assert b"150/95" in page
    assert b"High blood pressure" in page


def test_encounter_page_without_vitals_says_so(client, open_encounter):
    assert b"No vitals recorded." in client.get(f"/encounters/{open_encounter}").data


GOOD_FORM = {
    "first_name": "Grace",
    "last_name": "Hopper",
    "date_of_birth": "1906-12-09",
    "sex": "F",
}


def test_search_page_links_to_register_form(client):
    assert b'href="/patients/new"' in client.get("/").data


def test_register_form_loads(client):
    r = client.get("/patients/new")
    assert r.status_code == 200
    for name in [b"first_name", b"last_name", b"date_of_birth", b"sex"]:
        assert name in r.data


def test_register_creates_patient_and_redirects_to_chart(client):
    r = client.post("/patients/new", data=GOOD_FORM)
    assert r.status_code == 302
    mrn = r.headers["Location"].rsplit("/", 1)[1]
    assert find_patient_by_mrn(mrn)["last_name"] == "Hopper"
    assert b"Hopper, Grace" in client.get(r.headers["Location"]).data


def test_register_with_bad_input_shows_error_and_keeps_values(client):
    r = client.post("/patients/new", data={**GOOD_FORM, "date_of_birth": "2020/01/01"})
    assert r.status_code == 400
    assert b"YYYY-MM-DD" in r.data
    assert b'value="Hopper"' in r.data
    assert search_by_last_name("Hopper") == []


@pytest.mark.parametrize("missing", list(GOOD_FORM))
def test_register_with_a_missing_field_is_an_error_not_a_crash(client, missing):
    data = {k: v for k, v in GOOD_FORM.items() if k != missing}
    assert client.post("/patients/new", data=data).status_code == 400
    assert search_by_last_name("Hopper") == []


def test_register_form_escapes_what_was_typed(client):
    payload = "<b>" + "x" * 60  # too long, so the form is shown again with the value
    r = client.post("/patients/new", data={**GOOD_FORM, "first_name": payload})
    assert r.status_code == 400
    assert b"<b>x" not in r.data


def test_register_without_csrf_token_is_rejected(monkeypatch):
    monkeypatch.setitem(app.config, "WTF_CSRF_ENABLED", True)
    r = app.test_client().post("/patients/new", data=GOOD_FORM)
    assert r.status_code == 400
    assert search_by_last_name("Hopper") == []


def test_register_with_the_forms_csrf_token_works(monkeypatch):
    monkeypatch.setitem(app.config, "WTF_CSRF_ENABLED", True)
    browser = app.test_client()  # keeps the session cookie between requests
    page = browser.get("/patients/new").data.decode()
    token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    r = browser.post("/patients/new", data={**GOOD_FORM, "csrf_token": token})
    assert r.status_code == 302


@pytest.mark.parametrize(
    "path", ["/encounters/999", "/encounters/0", "/encounters/abc", f"/encounters/{2**70}"]
)
def test_bad_encounter_ids_are_404(client, path):
    assert client.get(path).status_code == 404


def test_chart_has_add_allergy_and_add_problem_forms(client, patient):
    page = client.get(f"/patients/{patient}").data
    assert f'action="/patients/{patient}/allergies"'.encode() in page
    assert f'action="/patients/{patient}/conditions"'.encode() in page


def test_add_allergy_from_the_chart(client, patient):
    data = {"substance": "Penicillin", "severity": "severe", "reaction": "Hives"}
    r = client.post(f"/patients/{patient}/allergies", data=data)
    assert r.status_code == 302
    assert r.headers["Location"].endswith(f"/patients/{patient}")
    assert list_allergies(patient)[0]["substance"] == "Penicillin"


def test_add_allergy_error_shows_message_and_keeps_values(client, patient):
    add_allergy(patient, "Penicillin", "mild")
    r = client.post(
        f"/patients/{patient}/allergies",
        data={"substance": "penicillin", "severity": "severe"},
    )
    assert r.status_code == 400
    assert b"already on this patient" in r.data
    assert b'value="penicillin"' in r.data
    assert b"Lovelace, Ada" in r.data  # the chart is still there


def test_add_problem_from_the_chart(client, patient):
    data = {"icd10_code": "e11.9", "description": "Type 2 diabetes", "onset_date": "2020-01-01"}
    r = client.post(f"/patients/{patient}/conditions", data=data)
    assert r.status_code == 302
    assert list_conditions(patient)[0]["icd10_code"] == "E11.9"


def test_add_problem_with_blank_onset_date_is_allowed(client, patient):
    data = {"icd10_code": "I10", "description": "Hypertension", "onset_date": ""}
    assert client.post(f"/patients/{patient}/conditions", data=data).status_code == 302
    assert list_conditions(patient)[0]["onset_date"] is None


def test_add_problem_error_shows_message(client, patient):
    data = {"icd10_code": "banana", "description": "Nope"}
    r = client.post(f"/patients/{patient}/conditions", data=data)
    assert r.status_code == 400
    assert b"ICD-10 code must look like" in r.data
    assert list_conditions(patient) == []


def test_resolve_problem_from_the_chart(client, patient):
    condition_id = add_condition(patient, "J10.1", "Influenza")
    r = client.post(f"/patients/{patient}/conditions/{condition_id}/resolve")
    assert r.status_code == 302
    assert list_conditions(patient) == []
    assert list_conditions(patient, include_resolved=True)[0]["status"] == "resolved"


def test_resolve_button_only_on_active_problems(client, patient):
    active = add_condition(patient, "I10", "Hypertension")
    done = add_condition(patient, "J10.1", "Influenza")
    resolve_condition(done)
    page = client.get(f"/patients/{patient}?resolved=1").data
    assert f"/conditions/{active}/resolve".encode() in page
    assert f"/conditions/{done}/resolve".encode() not in page


def test_cannot_resolve_another_patients_problem(client, patient):
    other = register_patient("Alan", "Turing", "1912-06-23", "M")
    condition_id = add_condition(other, "J10.1", "Influenza")
    r = client.post(f"/patients/{patient}/conditions/{condition_id}/resolve")
    assert r.status_code == 404
    assert len(list_conditions(other)) == 1  # still active


def test_resolving_an_unknown_problem_is_404(client, patient):
    assert client.post(f"/patients/{patient}/conditions/999/resolve").status_code == 404


def test_chart_forms_for_unknown_patient_are_404(client):
    assert client.post("/patients/999999/allergies", data={}).status_code == 404
    assert client.post("/patients/999999/conditions", data={}).status_code == 404


def test_chart_forms_reject_posts_without_a_csrf_token(monkeypatch, patient):
    monkeypatch.setitem(app.config, "WTF_CSRF_ENABLED", True)
    r = app.test_client().post(
        f"/patients/{patient}/allergies", data={"substance": "Latex", "severity": "mild"}
    )
    assert r.status_code == 400
    assert list_allergies(patient) == []
