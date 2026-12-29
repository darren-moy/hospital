import os

from dotenv import load_dotenv
from flask import Flask, abort, flash, redirect, render_template, request, url_for
from flask_wtf.csrf import CSRFProtect

from hospital.domain.allergies import VALID_SEVERITY, add_allergy, list_allergies
from hospital.domain.conditions import add_condition, list_conditions, resolve_condition
from hospital.domain.encounters import get_encounter, list_encounters
from hospital.domain.patients import (
    VALID_SEX,
    find_patient_by_mrn,
    register_patient,
    search_by_last_name,
)
from hospital.domain.vitals import list_vitals

load_dotenv()

app = Flask(__name__)

secret_key = os.environ.get("SECRET_KEY")
if not secret_key:
    raise RuntimeError("SECRET_KEY is not set. Add it to your .env file.")
app.config["SECRET_KEY"] = secret_key
CSRFProtect(app)


@app.template_filter("utc_iso")
def utc_iso(value):
    # SQLite CURRENT_TIMESTAMP is UTC with no zone ("2026-11-09 03:12:00"); mark it as UTC for the browser
    return value.replace(" ", "T") + "Z"


@app.route("/")
def search():
    query = request.args.get("q", "").strip()
    results = None
    error = None
    if query:
        try:
            results = search_by_last_name(query)
        except ValueError as exc:
            error = str(exc)
    return render_template("search.html", query=query, results=results, error=error)


@app.route("/patients/new", methods=["GET", "POST"])
def new_patient():
    form = request.form
    error = None
    if request.method == "POST":
        try:
            mrn = register_patient(
                form.get("first_name", ""),
                form.get("last_name", ""),
                form.get("date_of_birth", ""),
                form.get("sex", ""),
            )
        except ValueError as exc:
            error = str(exc)
        else:
            flash(f"Registered patient with MRN {mrn}.")
            # redirect after successful POST so a refresh doesn't register twice
            return redirect(url_for("chart", mrn=mrn))
    status = 400 if error else 200
    return render_template(
        "new_patient.html", form=form, error=error, sexes=sorted(VALID_SEX)
    ), status


def _patient_or_404(mrn):
    patient = find_patient_by_mrn(mrn)
    if patient is None:
        abort(404)
    return patient


def _render_chart(patient, show_resolved=False, form=None, errors=None, status=200):
    # Build chart page, form refills the add forms; errors hold the message
    mrn = patient["mrn"]
    encounters = list_encounters(mrn)
    for visit in encounters:
        visit["vitals"] = list_vitals(visit["id"])
    page = render_template(
        "chart.html",
        patient=patient,
        allergies=list_allergies(mrn),
        conditions=list_conditions(mrn, include_resolved=show_resolved),
        encounters=encounters,
        show_resolved=show_resolved,
        form=form or {},
        errors=errors or {},
        severities=sorted(VALID_SEVERITY),
    )
    return page, status


@app.route("/patients/<mrn>")
def chart(mrn):
    patient = _patient_or_404(mrn)
    return _render_chart(patient, show_resolved=request.args.get("resolved") == "1")


@app.post("/patients/<mrn>/allergies")
def create_allergy(mrn):
    patient = _patient_or_404(mrn)
    form = request.form
    try:
        add_allergy(
            mrn,
            form.get("substance", ""),
            form.get("severity", ""),
            form.get("reaction", ""),
        )
    except ValueError as exc:
        return _render_chart(patient, form=form, errors={"allergy": str(exc)}, status=400)
    return redirect(url_for("chart", mrn=mrn))


@app.post("/patients/<mrn>/conditions")
def create_condition(mrn):
    patient = _patient_or_404(mrn)
    form = request.form
    try:
        add_condition(
            mrn,
            form.get("icd10_code", ""),
            form.get("description", ""),
            form.get("onset_date") or None,  # an empty date box means "unknown"
        )
    except ValueError as exc:
        return _render_chart(patient, form=form, errors={"condition": str(exc)}, status=400)
    return redirect(url_for("chart", mrn=mrn))


@app.post("/patients/<mrn>/conditions/<int:condition_id>/resolve")
def resolve_problem(mrn, condition_id):
    patient = _patient_or_404(mrn)
    # resolve_condition only takes an id, so check it is one of this patient's active problems
    if condition_id not in {c["id"] for c in list_conditions(mrn)}:
        abort(404)
    try:
        resolve_condition(condition_id)
    except ValueError as exc:
        return _render_chart(patient, errors={"condition": str(exc)}, status=400)
    return redirect(url_for("chart", mrn=mrn))


@app.route("/encounters/<int:encounter_id>")
def encounter(encounter_id):
    try:
        visit = get_encounter(encounter_id)
    except ValueError:
        abort(404)
    if visit is None:
        abort(404)
    return render_template("encounter.html", encounter=visit, vitals=list_vitals(encounter_id))


if __name__ == "__main__":
    # Debug mode's error page can run code, so it stays off unless FLASK_DEBUG=1 is set locally
    app.run(host="127.0.0.1", port=5001, debug=os.environ.get("FLASK_DEBUG") == "1")
