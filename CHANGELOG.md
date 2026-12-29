# Changelog

All notable changes to the **Agentic AI ADK** project will be documented in this file. This project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]
### Added
* **C2M2 v2.1 & NIST CSF 2.0 Cybersecurity Maturity Assessment Pipelines**: Full end-to-end cybersecurity maturity assessment capabilities across `process_toolkit`, `process_interface`, MCP (`ProcessToolkitServer`), Agent Cards & Workflows (`agentic_web`), GCP ADK (`samples/GCP/ProcessEngineering`), Neuro-SAN (`samples/Neurosan/ProcessEngineering`), WebClient, `scripts/regenerate_artifacts.py`, and `scripts/deterministic_extractor.py`:
  * **C2M2 v2.1** (`c2m2`, 10 Domains and all 43 published Objectives, with DOE's names and numbering, MIL0–MIL3 on 0.0–3.0 scale, DOE/CESER/CMU SEI non-endorsement posture).
  * **C2M2 practice self-evaluation**: all 356 practices can be answered one by one (Fully, Largely, Partially or Not Implemented) in the workbook, the guided interview, an update or an import. MILs follow C2M2's cumulative rule, unanswered practices are never guessed, and the report and deck show the level reached per domain and the practices still missing.
  * **NIST CSF 2.0 subcategory self-evaluation**: all 106 subcategories can be answered one by one in the workbook, the guided interview, an update or an import, like the C2M2 practices. A category is rated once all its subcategories are answered, as the average response. NIST sets no such rule, so reports say that the method is this utility's own.
  * **C2M2 and NIST CSF 2.0 reports, decks and workbooks follow the FinOps and ITSM ones**: the same 15-chapter report, slide order and slide style, with a full dashboard, traffic-light heatmap, maturity journey, evidence confidence, impact/effort matrix and 12-month modeled scenario. Workbooks add 5-Dimension Rubric & Model, Instructions & Guide (blank template) and Visual Analytics & Results tabs, and refuse scores and weights outside their range. Every tab uses the same banners, header colors and cover style; tab names and cell positions are unchanged, so existing workbooks still import.
  * **C2M2 and NIST CSF 2.0 field names**: assessments that an agent saved with other field names (such as `risk_name` or `mfa_coverage_pct`) are now read correctly instead of crashing the report or losing content, and saving warns about anything that cannot be shown. The agents are told the exact names.
  * **Completed C2M2 and NIST CSF 2.0 workbooks** attached to a new assessment request are imported exactly, not re-read by the model.
  * **Remediation backlogs**: the router, backlog and project plan agents in both ports now handle C2M2 and NIST CSF 2.0 assessments like FinOps and ITSM ones, with example backlogs for each.
  * **Guided interview**: a scope name that matches no C2M2 or NIST CSF 2.0 area is reported instead of silently covering the whole framework.
  * **Out of credit**: when the AI provider's account has no credit left, both ports now say so and link to the billing page, instead of blaming the API key (Neuro SAN) or reporting an internal error (GCP web service). A `-f` script stops there, so its later shell commands no longer delete files that the failed requests should have restored.
  * **Runs that went silent**: a Mac that fell asleep during a `-f` script left it waiting on a dead connection. `-f` and `-i` runs now keep the Mac awake, a model call's time limit counts time asleep, and Neuro SAN asks again after a timeout or dropped connection instead of failing.
  * **Reviews of new FinOps and ITSM assessments** (both ports): owners, success measures, savings figures, dates and benchmark sources the client did not give are left out when the assessment is saved, and a review issue that the saved assessment proves wrong no longer keeps the review open; it is logged instead.
  * **Assessment confidence, assumptions and evidence gaps** (all four assessments, both ports): reports and decks have a section with the confidence level and why, the assumptions made, and the evidence gaps with the estimated confidence once they are closed. The consultants, the MCP server (`get_assessment_confidence_report`), `GET /artifacts/<name>/confidence` and the web client return it too.
    * Topics marked "Not known" in a guided interview are included, recorded assumptions are never left out, the most important gaps come first, and estimates are marked as such. Without a backend the web client shows only the figures saved in the assessment.
  * **Decks with long text**: text is no longer cut with an ellipsis. Where it cannot fit even at the smallest font, it is shortened between words and marked "(shortened)", and tables no longer run over the box below or off the slide.
  * **Review of the FinOps and ITSM parity work** (all four assessments, both ports):
    * With a remote toolkit server (`PROCESS_TOOLKIT_MODE=mcp`), the review loop now sees the reviews and approvals saved there. It used to overwrite a saved review with an empty one, and never saw an approval.
    * A dollar figure updated more than once keeps its "(now ...)" mark; a level calculated from a figure is no longer shown as the client's own FinOps rating; an import agent's restore needs a real file path, and an ITSM restore saves the file as it is.
    * FinOps weighting presets have short names such as `banking`; ITIL certification claims are found also next to an unrelated "no"; options sent as `null` mean the default; the ITSM workbook can leave out areas; GCP reports come with the saved ratings table and charts, as in Neuro SAN; the ITSM update reviewer runs the consistency check.
    * Web client: FinOps gets a capability heatmap with Crawl/Walk/Run colors; radars read imported scores; level names have the server's scores; a missing target is gray instead of scored; gauges label a self-rating as such; charts inside list items are drawn; the actions CSV has owner, success measure and benefit range; a backend error is no longer followed by a connection error.
  * **Second live recheck of the FinOps and ITSM steps** (both ports): a new ITSM assessment no longer holds 5-Dimension scores the client did not give, an area's level follows its own practice scores, and reviewers no longer ask to remove areas the client gave figures for; an ITSM import keeps questionnaire answers the agent left out; "no formal FinOps CoE" and similar denials no longer count as having one; and a suggested rating explains why its score differs from the report's.
  * **Live recheck of the fixed FinOps and ITSM steps** (both ports): asking what is left in a guided interview no longer widens its scope (all four assessments); an ITSM import with two values for one figure saves the measured one instead of being refused, reports a refused save as an error, and an import agent can no longer save a version of its own (all four); ITSM practices an author numbered differently are matched by name, so their ratings are neither lost nor swapped; a new FinOps or ITSM assessment lists the recommendations its roadmap cites, with a priority; consistency checks read the saved assessment, not a copy typed by the reviewer; and calculated levels are not shown as the client's self-rating.
  * **Second live FinOps run after the parity review** (both ports): when the author of a new assessment saves nothing, all four pipelines give it the client's facts again instead of reviewing an empty assessment; a resumed FinOps or ITSM interview keeps its scope; figures are read on either side of their name and with a tilde ("61% of our spend is allocated", "CFR ~14%"); a FinOps import checks the claimed cost allocation against the billing export; non-production CPU no longer counts as production, and environments that run 24/7 count as Crawl; and a calculated FinOps rating is no longer shown as the client's self-rating.
  * **Updated figures in older text** (all four assessments, both ports): findings, takeaways and recommendations that quote a figure an update replaces are marked, such as "20% (now 7.5%)", and the update says so.
  * **Second live ITSM run after the parity review** (both ports): FinOps and ITSM reviews and intake facts reach their own pipeline also when an agent names no mailbox, as for C2M2 and NIST CSF 2.0; an ITSM import rates only areas the files cover, reads the 5-Dimension scores from the documents themselves and rates areas from their figures; a calculated rating is no longer shown as the client's self-rating; the heatmap shows an area's level once instead of once per practice; interview answers count as evidence; and a claim quoted next to the measured figure is no longer reported as a conflict.
  * **First live ITSM run after the parity review** (both ports; interview and review fixes also for FinOps): a guided interview records an answer under the question it is about, says when the organization or scope was never saved, saves the platform, spend and ticket volume from a plain answer, and returns the question ready to show. ITSM suggested ratings use the saved KPIs of areas nobody has rated, a KPI saved in one place is copied to the other so the simulation finds it, and a new assessment keeps only ratings the client's facts support. An overall self-rating is recorded only when the documents state it and the framework has that level. When a reviewer saves no verdict, the loop asks for it once more (all four assessments, Neuro SAN). FinOps and ITSM return a ready-made heatmap and 5-Dimension/5-Lens radar of the saved scores and a table of what is captured, so agents need no invented chart values; a new FinOps assessment also keeps only ratings the client gave facts for; the ITSM consistency check separates client gaps from trademark claims; and the GCP port saves a verdict that a reviewer only answered.
  * **First live FinOps run after the parity review** (all four assessments, both ports): a section sent with one changed field no longer erases the rest of it; an organization answer no longer fills the spend question. FinOps and ITSM also return ready-made ratings tables, gauges and lists of the files really written, state scores out of 5, and compare a suggested rating with the client's own claims. FinOps uses the measured commitment coverage when the billing export and another document contradict the claim, and updates workbook answers along with the field they feed. The FinOps review asks only for fixes the author can make, naming the IDs to link; missing owners, measures and unscoped savings are listed as gaps for the client.
  * **Sixth live NIST CSF run** (C2M2 and NIST CSF 2.0, both ports): restoring a saved assessment copies the file itself, because an agent that typed it again lost a rated category; in a new assessment, an area without a supporting fact keeps no level that would still be scored, and one rated from a measurement keeps its exact score; an answer sent with an area as its scope no longer narrows a full-framework interview; and the official names are listed in the form they are shown in, so their IDs are not swapped.
  * **Eighth live C2M2 run** (C2M2 and NIST CSF 2.0, both ports): the consistency check states which scores each level covers and whether every saved level matches, so a reviewer no longer rejects a correct level; missing 5-Dimension scores are not a defect; workbooks read during an import are listed among its source files; and a note such as "Not assessed in this phase" is not evidence.
  * **Reviews and backlogs** (all assessments): review findings saved in another shape are shown instead of "(no instruction text recorded)"; a missing backlog title is built from the start of the description without cutting it off mid-sentence where possible; and sign-off milestones need only one or two acceptance criteria.
  * **Summaries and rebuilt files** (C2M2 and NIST CSF 2.0, both ports): the saved measurements come as a ready-made table that marks which values were only claimed; imports use the full level names; and a request that names the files to rebuild leaves the others alone, unless they exist and would go out of date, which the reply then says.
  * **Seventh live C2M2 run** (C2M2 and NIST CSF 2.0, both ports): client figures that the author agent leaves out of a new assessment are saved, and the area's score is checked against them; a suggested rating comes with its own gauge; a refused score no longer leads to an interview question; figures written with a colon ("MFA coverage: 68%") are read; and a finished interview counts only the areas in its scope.
  * **Assessment backlogs**: a feature or story without a source reference takes its parent's, and a feature that holds only a milestone no longer gets the save rejected.
  * **Sixth live C2M2 run** (C2M2 and NIST CSF 2.0, both ports): an area rated only by level is also checked against the client's figures; an answer about one area no longer narrows a full-framework interview to it; a figure an agent counted in the telemetry export is no longer reported as a management claim; and the consistency check says itself whether it found Fragile Heroics.
  * **Unusable model replies**: when Gemini reports its own reply as malformed, both ports ask again instead of losing the agent's answer.
  * **Team size in assessment backlogs**: roles written as text ("IAM Engineer (20%)") are also raised to what their stories need, so a team of several people no longer counts as one.
  * **Fifth live C2M2 run** (C2M2 and NIST CSF 2.0, both ports): a new assessment's scores are checked against the client's figures however the intake is worded; remediation plans get a sign-off milestone per phase also when the epics are not named "Phase 1"; an epic without a title is named after its theme. Naming every area as the interview scope counts as the full framework, so the spend question is asked. Editing a `-f` script during a run no longer changes that run.
  * **Project plans** (all backlogs): features that depend on nothing and share no role run side by side before any task is shortened to fit the target.
  * **Fourth live C2M2 run** (C2M2 and NIST CSF 2.0, both ports): a folder with several completed workbooks is merged exactly, also when a request reaches the creation pipeline, and the author agent can no longer replace those ratings; "import ... from <directory>" goes to the import agent; areas described as "not assessed" stay unrated instead of MIL0 or Tier 1; practice answers the client did not give are not saved.
  * **Third live C2M2 run** (C2M2 and NIST CSF 2.0, both ports): figures written before their labels ("78% MFA coverage, 65% PAM") go to the right measure; a request to change the interview's scope is no longer saved as the security spend; a new assessment's scores follow the client's own measurements and invent no dimension scores; an approved review is no longer reported as "REVISION REQUIRED"; baseline comparisons, finalized interviews and simulations return ready-made tables, charts and the targets used.
  * **Backlog saves**: story titles left out of a revision come from the saved backlog, source references missing from a C2M2 or NIST CSF assessment are replaced by the parent item's, and a rejected save prints one short line instead of every problem.
  * **CI**: the shared toolkit, process interface, web client and `scripts` test suites now run on every push.
  * **C2M2 objectives**: without practice responses, each is rated as a whole by its own questionnaire question. Assessments, baselines, extractions and workbooks made with the earlier 23-objective list are converted by name; objectives that list did not cover stay unrated.
  * **NIST CSF 2.0** (`nist_csf`, 6 Core Functions, all 22 official Categories `GV.OC`–`RC.CO`, Implementation Tiers 1–4 on 1.0–4.0 scale, NIST non-endorsement posture).
  * Full functional parity with FinOps and ITSM Maturity: creation/update review loops, multi-asset ETL importer with deterministic CSV security telemetry extraction and narrative-vs-CSV discrepancy detection, guided turn-by-turn SME self-assessment interviews, objective rating calibration with Fragile Heroics / Paper Compliance detection, 5-Dimension diagnostics, configurable weighting presets, named baselines & comparisons, quantitative risk-reduction & SOC efficiency simulations (with what-if assumptions), lockstep Word `.docx` / 16:9 PowerPoint `.pptx` / bidirectional Excel `.xlsx` deliverables, portfolio backlog integration (`c2m2_assessment`, `nist_csf_assessment`), committed illustrative example deliverables (`GridCore Energy Systems`, `Northstar Financial Group`), multi-asset ETL test fixtures, and Neuro-SAN CLI test scripts.
  * **Maturity trend**: overall scores captured in `maturity_history` appear as a trend chart and table in the report and as a deck slide.
  * **Workbook round trip**: findings, recommendations, roadmap, stakeholder interviews, dimension targets and every KPI can be edited in the workbook and imported again. Importing an unedited workbook changes nothing.
  * **Scope in plain words**: an update can exclude or keep named domains, functions, objectives or categories. Names that match nothing, or more than one area, are reported instead of guessed.
  * **Import checks**: merges report missing chunks (`chunk_coverage_warning`), files that did not fit (`files_not_fully_read`) and exports that disagree, and renumber clashing finding and recommendation IDs with their links intact.
* **Assessment baselines (FinOps and ITSM maturity)**: save a named copy of an assessment and compare the current one with it: overall score, domain ratings, scored items, KPIs and recommendations, with caveats where the two are not comparable. Available on both ProcessEngineering ports and as three MCP tools.
* **What-if simulation assumptions**: the FinOps and ITSM maturity simulations accept overrides for their target percentages and report the assumptions used.
* **WebClient assessment overview**: export recommendations as CSV, and compare with a previously downloaded assessment JSON.
* **NS version update**; neurosan version updated 
* **FinOps report evidence**: the report splits the savings range into quantified and unscoped amounts, marks ratings taken from a wider domain (and Run ratings among them with weak evidence), and traces each finding to a recommendation, phase, owner and measure. `validate_finops_consistency` returns the same checks as `quality_checks`, including early organization-wide rollouts and commitment purchases with no baseline or exposure check, plus a warning when the roadmap buys commitments before rightsizing. The author and reviewer prompts on both ports follow them.

### Changed
* **FinOps report layout and wording**: margins are 1", the footer has page numbers, short tables are not split across pages, a subsection starts a new page when it would otherwise spill over, the 6-panel dashboard and domain cards mark ratings taken from a wider domain, and benchmarks are labelled illustrative. Stock phrases, unsourced figures and generic benefits are gone.
* **FinOps savings presentation**: the savings waterfall no longer projects a reduced end-state spend. It shows gross savings per recommendation apart from the unscoped remainder, in the report, deck and workbook. The overall score is marked provisional while any capability carries a wider domain's rating.
* **FinOps sample backlog and schedule** follow the report's roadmap: pilots, first waves, then full deployment, with reservations bought only after the baseline and exposure checks.
* **Contents pages** in every Word report show page numbers as soon as the file opens. They are estimates until Word updates the table. The ITSM maturity report, which had no contents page, now has one and numbered pages.
* **ITSM maturity report follows the FinOps report**: same cover, margins, footer, section order, page starts, six-panel dashboard and domain cards. Each practice has its own section, wide tables are now four readable columns, and findings trace to a recommendation, phase, owner and measure. Benefits are shown per recommendation with no projected end-state spend, practices that only carry their service area's rating are marked and make the overall score provisional, and data no section covers goes to an appendix instead of being dropped.
* **ITSM deck and workbook match the report**: both use the report's dashboard and its benefit-by-recommendation chart. The old waterfall, with its projected end-state spend and fixed savings split, is gone. The estimate is labelled unvalidated, benchmarks are labelled illustrative, the deck shows recommendation owners, and scores built on inherited ratings are marked provisional. In-chat savings charts follow the same rule, and the example chat images are redrawn from the sample assessment.

### Fixed
* **FinOps, ITSM, C2M2 and NIST CSF 2.0 assessments now protect a client's data alike** (both ports and MCP):
  * **Another organization**: importing its workbook (all four) or starting its guided interview (FinOps and ITSM) no longer inherits the saved client's recommendations and findings. The saved assessment is kept as a baseline.
  * **Restore** (FinOps and ITSM): a saved assessment is copied from its file. The agent no longer types it again, which could lose ratings.
  * **Guided interview** (FinOps and ITSM): "Not known" and "N/A" are no longer saved as answers, "full framework" covers everything, an unknown scope name is reported instead of ending the interview, and an answer about one area no longer narrows the scope.
  * **Updates** (FinOps and ITSM): a field that nothing reads, or an unknown weighting preset, is refused instead of reported as saved, and presets are accepted under their usual names. An invalid ITSM assessment is refused with its problems instead of crashing, and an ITSM workbook that could not be saved is reported as an error.
  * **Ready-made tables and charts** (FinOps and ITSM): suggested ratings and baseline comparisons return them, so agents no longer type the scores.
  * **Workbook options** (FinOps and ITSM): Neuro SAN and MCP callers can import a workbook as a new assessment (`seed_from_baseline=false`), and the MCP ITSM export can leave areas out, as the shared code already allowed.
* **Report generation**: ITSM, C2M2 and NIST CSF 2.0 reports reuse the charts drawn for the workbook and deck. ITSM charts no longer share a temporary folder between processes, which could make a report fail, and temporary chart folders are deleted.
* **Web client**: the ITSM gauge shows the model's five levels. A score of 2.43 (Developing) was drawn in the Defined band.
* **C2M2 and NIST CSF 2.0 decks**: each slide names its section above the title, as in the FinOps and ITSM decks.
* **C2M2 and NIST CSF 2.0 live run fixes** (both ports):
  * Guided interview: an answer about another open topic is recorded there, a sentence is no longer saved as the organization's name, an unknown scope waits for the user (`SCOPE_NOT_RECOGNIZED`), and notes marked not known or N/A no longer affect the suggested rating. An interview answered only in words can be finalized: the answers are quoted in the report as unrated observations.
  * A finding without a severity is no longer listed as a High risk.
  * Filtering uncovered areas keeps a function or domain whose categories or objectives are rated.
  * Updates: scores written in plain words are applied, an unknown practice or subcategory ID returns an error, and results name the rating each item ended up with.
  * Imports: an annual security budget stated only in a report's text now reaches the simulation.
  * Backlogs trace to answered practices and subcategories and keep the assessment's currency. The project plan export reports its own start and finish dates.
  * Guided interview, second live run: an answer sent as another `start` is recorded instead of dropped, "Not known" and "N/A" are recognized from the words and go to the area they name, and finalizing with nothing to rate says so and gives the next question instead of a warm-up.
  * The completeness check counts a domain whose categories or objectives are rated, and always reads the whole saved assessment.
  * An unknown practice or subcategory ID is refused with the valid IDs next to it, and the agents carry the official category and objective names.
  * Backlogs resolve official category and objective IDs that the assessment did not rate. Project plans add a sign-off milestone to each phase when the epics of a C2M2 or NIST CSF backlog are phases (or with `include_phase_gates`, now also in Neuro SAN), and state their milestones and holidays.
  * Saved baselines show their organization.
  * Structured updates, third live run: setting one rating by its path (such as `category_assessments.PR.AT.current_score`) replaced the whole list and deleted every other rating. It now changes only that rating. A weighting preset is accepted under its common names, and a field name that nothing reads returns an error instead of a success.
  * A typed score that practice or subcategory responses override returns `NOT_APPLIED` with the rating that stands.
  * Practice or subcategory responses sent with no interview in progress are saved as an update and return the new rating.
  * A KPI captured in only one of its two places counts as covering its domain, so a scope filter no longer drops that domain.
  * Fourth live run: scores are recognized in more wordings and row shapes, and an update with no recognizable value returns `NOT_APPLIED` instead of a success. Each update and its outcome is logged.
  * The suggested rating of a saved assessment no longer depends on how an agent words its notes.
  * Guided interview: each question comes as ready-to-show text with the subcategories' own wording, a finished interview says that nothing is left to ask, and the completeness check stays within the interview's scope. An interview for another organization starts empty and keeps the saved assessment as a baseline.
  * The creation pipeline (Neuro SAN) reports the saved ratings with their official names and leaves unrated areas out of charts.
  * Remediation backlogs drop UK bank holidays that nothing in the backlog calls for.
  * Fifth live run: a new assessment no longer saves a score for an area the client only asked to cover and said nothing about.
  * Guided interview: answers that name subcategories or practices go to the question about them, so the question that was asked stays open. Areas that already have imported ratings are not asked about again, and completeness follows the interview's own scope.
  * Ready-made chart blocks and a self-rating comparison table, so agents do not retype scores or show unrated areas as 0.
  * Imported strengths that telemetry contradicts carry the observed value.
  * Field names sent with quotation marks are understood.
  * First live C2M2 run: a folder import reads telemetry and workbooks from the folder itself, so claimed values can no longer be saved as fact when an agent passes the telemetry on in another shape.
  * A percentage answer takes the number with the percent sign ("within 14 days about 60% of the time" is 60%, not 14%).
  * Unrated objectives and categories no longer inherit a domain level that is only the average of the rated ones, which raised domain and overall scores.
  * Second live C2M2 run: a rating suggested from an interview is saved with its own score, so the reply, saved file and report agree (0.33 was saved as 0.00).
  * An interview answer about one measure is no longer saved as the other measure in the same question (patching as asset inventory).
  * An import no longer files firewall log forwarding as EDR/SIEM coverage, or a management self-rating as a strength.
  * Update and report results include the ratings table, chart blocks and names of the files written.
  * `domain_ratings_table` gives agents every domain's score and level ready to show. Review findings sent without a channel reach the right mailbox.
* **Project plan milestones** (every backlog): a milestone with no dependency of its own, or alone in a feature, was scheduled on day one and pulled its phase's start date back. It now falls at the end of the work before it.
* **Project plans**: a milestone without a dependency falls at the end of its phase or week instead of on day one, which also stretched its phase over the whole plan.
* **Neuro SAN model calls**: a Gemini request that gets no reply is given up after 420 seconds and retried, instead of freezing the run. Set `MODEL_TIMEOUT_SECONDS` to change it.
* **Project plan export**: the result states the scheduled hours, says when tasks were shortened to fit the target, and says when a re-export changed nothing.
* **Portfolio backlog**: a title sent under another field name, or a missing epic or feature size, no longer costs a full rewrite. Project plan tasks name their source IDs, and plan reviewers see rates, availability and milestones.
* **Assessment backlogs**: each role is at least as available as its busiest story needs, so the plan no longer shows a one-person team that is overbooked.
* **Review loops**: an approved document no longer goes through another revision when the model wraps the approval condition.
* **CI**: the Neuro SAN network check starts one process instead of one per network, which failed now and then with "Bad address", and now covers the FinOps, ITSM maturity, C2M2 and NIST CSF networks too.
* **ITSM executive Q&A** credited a fixed share of savings to self-service and knowledge work whatever the assessment said. It now names the recommendations with the largest captured benefits.
* **Assessment updates overwriting assessor ratings**: updates and guided-interview answers recalculated every domain rating. They now re-rate only domains whose scored answers changed, and a rating stated in the update is kept. Imports still rate every domain.
* **Assessment updates from free text**: "from 60% to 75%" stored the old value, "$18.5M" was stored as "$18", and lookalike words (e.g. "unallocated", "CPU utilization") were recorded as a different metric.
* **ITSM updates deleting a domain**: "drop change failure rate to 8%" was read as a request to remove Change Management from scope.
* **FinOps recommendations for controls already running**: anomaly detection, carbon reporting and similar were recommended even when the assessment recorded them as active.
* **FinOps import links**: recommendations kept their old finding ID after findings were renumbered, so they could point at the wrong finding.
* **FinOps report footer** ran the theme's "Confidential" into the report's own notice.
* **FinOps scope exclusions** removed every capability that had no domain set.
* **Duplicate recommendation and finding IDs** after earlier records had been deleted.
* **ITSM ticket CSV import** used only the first 250 KB of an export, and misread files with a byte order mark.
* **ITSM savings ranges** could show the same value for both ends; the simulation now also says when its ticket cost is a default.
* **WebClient ITSM heatmap** left out practices after the 18th, and did not appear at all for practices scored through the five dimensions.

---

## [1.4.0] - 2026-11-15
### Added
* **`process_interface` Compliance Chokepoint**: Introduced `shared/process_interface`, a new package mirroring `shared/process_toolkit`'s module layout 1:1 that both the Neuro-San and GCP/ADK ProcessEngineering ports now import exclusively — neither port's production code (`coded_tools/`, `process_agents/`) references `process_toolkit` directly anymore. Each switchable call resolves per-request, via `PROCESS_TOOLKIT_MODE`/`PROCESS_TOOLKIT_MCP_URL`/`PROCESS_TOOLKIT_MCP_TIMEOUT` environment variables, to either in-process execution or a real call to the `ProcessToolkitServer` MCP server. Session-local control state (`run_lock`, `loop_control`, `session_purge`, `paths`, `filenames`) always stays local regardless of mode.
* **Expanded `ProcessToolkitServer` MCP tool catalog**: Added 13 new tools (drawio load/reset, cloud architecture simulation/attack-simulation/FinOps estimation, IaC save, master/subprocess JSON load/save, and the full feedback-channel set) so the MCP server now has full parity with the local toolkit, not just document generation.
* **Compliance guard tests**: Added regex-based tests to both ports' own suites asserting no direct `process_toolkit` import lines exist outside test fixtures.
* **`gcp_processengineering_tests` CI job**: GCP/ADK's ProcessEngineering sample previously had no dedicated pytest job in CI at all; its full suite now runs on every push alongside the existing Neuro-San and MCP server jobs.
* **Structural validation for six TOGAF document sections** (`business_architecture`, `data_architecture`, `application_architecture`, `technology_architecture`, `opportunities_and_solutions`, `migration_planning`, `architecture_compliance_assessment`) that `validate_togaf_json` previously left entirely unchecked.

### Fixed
* **TOGAF document generation crash**: `_togaf_has_real_definition_content` raised `AttributeError: 'int' object has no attribute 'get'` when agent-generated content placed a non-object entry (e.g. a bare integer) in a definition-list field such as `business_architecture.capabilities` — a case `(value or {})` guarded against falsy values but not truthy non-dicts. Replaced with a proper type-checking helper across all 14 affected call sites.
* **MCP server `persist_json` validation asymmetry**: the requirements/proposal_response/test_specification domains were validated more strictly over MCP than in local mode, which could silently reject data local mode would accept. All three now use their native, zero-validation `save_*` contract, matching local mode exactly.
* **Missing `shared/process_interface` in Docker images**: all four affected Dockerfiles (GCP's standard and Ollama variants, Neuro-San's standard and Ollama variants) were missing the `COPY` step for the new package, which would have broken every container build.
* **Case-sensitivity bug in GCP's own test suite**: `test_doc_creation_agent_schema_pinning.py` asserted a capitalized generated diagram filename (`Checkout_Service_flow.png`) against code that always lowercases it (`checkout_service_flow.png`) before sanitizing. This passed unnoticed on case-insensitive filesystems (macOS/APFS) but failed deterministically the first time it ran against the new `gcp_processengineering_tests` CI job on Linux.
* **Neuro-San router domain-disambiguation bug**: documented and reinforced the `Process_Architect_Orchestrator`'s Rule 10 after a live run showed a what-if question with no domain-identifying word being silently routed to whichever artifact set the immediately preceding turn concerned, instead of asking for clarification when two active artifact sets (a design document and a TOGAF artifact set) both matched.

---

## [1.3.0] - 2026-01-12
### Added
* **Gemini 3 Flash Support**: Integrated `gemini-3-flash` as the default inference engine for optimized cost and latency in Root Agents.
* **Interactions API**: Migrated core orchestration to the new Interactions API for enhanced state management and long-running background tasks.
* **Deep Research Template**: Added a sample agent implementation leveraging the Gemini Deep Research capabilities via the A2A protocol.

### Fixed
* Resolved race conditions in parallel sub-agent execution during complex tool-calling sequences.

---

## [1.2.0] - 2025-12-05
### Added
* **Model Context Protocol (MCP)**: Added `MCPToolset` support, allowing agents to connect directly to external data sources using the standardized MCP schema.
* **Cost-Aware Routing**: New logic in `RouterAgent` to dynamically switch between Flash and Pro models based on task complexity.
* **Telemetry Dashboard**: Enhanced local development UI to track token consumption and agent reasoning steps in real-time.

### Changed
* **Code Execution**: Updated to the `BuiltInCodeExecutor` package for improved security sandboxing in Python-based tools.

---

## [1.1.0] - 2025-10-20
### Added
* **BCS Presentation Demo**: Included finalized assets and documentation for the "GenAI & Custom Assistants" session at the BCS (The Chartered Institute for IT).
* **A2A Protocol v0.2**: Implemented the latest Agent-to-Agent communication standards for multi-agent handoffs.
* **Vector Search Integration**: Pre-configured `SearchAgent` template for Vertex AI Vector Search.

### Fixed
* Fixed authentication persistence issues when deploying to Google Cloud Run.

---

## [1.0.0] - 2025-05-25
### Added
* **Initial Production Release**: Stable implementation following the Google Agent Development Kit (ADK) v1.0.0 specification.
* **Core Orchestration Patterns**: Support for Sequential, Parallel, and Loop workflow architectures.
* **Architectural Guidance**: Comprehensive documentation for UK-based cloud architects on "Agentic Service Computing."

---

## [0.5.0] - 2025-02-15
### Added
* **Early Access ADK**: Initial experiments with the Google ADK beta framework.
* **Basic Tooling**: Prototype implementations for function calling (Weather, Currency, and Search).
