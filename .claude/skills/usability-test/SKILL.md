---
name: usability-test
description: Run usability tests of an application screen or prototype with the three persona agents (MSc student, PhD lead, plant operator). Use when asked to usability-test, user-test or walk a screen through with personas.
---

# Usability test

Personas: `usability-msc-student`, `usability-phd-lead`, `usability-operator`.
They see only the running application, through the T3 Code browser.

1. Name the screen under test and serve it with demo or made-up data, freshly
   loaded for each persona. Never use real lab data.
   Sign in as a real account holding the persona's role. A service-token login
   owns nothing, so it reports permission failures no person would hit. Use a
   viewport of about 1440x900.
2. Write each persona one or two goals in their own words ("put last week's
   results in"), never in the application's vocabulary and without naming pages,
   buttons or tables. Include one goal about getting data back out.
3. Give each persona only the start address, the goals, and the paths of any files
   they would really have. Make the operator's spreadsheet messy.
4. Run them one at a time; they share a browser.
5. Check what was actually stored against what the persona believes was stored.
   A confident wrong result is the most serious finding.
6. Merge the reports: each finding once, with who hit it, ranked by wrong data,
   then blocked, then friction. Keep the persona reports with the results.

Agents read more patiently than people. Treat a pass as weak evidence and a
failure as strong evidence.
