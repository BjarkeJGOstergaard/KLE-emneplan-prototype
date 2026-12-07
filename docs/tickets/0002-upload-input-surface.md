<!-- labels: wayfinder:grilling -->

# Ticket 0002: Upload input surface and formats

**Status:** Closed
**Map:** [Build-readiness map](0000-build-readiness-map.md)

## Question

Which inputs must the Suggest view accept — file upload only, or paste-text too, and in which file formats?

## Resolution

Resolved during charting (round 2, Q1 — option b):

- **Paste-text box** (quick path, no file needed) **plus** file upload for `.txt` and `.pdf`.
- **`.docx` is ruled out**: the parsing dependency isn't worth it for a prototype edge. Record as a known limitation ("kendte begrænsninger") in the README.
