# Trusted click capture

The Worker now accepts capture events only from a trusted server using a separate `CAPTURE_BEARER` secret. The website-origin check is an additional restriction, not proof that a request or customer is genuine. Never put this secret in a web page, tag manager, mobile app, or browser request.

The browser reference in `worker/beacon.js` only remembers the landing-page click ID in the `st_msads_oci_msclkid` cookie. This cookie is an untrusted hint. The snippet alone no longer establishes customer bindings.

## Required booking-server integration

Your booking system must associate the contact and click with a verified submission or authenticated customer session before sending an event. Merely accepting an email typed into a public form does not verify that person's identity. Use the contact from your trusted customer/booking record and a click from the associated server-validated session. Do not build a public forwarding endpoint that attaches the capture secret to arbitrary browser input.

This repository provides the receiving Worker and the browser cookie helper. It cannot supply the customer verification step for an unspecified booking platform. Until that integration exists, leave capture disabled; the engine can still use the hashed-contact fallback for eligible conversions.

From your trusted booking server, send an HTTPS POST to the Worker's `/c` endpoint with `Authorization: Bearer <CAPTURE_BEARER>` and a JSON body. This illustrative body uses synthetic data:

```json
{
  "kind": "form",
  "event_id": "booking-opaque-identifier",
  "ts": "2026-09-04T12:00:00Z",
  "msclkid": "example-click-id",
  "email": "customer@example.com",
  "phone": "+12025550123"
}
```

Use a stable, non-personal event identifier containing only letters, digits, underscores or hyphens, up to 128 characters. The `ts` field is required. Send the persisted event timestamp, in ISO date/time format with timezone, and reuse the entire payload on retries. The event must not be in the future or older than the capture retention period. A server request may omit Origin; if supplied, it must exactly match the configured allowlist.

Record genuine verified submissions without an ad click too: omit `msclkid` or set it to null. These events remain available for capture analysis. A session event uses `kind: "session"` with the verified session's `msclkid` and `dni_number`, the tracked phone number assigned to that session. Session events require the same server-held secret and a stable event identifier.

For live use, replace the example event time and identifier with the persisted verified event. An identity event must precede or equal the conversion timestamp to qualify for matching. Do not replace the event time with the later delivery time.

## Storage and exports

Each event is stored atomically under `trusted:v2:<content fingerprint>`. Competing events are separate records, so a later submission cannot erase an earlier click. Identical payload retries share a storage key; they may still consume a write operation. Form events expire after 100 days, session events after 40 days. These are implementation retention limits, not Microsoft attribution settings.

Email and normalized phone are stored as SHA-256 fingerprints. The last ten phone digits and the tracked session number are also stored for fallback matching; this is customer data, not an anonymous dataset. The original pull input file also contains customer data.

The authenticated `/map` response includes `schema_version: 2`, `ids`, `dni`, `forms`, and `next_cursor`. The server returns one storage page per request. The Python client follows every continuation cursor and rejects legacy exports, missing completion markers, and repeated cursors. Old anonymous `id:`, `dni:` and `form:` keys are excluded. Do not copy them into the trusted namespace.

## What to tell your website visitors

Installing this on a website means the site stores data about its visitors. The site owner, not this project, is responsible for disclosing that. This section describes what the code does so you can describe it accurately; it is not legal advice, and the rules differ by country and state.

What is collected:

- `worker/beacon.js` sets one first-party cookie, `st_msads_oci_msclkid`, holding the Microsoft Ads click ID from the landing-page address. It lasts 90 days. It is an advertising-measurement cookie, not one the site needs in order to work.
- The snippet reads nothing else. It does not record keystrokes, form fields, clicks, or page content, and it sends nothing over the network.
- When your booking server reports a verified booking, the Worker stores the click ID with SHA-256 fingerprints of the customer's email and phone, plus the last ten phone digits, for up to 100 days (40 days for tracked-call sessions).
- The engine then sends the click ID, or the hashed email and phone, with the conversion time and value to Microsoft Advertising.

What that usually means for the site:

- Privacy policy: say that you keep an advertising click identifier in a cookie, that you link it to booking contact details, and that you share conversion data, including hashed contact details, with Microsoft Advertising for ad measurement.
- Cookie consent: where consent is required for non-essential cookies (for example the EU and UK), load the snippet only after the visitor agrees to advertising or measurement cookies. In a tag manager, fire the tag on your consent tool's "granted" signal rather than on every page view.
- Opt-outs: if a visitor opts out of advertising cookies or of the sale or sharing of their data, do not set the cookie, and do not send their booking to the capture endpoint.
- Deletion requests: capture records expire on their own after the periods above. To remove one sooner, delete its `trusted:v2:` key from the Worker's KV namespace.

If you are unsure which of these apply to your business, ask a privacy lawyer before turning capture on. The engine works without capture, using the hashed-contact fallback, though that data is also shared with Microsoft and belongs in the privacy policy.

## Matching

Identity candidates must fall within 90 days before the conversion. The engine tries email fingerprint, phone fingerprint, then the final ten phone digits. Multiple distinct eligible clicks for an identity are withheld as ambiguous; repeated evidence for the same click is acceptable. Older and future bindings do not qualify.

A completed job is handled first by its own link in ServiceTitan: if the call or booking that created it was already sent with a click ID, and happened within the 90 days before the job was completed, the job reuses that click ID. This settles cases the identity rules above would withhold as ambiguous.

Existing tracked-call and submission-time fallbacks remain available under the engine's eligibility rules. They now receive only authenticated capture events. A matching failure can still use the hashed-contact import tier when valid contact data exists. See [normalization.md](normalization.md) for supported inputs.

## Abuse controls

Authentication happens before reading the body, calling the optional limiter, or writing storage. Empty anonymous forms cannot create records. Request bodies are limited while streaming, before the complete payload is buffered. The capture limit is 2,048 bytes and the file-upload limit is 2 MiB.

The optional per-IP limiter limits authenticated senders too. If one server sends all captures, its requests share that limit; configure it for the expected server traffic. Removing it does not remove authentication. Application-level submission verification and bounded retention remain required.

Follow [security-upgrade.md](security-upgrade.md) before deploying this change to an existing installation.
