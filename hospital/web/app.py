import os
import secrets

from flask import Flask, abort, redirect, render_template, request, url_for
from flask_wtf.csrf import CSRFProtect

from hospital.domain.allergies import list_allergies
from hospital.domain.conditions import list_conditions
from hospital.domain.encounters import get_encounter, list_encounters
from hospital.domain.patients import (
    VALID_SEX,
    find_patient_by_mrn,
    register_patient,
    search_by_last_name,
)
from hospital.domain.vitals import list_vitals

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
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
            # redirect after successful POST so a refresh doesn't register twice
            return redirect(url_for("chart", mrn=mrn))
    status = 400 if error else 200
    return render_template(
        "new_patient.html", form=form, error=error, sexes=sorted(VALID_SEX)
    ), status


@app.route("/patients/<mrn>")
def chart(mrn):
    patient = find_patient_by_mrn(mrn)
    if patient is None:
        abort(404)
    show_resolved = request.args.get("resolved") == "1"
    encounters = list_encounters(mrn)
    for encounter in encounters:
        encounter["vitals"] = list_vitals(encounter["id"])
    return render_template(
        "chart.html",
        patient=patient,
        allergies=list_allergies(mrn),
        conditions=list_conditions(mrn, include_resolved=show_resolved),
        encounters=encounters,
        show_resolved=show_resolved,
    )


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
    app.run(host="127.0.0.1", port=5000, debug=os.environ.get("FLASK_DEBUG") == "1")
