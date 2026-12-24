# Third-Party Notices, Licensing & Trademark Disclaimers

This repository (`agentic-ai-adk`) is an independent, open-source project released under the **MIT License** (see [LICENSE](LICENSE)). The notices below document third-party creative works, open standards, trademarks, and open-source software dependencies referenced or used by samples in this repository.

---

## 1. Creative Commons Attribution 4.0 (CC BY 4.0) — FinOps Foundation

The FinOps assessment schemas, questionnaire workbooks, visual maturity charts, Word report sections, and PowerPoint slide decks adapt framework taxonomy, domain/capability structures, maturity concepts, 5-Lens diagnostic models, adoption playbook concepts, and FOCUS cost-normalization references from the **FinOps Foundation** (<https://www.finops.org/>), made available under the **Creative Commons Attribution 4.0 International License (CC BY 4.0)** (<https://creativecommons.org/licenses/by/4.0/>).

- **Source works referenced / adapted**:
  - FinOps Foundation Framework (Domains, Capabilities, and Crawl/Walk/Run Maturity Model)
  - FinOps Foundation 5-Lens Assessment Model (Knowledge, Process, Metrics, Adoption, Automation)
  - FinOps Foundation Public Sector & Regulated Enterprise Playbook concepts
  - FinOps Open Cost & Usage Specification (FOCUS)
- **Changes made**: Content has been adapted into original JSON schemas, configurable percentage-weighting workbooks, automated chart renderers, and executive report/deck generators in `shared/process_toolkit`.
- **Non-endorsement**: This project and its generated reports, spreadsheets, and slide decks are independent open-source outputs. They are **not affiliated with, endorsed by, sponsored by, or certified by the FinOps Foundation or The Linux Foundation**.

---

## 1b. U.S. Government Public-Domain Cybersecurity Frameworks — C2M2 v2.1 & NIST CSF 2.0

The cybersecurity maturity assessment schemas, questionnaire workbooks, visual maturity charts, Word report sections, and PowerPoint slide decks structure assessments around two publicly published U.S. Government cybersecurity frameworks:

- **Cybersecurity Capability Maturity Model (C2M2) Version 2.1**: Developed by the **U.S. Department of Energy (DOE) Office of Cybersecurity, Energy Security, and Emergency Response (CESER)** in partnership with **Carnegie Mellon University Software Engineering Institute (CMU SEI)** (10 Domains, 23 Practice Objectives, Maturity Indicator Levels MIL0–MIL3).
- **NIST Cybersecurity Framework (CSF) 2.0 (NIST CSWP 29, February 2024)**: Published by the **National Institute of Standards and Technology (NIST)**, U.S. Department of Commerce (6 Core Functions: Govern, Identify, Protect, Detect, Respond, Recover; 22 Categories `GV.OC`–`RC.CO`; Implementation Tiers 1–4).
- **Non-endorsement**: This project and its generated reports, spreadsheets, and slide decks are independent MIT-licensed open-source outputs. They are **not affiliated with, endorsed by, sponsored by, or certified by the U.S. Department of Energy, CESER, CMU SEI, NIST, or the U.S. Department of Commerce**.

---

## 2. Third-Party Trademarks & Non-Affiliation

All third-party product names, framework names, logos, and registered trademarks referenced across this repository remain the property of their respective owners. Use of these names is strictly descriptive and nominative and does **not** imply affiliation, sponsorship, endorsement, or certification:

- **`TOGAF`®** is a registered trademark of **The Open Group**. Enterprise Architecture workflows in this repository use original schemas loosely aligned with general Architecture Development Method (ADM) Phase A–G concepts; they do not bundle, reproduce, or distribute official Open Group specifications or templates and are not affiliated with, endorsed by, or certified by The Open Group.
- **`ITIL`®** is a registered trademark of **PeopleCert / AXELOS Limited**. Both the operational IT Service Management (ITSM) process authoring workflows (`itsm`) and the Vendor-Neutral Enterprise ITSM Maturity Assessment workflows (`itsm_maturity`) in this repository implement independent, general service-management practices and maturity rubrics; they do not reproduce official PeopleCert/AXELOS publications, templates, or certification schemes and are **not affiliated with, endorsed by, sponsored by, or certified by PeopleCert or AXELOS Limited**.
- **`SAFe`®** and **Scaled Agile Framework®** are registered trademarks of **Scaled Agile, Inc.** Portfolio backlog and scaled-agile example workflows are independent utilities not affiliated with or endorsed by Scaled Agile, Inc.
- **`FinOps`®**, **`FinOps Foundation`®**, and **`FOCP`®** are trademarks of **The Linux Foundation / FinOps Foundation**.
- **`ISO`®** and **`ISO/IEC`** are registered trademarks of the **International Organization for Standardization**. References to ISO/IEC standards (e.g., ISO/IEC 20000-1, ISO/IEC/IEEE 42010, ISO/IEC/IEEE 29148, ISO/IEC 25010, ISO/IEC 27001) describe structural inspiration only and do not constitute compliance certification.
- **`Yahoo Finance`®** is a trademark of **Yahoo Inc.** Finance samples using `yfinance` are independent educational demos subject to Yahoo's Terms of Service and do not constitute financial or investment advice.
- **Cloud, AI, ITSM, and Tooling Marks**: Google Cloud, Google ADK, Gemini, AWS, Microsoft Azure, Microsoft Word / PowerPoint / Excel / Project / Visio / Teams / SharePoint, Anthropic Claude, Cognizant neuro-san, draw.io / diagrams.net, Terraform, Pulumi, Kubecost / OpenCost, Kubernetes® (CNCF), GitHub / GitHub Actions, GitLab, Azure DevOps, Jenkins, Slack, PagerDuty, ServiceNow / CSDM, Atlassian / Jira Service Management / Confluence, BMC, Freshservice, Ivanti, and **KCS®** (registered service mark of the Consortium for Service Innovation) are trademarks or service marks of their respective owners.

---

## 3. Open-Source Software Dependency Policy

All Python packages declared by `shared/process_toolkit`, `shared/process_interface`, `samples/GCP/ProcessEngineering`, `samples/Neurosan/ProcessEngineering`, and `samples/MCP/ProcessToolkitServer` use permissive OSI-approved licenses (**MIT**, **BSD-2-Clause / BSD-3-Clause**, **Apache-2.0**, **PSF**, **ISC**). Copyleft (`GPL` / `AGPL` / `LGPL`) packages are intentionally avoided in default dependency manifests (for example, Outlook `.msg` ingestion uses BSD-licensed `olefile` rather than GPL-licensed `extract-msg`).

Users building custom deployments or Docker images should still review transitive dependency licenses (including optional system packages such as Tesseract OCR, Apache-2.0) against their own organizational policies.

---

## 4. Illustrative Examples & Test Data

All example organizations, individual persona names (such as `Claire Henderson`), RFPs, architectures, financials, and sample documents under `examples/` (such as `Acme HyperScale Cloud Corp`, `Meridian Global Services Ltd`, `Apex ServiceDesk Global`, `Apex Global IT Ops`, `Harborview Health Systems`, `GridCore Energy Systems`, `Northstar Financial Group`, `Sinister Corp`, `MetroLink Regional Transit Authority`, and `Harborlight Digital`) are fictional, illustrative fixtures created solely to demonstrate and test the tooling.
