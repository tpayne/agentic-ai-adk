# FinOps Governance & Stakeholder Interview Notes

- **Operating Model**: Informal decentralized working group; no chartered FinOps Center of Excellence (Crawl).
- **Stakeholder Cohort Divergence**:
  - Finance rated Budgeting & Forecasting higher (Process 2/4, Metrics 2/4) based on monthly invoice reconciliation.
  - Engineering rated Budgeting & Forecasting lower (Process 1/4, Metrics 0/4) due to lack of sprint-level cost visibility.
- **Policy Guardrails**: No CI/CD tag validation or pre-merge Terraform cost checks (`Infracost` not deployed).
- **Priority Recommendations Discussed**:
  1. Enforce mandatory `CostCenter`, `Owner`, and `Environment` tags via AWS SCP / GCP Org Policy and Terraform CI checks.
  2. Expand AWS Savings Plans and introduce 1-year GCP Committed Use Discounts (CUDs) to raise actual commitment coverage from 44% to 75%.
  3. Deploy automated off-hours non-production scheduling and purge unattached block storage volumes older than 14 days.
  4. Replace NAT Gateway traffic to S3/DynamoDB with VPC Gateway Endpoints to reduce network transfer costs.
