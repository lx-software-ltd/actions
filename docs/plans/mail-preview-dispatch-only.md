# Mail preview dispatch only

Zone: red. `templates/workflows/mail-preview.yml` requests `id-token: write`. The owner approved the trigger change on 15 Dec 2026, and approved the corrections from the review the same day.

`render` runs on `workflow_dispatch` and on a pull request that changes the product's mail paths. `push` and the Monday schedule stay out. `send` runs when the event is `workflow_dispatch`, the ref is `main`, and `MAIL_PREVIEW_ROLE_NAME` is set. A pull request renders the gallery and does not send.

`cancel-in-progress` is true only for `pull_request`, so a later pull request replaces the running render. A dispatch waits. GitHub keeps one waiting run, and a later dispatch replaces that waiting run.

Update `docs/ci-contract.md`, including the capability row that still said no repository has the probe, and `docs/decisions.md`. The template test reads the trigger names with flexible whitespace.

This note is deleted by the pull request that finishes the change.
