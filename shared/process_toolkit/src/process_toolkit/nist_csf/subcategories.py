"""The 106 subcategories of NIST CSF 2.0, for a subcategory-by-subcategory self-evaluation.

IDs (GV.OC-01) are those of NIST CSWP 29 (February 2024, Appendix A). They have gaps, such as no
ID.AM-06, because NIST retired some CSF 1.1 numbers. The wording is this utility's own short summary:
use NIST's text when a response depends on the exact wording.
"""

from __future__ import annotations

from typing import Dict, Tuple

from process_toolkit.cyber_maturity.spec import SubPracticeSpec

# One line per subcategory, in NIST's order: its number, then the summary.
_SUBCATEGORIES: Dict[str, str] = {
    "GV.OC": """
        01 Cyber risk decisions take the organization's mission into account
        02 Stakeholders inside and outside, and what they expect on cyber risk, are known
        03 Legal, regulatory and contract duties on security and privacy are known and managed
        04 What outside stakeholders rely on the organization for is known and shared
        05 What the organization itself relies on is known and shared
    """,
    "GV.RM": """
        01 Stakeholders have agreed the risk management objectives
        02 Risk appetite and tolerance are written down, shared and kept current
        03 Cyber risk is part of enterprise risk management
        04 Direction is set on which risk responses are acceptable
        05 Cyber risks, including supplier risks, have clear reporting lines
        06 One standard method is used to calculate, record and rank cyber risks
        07 Positive risks (opportunities) are part of cyber risk discussions
    """,
    "GV.RR": """
        01 Leaders answer for cyber risk and promote a risk-aware, improving culture
        02 Cyber risk roles and authorities are set, understood and enforced
        03 Funding, people and tools match the risk strategy and responsibilities
        04 HR practices, such as hiring and leaving, cover cybersecurity
    """,
    "GV.PO": """
        01 A cyber risk policy fits the organization's context and is shared and enforced
        02 The policy is reviewed and updated as requirements, threats and technology change
    """,
    "GV.OV": """
        01 Results of the risk strategy are reviewed and used to adjust direction
        02 The strategy is checked for coverage of requirements and risks, then adjusted
        03 Cyber risk management performance is measured and reviewed
    """,
    "GV.SC": """
        01 Stakeholders have agreed a supply chain risk program with strategy and policies
        02 Security roles of suppliers, customers and partners are set and coordinated
        03 Supply chain risk is part of cyber and enterprise risk management
        04 Suppliers are listed and ranked by criticality
        05 Security requirements are ranked and written into supplier contracts
        06 Due diligence is done before a supplier relationship starts
        07 Supplier risks are recorded, ranked, handled and watched during the relationship
        08 Key suppliers take part in incident planning, response and recovery
        09 Supply chain security is monitored across the product and service life cycle
        10 Plans cover what happens after a supplier agreement ends
    """,
    "ID.AM": """
        01 Hardware inventory is kept up to date
        02 Software, service and system inventory is kept up to date
        03 Approved network communication and data flows are mapped
        04 Services provided by suppliers are inventoried
        05 Assets are ranked by classification, criticality and mission impact
        07 Designated data types are inventoried with their metadata
        08 Assets and data are managed from acquisition to disposal
    """,
    "ID.RA": """
        01 Asset vulnerabilities are found, confirmed and recorded
        02 Threat intelligence comes in from sharing groups and other sources
        03 Internal and external threats are recorded
        04 Likelihood and impact of threats using vulnerabilities are recorded
        05 Threat, vulnerability, likelihood and impact data set the priority of responses
        06 Risk responses are chosen, planned, tracked and shared
        07 Changes and exceptions are assessed for risk, recorded and tracked
        08 Vulnerability reports from others have a process for intake and response
        09 Hardware and software are checked as genuine and intact before use
        10 Critical suppliers are assessed before purchase
    """,
    "ID.IM": """
        01 Evaluations lead to identified improvements
        02 Tests and exercises, including with suppliers, lead to identified improvements
        03 Day-to-day operations lead to identified improvements
        04 Incident response and related plans are maintained and improved
    """,
    "PR.AA": """
        01 Identities and credentials of users, services and hardware are managed
        02 Identities are proofed and tied to credentials to suit the interaction
        03 Users, services and hardware are authenticated
        04 Identity assertions are protected, passed on and verified
        05 Access follows a policy, with least privilege, separation of duties and reviews
        06 Physical access is managed, monitored and enforced in line with risk
    """,
    "PR.AT": """
        01 All staff get security awareness and training for general tasks
        02 People in specialized roles get training for their own security tasks
    """,
    "PR.DS": """
        01 Stored data is protected
        02 Data moving across networks is protected
        10 Data being processed is protected
        11 Backups are made, protected, maintained and tested
    """,
    "PR.PS": """
        01 Configuration management is in place and applied
        02 Software is maintained, replaced and removed in line with risk
        03 Hardware is maintained, replaced and removed in line with risk
        04 Logs are produced and available for monitoring
        05 Unauthorized software cannot be installed or run
        06 Secure development is built in and monitored through the software life cycle
    """,
    "PR.IR": """
        01 Networks and environments are protected from unauthorized access
        02 Technology is protected from environmental threats
        03 Resilience mechanisms work in normal and adverse conditions
        04 Capacity is enough to keep services available
    """,
    "DE.CM": """
        01 Networks and network services are monitored for adverse events
        02 The physical environment is monitored for adverse events
        03 Staff activity and technology use are monitored for adverse events
        06 External service providers are monitored for adverse events
        09 Hardware, software, runtimes and their data are monitored for adverse events
    """,
    "DE.AE": """
        02 Suspicious events are analyzed to understand the activity behind them
        03 Information from several sources is correlated
        04 The likely impact and scope of events are understood
        06 Event information reaches authorized staff and tools
        07 Threat intelligence and context feed the analysis
        08 Events that meet set criteria are declared incidents
    """,
    "RS.MA": """
        01 The response plan is run with relevant third parties once an incident is declared
        02 Incident reports are triaged and confirmed
        03 Incidents are categorized and ranked
        04 Incidents are escalated when needed
        05 Set criteria decide when recovery starts
    """,
    "RS.AN": """
        03 Analysis establishes what happened and the root cause
        06 Investigation actions are recorded, and the records are kept intact
        07 Incident data is collected with its integrity and origin preserved
        08 The size of an incident is estimated and confirmed
    """,
    "RS.CO": """
        02 Internal and external stakeholders are told about incidents
        03 Information is shared with the agreed internal and external parties
    """,
    "RS.MI": """
        01 Incidents are contained
        02 Incidents are eradicated
    """,
    "RC.RP": """
        01 The recovery part of the response plan runs once it is triggered
        02 Recovery actions are chosen, scoped, ranked and carried out
        03 Backups and other restore sources are checked before use
        04 Critical functions and cyber risk shape normal operations after an incident
        05 Restored assets are checked, and normal operation is confirmed
        06 Recovery is closed against set criteria, with documentation finished
    """,
    "RC.CO": """
        03 Recovery progress is shared with the agreed stakeholders
        04 Public updates use approved methods and messages
    """,
}


def build_nist_csf_subcategories(category_ids: Tuple[str, ...]) -> Tuple[SubPracticeSpec, ...]:
    """Every subcategory, in the order of the categories given."""
    return tuple(
        SubPracticeSpec(id=f"{category}-{line.split()[0]}", item_id=category, level=0, summary=line.strip().split(None, 1)[1])
        for category in category_ids
        for line in _SUBCATEGORIES[category].strip().splitlines()
    )
