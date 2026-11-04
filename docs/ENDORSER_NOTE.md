# arXiv endorsement request (template)

Since 21 January 2026, a first-time arXiv submitter needs a personal endorsement from an
established author in the category; an institutional email alone no longer suffices. Send this
to an ASU faculty member who has published in cs.DC, cs.PF or cs.LG (ideally one who knows your
work). Attach the PDF (`make -C paper preprint`) and replace the bracketed parts. Send it only
after the release checklist's legal steps (A1-A2) are done, because sharing the manuscript is a
disclosure.

---

**Subject:** arXiv endorsement request: early warning of tail-latency SLO breaches (cs.DC)

Dear Professor [name],

I am [an undergraduate / a student] at ASU [program], and I am preparing my first arXiv
preprint, "Does the Latency Distribution Widen Before It Breaks? Calibrated Early Warning of
Tail-Latency SLO Breaches in Shared LLM Serving", with Sreenishanth Yeturu [affiliation]. arXiv
now asks first-time submitters for an endorsement from an established author in the category,
and I would be grateful if you would consider endorsing me for cs.DC.

In two sentences: we test, with a pre-registered protocol on a real LLM-serving testbed with
injected interference and on a public microservice benchmark, whether the spread of the latency
distribution warns of p95 SLO breaches before they happen, comparing ten detectors at matched
false-alarm rates; the thresholds use a delayed-feedback calibration whose long-run false-alarm
rate is guaranteed under arbitrary drift. [One sentence with the main result.]

The PDF is attached, and the code, data and protocol are public at [repository URL]. If it
would help, I am happy to meet for ten minutes to walk you through it. Endorsing only confirms
that the paper is appropriate for the category; it does not imply review or approval of its
content.

Thank you for considering this.

Best regards,
[Name]
[ASU email]

---

How it works: when you start the submission, arXiv shows an endorsement request with a code;
forward it to the endorser, who follows the link in it. Policy:
<https://blog.arxiv.org/2026/01/21/attention-authors-updated-endorsement-policy/>.
