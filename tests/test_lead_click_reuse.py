"""A completed job reuses the click ID already matched to the call or booking that created it."""
import json
from datetime import datetime, timezone

from st_msads_oci.assemble import assemble_csv
from st_msads_oci.clickid import sent_click_ids, tier_rows
from st_msads_oci.ledger import Ledger
from st_msads_oci.rows import (GOAL_BOOKED_JOB, GOAL_BOOKED_JOB_CALL, GOAL_COMPLETED_JOBS, UploadRow,
                               parse_utc, project_rows_from_payload, rows_from_payload)
from tests.conftest import make_settings
from tests.test_end_to_end import run_cli

E, P = "a" * 64, "b" * 64
EMPTY_MAP = {"ids": {}, "dni": {}, "forms": []}
CAMPAIGNS = [{"id": 1, "name": "Example Brand - Search - MS", "category": "Paid Microsoft"}]
CALL_TS = parse_utc("2026-07-01T15:00:00Z")


def _row(goal, st_id, ts, **kw):
    r = UploadRow(goal, st_id, parse_utc(ts), 1, "Example Brand - Search - MS", "Paid Microsoft",
                  "c", None, [], email_hash=E, phone_hash=P)
    for k, v in kw.items():
        setattr(r, k, v)
    return r


def _job(ts="2026-07-20T15:00:00Z", **kw):
    return _row(GOAL_COMPLETED_JOBS, 20, ts, value=249.0, **kw)


def test_job_takes_click_id_of_its_lead_call():
    sent = {(GOAL_BOOKED_JOB_CALL, 7): ("mclk_call", CALL_TS)}
    tier_a, tier_b, _ = tier_rows([_job(lead_call_id=7)], EMPTY_MAP, {}, sent)
    assert [(r.msclkid, r.click_source) for r in tier_a] == [("mclk_call", "lead")]
    assert tier_b == []


def test_job_takes_click_id_of_its_web_booking():
    sent = {(GOAL_BOOKED_JOB, 5): ("mclk_web", CALL_TS)}
    tier_a, _, _ = tier_rows([_job(booking_id=5)], EMPTY_MAP, {}, sent)
    assert [r.msclkid for r in tier_a] == ["mclk_web"]


def test_lead_link_settles_an_otherwise_ambiguous_identity():
    mapping = {**EMPTY_MAP, "ids": {"e:" + E: [{"m": "mclk_call", "ts": "2026-07-01T14:50:00Z"},
                                               {"m": "mclk_other", "ts": "2026-07-10T14:50:00Z"}]}}
    sent = {(GOAL_BOOKED_JOB_CALL, 7): ("mclk_call", CALL_TS)}
    tier_a, _, _ = tier_rows([_job(lead_call_id=7)], mapping, {}, sent)
    assert [r.msclkid for r in tier_a] == ["mclk_call"]


def test_job_whose_lead_call_had_no_click_stays_contact_info_only():
    sent = {(GOAL_BOOKED_JOB_CALL, 999): ("someone_elses_click", CALL_TS)}
    tier_a, tier_b, _ = tier_rows([_job(lead_call_id=7)], EMPTY_MAP, {}, sent)
    assert tier_a == [] and [r.st_id for r in tier_b] == [20]


def test_lead_older_than_the_90_day_click_window_is_not_reused():
    sent = {(GOAL_BOOKED_JOB_CALL, 7): ("mclk_call", CALL_TS)}
    tier_a, tier_b, _ = tier_rows([_job("2026-10-15T15:00:00Z", lead_call_id=7)], EMPTY_MAP, {}, sent)
    assert tier_a == [] and len(tier_b) == 1


def test_call_matched_and_job_completed_in_the_same_run():
    call = _row(GOAL_BOOKED_JOB_CALL, 7, "2026-07-01T15:00:00Z", lead_call_id=7)
    calls = {7: {"id": 7, "direction": "Inbound", "to": "5555550190",
                 "receivedOn": "2026-07-01T15:00:00Z"}}
    mapping = {**EMPTY_MAP, "dni": {"5555550190": [{"ts": "2026-07-01T14:50:00Z", "m": "mclk_now"}]}}
    tier_a, _, _ = tier_rows([_job("2026-07-01T19:00:00Z", lead_call_id=7), call], mapping, calls)
    assert {r.st_id: r.msclkid for r in tier_a} == {7: "mclk_now", 20: "mclk_now"}


def test_sent_click_ids_reads_them_back_using_configured_goal_names(tmp_path):
    settings = make_settings(goal_names={GOAL_COMPLETED_JOBS: "Jobs", GOAL_BOOKED_JOB: "Web",
                                         GOAL_BOOKED_JOB_CALL: "Phone"})
    call = _row(GOAL_BOOKED_JOB_CALL, 7, "2026-07-01T15:00:00.5Z", msclkid="mclk_call")
    assemble_csv([call], tmp_path / "oci-clickid_2026-07-02.csv", settings.goal_names)
    ledger = Ledger()
    ledger.add_row(call, "2026-07-02", tier="A")
    ledger.add_row(_job(), "2026-07-21", tier="B")      # no click ID: must not appear
    assert sent_click_ids(ledger.uploaded, tmp_path, settings) == {
        (GOAL_BOOKED_JOB_CALL, 7): ("mclk_call", CALL_TS)}


def test_one_conversion_recorded_with_two_click_ids_fails_closed(tmp_path):
    settings = make_settings()
    call = _row(GOAL_BOOKED_JOB_CALL, 7, "2026-07-01T15:00:00Z", msclkid="mclk_1")
    ledger = Ledger()
    ledger.add_row(call, "2026-07-02", tier="A")
    assemble_csv([call], tmp_path / "oci-clickid_2026-07-02.csv", settings.goal_names)
    call.msclkid = "mclk_2"
    assemble_csv([call], tmp_path / "oci-clickid_2026-07-03.csv", settings.goal_names)
    assert sent_click_ids(ledger.uploaded, tmp_path, settings) == {}


def test_partner_answered_call_counts_as_the_jobs_lead_call():
    payload = {"campaigns": CAMPAIGNS, "jobs": [
        {"id": 20, "completedOn": "2026-07-20T15:00:00Z", "campaignId": 1, "invoiceTotal": 10.0,
         "leadCallId": None, "partnerLeadCallId": 7, "bookingId": None}]}
    assert rows_from_payload(payload)[0].lead_call_id == 7


def test_partner_answered_call_counts_as_the_projects_lead_call():
    payload = {"campaigns": CAMPAIGNS, "project_jobs": {"900": [
        {"id": 20, "jobStatus": "Completed", "total": 5000.0, "completedOn": "2026-07-20T15:00:00Z",
         "createdOn": "2026-07-01T15:05:00Z", "campaignId": 1, "leadCallId": None, "bookingId": None,
         "partnerLeadCallId": 7, "email": "jane.doe@example.com", "phones": []}]}}
    now = datetime(2026, 7, 21, tzinfo=timezone.utc)
    rows, *_ = project_rows_from_payload(payload, Ledger(), now, "2026-07-21", "Paid Microsoft")
    assert rows[0].lead_call_id == 7


def test_cli_call_one_day_job_completed_weeks_later(tmp_path):
    """End to end: the tracked-number record has expired by the time the job completes."""
    p, mp = tmp_path / "input.json", tmp_path / "oci_map.json"
    contact = {"customerName": "Jane Doe", "email": "jane.doe@example.com", "phones": ["(555) 555-0100"]}
    base = {"generated_at": "2026-07-02T12:00:00Z", "campaigns": CAMPAIGNS, "bookings": [],
            "jobs": [], "calls": []}
    p.write_text(json.dumps({**base, "calls": [
        {"id": 7, "receivedOn": "2026-07-01T15:00:00Z", "to": "5555550190", "from": "5555550100",
         "direction": "Inbound", "callType": "Booked", "campaign": {"id": 1}, **contact}]}))
    mp.write_text(json.dumps({**EMPTY_MAP, "dni": {
        "5555550190": [{"ts": "2026-07-01T14:50:00Z", "m": "mclk_call"}]}}))
    r = run_cli(tmp_path, p, now="2026-07-02T12:00:00Z")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout.splitlines()[-1])["tier_a"] == 1

    mp.write_text(json.dumps(EMPTY_MAP))
    p.write_text(json.dumps({**base, "jobs": [
        {"id": 20, "completedOn": "2026-08-20T15:00:00Z", "campaignId": 1, "invoiceTotal": 249.0,
         "leadCallId": None, "partnerLeadCallId": 7, "bookingId": None, "projectId": None, **contact}]}))
    r = run_cli(tmp_path, p, now="2026-08-21T12:00:00Z")
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.splitlines()[-1])
    assert (out["tier_a"], out["tier_b"]) == (1, 0)
    assert "mclk_call,ServiceTitan Completed Jobs - MS" in (tmp_path / "output/oci-clickid.csv").read_text()
