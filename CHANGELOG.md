# Changelog

## Unreleased

### Added

- Form Filler can search an official notice and linked Documents pages for claim-form PDFs, retrieve a selected candidate link in memory, and reuse the existing PDF inspection and unsigned draft flow.
- Claim review can preview each filled page before saving an unsigned PDF draft.
- Authenticated form discovery and retrieval routes enforce HTTPS, public-IP DNS checks, host allowlists, no redirects, a 3 MB PDF limit, and current-link revalidation.
- Optional Chrome/Edge browser helper with current-packet checks, reviewed field mapping, and explicit authorization before transmitting ordinary answers to the exact official page.
- Authenticated helper download and minimal browser-packet endpoint. Signing, checkboxes, attachments, and final submission remain manual.
- Browser tests cover changed forms, existing answers, sensitive fields, consent, stale packets, and expired references.

### Changed

- Combined Opportunities into Claim Finder, with a Show all saved claims option for closed records and announcements.

- Removed Audit log from navigation; internal approval and submission records remain stored.

- Simplified claim details to a name, short review box, website link, and one next-step button.
- Replaced the manual source-review form with a direct Open claim page link for discovered leads.
- Removed the Discovery observations and Edit details buttons from claim details to keep review focused on eligibility and the official form.

- The home screen is now Claim Finder, with short instructions, a single search button, default source selections, and easy-to-read claim cards. Source options and search details expand when needed.
- Form Filler has its own navigation entry and preparation screen.

### Added

- Home-screen installation for supported phone and desktop browsers, with the supplied Claim Huntr icon and iPhone/Android instructions. The installed app requires an internet connection.

- PDF inspection returns page text, interactive field labels, required flags, and top-left field positions. The review screen shows extracted text beside page previews.
- Pages without a text layer explicitly require visual review; OCR is not implemented.

### Fixed

- API tests isolate login rate-limit state so additional endpoint tests do not cause unrelated sign-in failures.

## 0.1.0 — Initial MVP

### Added

- Rose-led gothic editorial dashboard and responsive private claim workspace.
- Source discovery, optional AI extraction, explainable eligibility, duplicate protection and seven priority queues.
- Evidence references, exact-packet approval, human submission handoff, confirmations and payment/status records.
- PostgreSQL migrations, optional existing Redis integration, in-app monitoring alerts and audit history.
- Secure configuration, Railway/Docker deployment and PostgreSQL/Redis CI startup checks.
