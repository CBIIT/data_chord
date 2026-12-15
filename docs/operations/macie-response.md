# Amazon Macie finding response

## Purpose

DataChord is not intended to process sensitive or regulated personal data. Amazon
Macie is a detective backstop: each environment's scheduled classification job
examines 100 percent of objects in that environment's private workflow bucket
once per day. Macie does not block uploads or automatically delete data.

## Ownership

- DataChord Engineering owns the application bucket, classification-job
  configuration, and first technical investigation.
- The Cloud One security or governance contact decides whether a confirmed
  finding requires escalation, incident handling, or a retention exception.
- The data owner decides whether a file may be retained, redacted, or removed.

## Triage procedure

1. Open Amazon Macie in the deployment account and `us-east-1`.
2. Confirm that the finding applies to a `data-chord-*-workflow-*` bucket and
   record the environment, finding ID, severity, object key, discovery type,
   and detection time.
3. Do not download or copy the object into a ticket, chat, or local workstation.
   Share only the minimum metadata needed to coordinate the response.
4. Identify the responsible data owner from the workflow context. Notify the
   Cloud One security or governance contact for any credible sensitive-data
   finding; use the organization's incident path for high-severity findings.
5. With the data owner's and governance contact's direction, remove, redact, or
   retain the object. Do not delete data based only on an automated Macie match.
6. Re-run classification for the affected object or confirm that a later
   scheduled run no longer detects the data.
7. Record the disposition, approver, and completion time without copying the
   sensitive contents into the response record.

## Routine operational check

At least weekly while the application is in active testing, DataChord
Engineering should confirm that each deployed environment's scheduled job is
`RUNNING` and review open findings. The job name begins with
`data-chord-<environment>-workflow-sensitive-data-discovery-`.

## Current limitations

- Finding notifications are not yet routed to a shared alert destination.
- Workflow-data retention and deletion periods remain a governance decision.
- Macie findings are not a substitute for preventing users from submitting
  sensitive data or for the NIH incident-response process.
