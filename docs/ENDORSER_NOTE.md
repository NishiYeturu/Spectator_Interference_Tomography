# arXiv endorsement request (template)

Since 21 January 2026, a first-time arXiv submitter needs a personal endorsement from an
established author in the category; an institutional email alone no longer suffices. Send this
to an ASU faculty member who has published in cs.DC, cs.PF or cs.LG (ideally one who knows your
work). Attach the v0.2 PDF (`make -C paper v2-preprint`, which writes
`paper/build/sit-v2-preprint.pdf`) and replace the bracketed parts. Send it only after the release
checklist's legal steps (A1-A2) are done, because sharing the manuscript is a disclosure.

---

**Subject:** arXiv endorsement request: early warning of tail-latency SLO breaches (cs.DC)

Dear Professor [name],

I am an undergraduate at Arizona State University [program], and I am preparing my first arXiv
preprint, "Does the Latency Distribution Widen Before It Breaks? A Pre-Registered Test on a
Contention Testbed and Production LLM Traces", with Sreenishanth Yeturu (The Grainger College of
Engineering, University of Illinois Urbana-Champaign). arXiv now asks first-time submitters for an
endorsement from an established author in the category, and I would be grateful if you would
consider endorsing me for cs.DC.

In brief: we test, with protocols registered before each held-out dataset was read, on a
contention testbed and three public production traces of LLM serving, whether the spread of the
latency distribution warns of p95 SLO breaches earlier than the p95 itself, comparing ten
detectors at matched false-alarm rates; the thresholds use a delayed-feedback calibration whose
long-run false-alarm rate is guaranteed under arbitrary drift. We find no evidence that it does: the spread
moved first no more often than the p95 after injected contention, gave no detectable early
warning on 107 and 294 production breach episodes, and a plain calibrated p95 threshold did as
well as the learned forecasters in production.

The PDF is attached, and the code, data and protocols are public at [repository URL]. If it
would help, I am happy to meet for ten minutes to walk you through it. Endorsing only confirms
that the paper is appropriate for the category; it does not imply review or approval of its
content.

Thank you for considering this.

Best regards,
Ayaan Khan
askhan21@asu.edu

---

How it works: when you start the submission, arXiv shows an endorsement request with a code;
forward it to the endorser, who follows the link in it. Policy:
<https://blog.arxiv.org/2026/01/21/attention-authors-updated-endorsement-policy/>.
