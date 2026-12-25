# Researcher study protocol: can a researcher read a disease comparison correctly?

Status: **protocol only. No participant has been recruited and no result exists.** Nothing in this file is a finding.
When sessions have been run, results go into a new dated file next to this one, with the number of participants and
who ran the sessions; this file is not edited to add them.

## Question

Given two diseases, can a researcher using the app (a) find which observations connect them, (b) say which data are
missing, (c) challenge the score, (d) reach the original source, and (e) hand over a comparison that someone else can
reproduce, without reading more into the result than it supports?

## Participants

Five to eight people who use disease or drug-target data in their work (graduate students, postdocs, analysts) and
have not used the app. Small on purpose: this is a usability study that finds problems, not a measurement of a
population. Record role and years of experience; record no health information and no personal data beyond that.
Participation is voluntary; a participant may stop at any time. If the sessions are run inside an institution, ask
whether its ethics process applies before recruiting. This document does not grant that approval.

## Set-up

- One build, named by its release id (`make release-manifest`, field `release_id`) and commit. Every participant
  uses the same build, on a laptop browser and, for task 6, a phone.
- Real data only. A build that shows the synthetic-fixture banner must not be used.
- Screen and audio recording only with written consent. Notes otherwise.
- The facilitator reads the tasks aloud and does not explain the interface.

## Tasks

Each task has a correct answer that the facilitator works out beforehand from the JSON export of the same comparison
(`Export JSON` in "Why are these diseases related?"), so correctness is checked against the data, not against opinion.

1. **Find the connection.** "Open the comparison of disease A and disease B. Which layers contribute to the score,
   and which one contributes most?" Correct: the included layers and the strongest one, as in the export.
2. **Say what is missing.** "Which layers were left out for this pair, and why?" Correct: the exclusions and their
   reasons. A participant who reports a left-out layer as "no similarity" has made the error this study looks for.
3. **Challenge the score.** "Switch off the text layer. What happens to the score and to the coverage? Does the
   conclusion change?" Correct: the new values; any answer that describes the change and its direction.
4. **Interpretation check.** Four statements, each answered true, false or cannot tell:
   - "The combined score is the probability that the diseases are related." (false)
   - "A layer that was left out counts as zero." (false)
   - "A high text similarity shows the diseases share biology." (false)
   - "This comparison suggests a treatment for one disease would work for the other." (false)
   Use a pair where at least one biological layer is missing, so the "No biological comparison" or the partial
   statement is on screen.
5. **Reach the source.** "Where does the gene layer's data come from, and which version?" Stop the clock when the
   registry row with source and version is on screen.
6. **Reproduce.** Participant 1 sends the link (or the exported file) to the facilitator, who opens it on a phone in a
   clean browser. Correct: the same diseases, weights, layers and score appear.
7. **Hypothesis reading** (optional, if the hypotheses page is in scope). "What does the direction label on this card
   mean? Does it tell you the drug would help?" Correct: a model output; no.

## Measures

| Measure | How it is recorded |
|---|---|
| Task completion | completed without help / completed with a hint / not completed, per task |
| Correct interpretation | number of the four statements in task 4 answered correctly; verbatim wrong answers |
| Time to source | seconds from the question in task 5 to the registry row being on screen |
| Reproducibility | task 6: same state restored, yes or no; what differed |
| Errors of over-reading | every time a participant states efficacy, diagnosis or "no relation" from missing data, with the screen they were on |
| Free comments | what was unclear, in the participant's words |

Report counts and the list of problems. With this many participants do not report percentages as estimates, do not
test hypotheses, and do not compare against an earlier version unless the same people or a comparable group used both.

## What would change the app

Decided before any session, so results are not explained away:

- Two or more participants read a left-out layer as zero: the exclusion list moves above the layer table.
- Two or more participants answer "true" to the probability statement: the score's label changes.
- Median time to source above 60 seconds: the source link moves into the layer table rows.
- Any failure of task 6: treated as a defect and fixed before the next session.

## Not covered

Clinical use (the app is not for it), accessibility with assistive technology (needs its own sessions with people who
use it), and any claim about which diseases are in fact related.
