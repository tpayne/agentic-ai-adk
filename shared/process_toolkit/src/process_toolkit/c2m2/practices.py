"""The 356 practices of C2M2 v2.1, for a practice-by-practice self-evaluation.

IDs (ASSET-1a) and Maturity Indicator Levels are those of the U.S. DOE C2M2 v2.1 document (June
2022, section 6). The wording is this utility's own short summary: use DOE's text when a response
depends on the exact wording.
"""

from __future__ import annotations

from typing import Dict, Tuple

from process_toolkit.cyber_maturity.spec import SubPracticeSpec

# One line per practice, in DOE's order: the MIL, then the summary. Letters follow from the order.
_PRACTICES: Dict[str, str] = {
    "ASSET-1": """
        1 Key IT and OT assets are listed, even if informally
        2 The inventory also covers assets an attacker could use to reach a goal
        2 Assets are ranked by set criteria, including how much operations depend on them
        2 The ranking takes into account how useful an asset would be to an attacker
        2 Records hold security-relevant details such as owner, location, OS and firmware
        3 Every IT and OT asset in scope is in the inventory
        3 The inventory is refreshed on a schedule and after events such as system changes
        3 Data is wiped or destroyed before IT and OT assets are reused or retired
    """,
    "ASSET-2": """
        1 Key information assets, such as set points and customer data, are listed, even if informally
        2 The inventory also covers information an attacker could use to reach a goal
        2 Information assets are categorized by set criteria, including operational importance
        2 The categories take into account how useful the information would be to an attacker
        2 Records hold security-relevant details such as owner, storage location and backups
        3 Every information asset in scope is in the inventory
        3 The inventory is refreshed on a schedule and after events such as system changes
        3 Information is sanitized or destroyed at end of life in line with its sensitivity
    """,
    "ASSET-3": """
        1 Configuration baselines exist, even if informal
        2 Assets are deployed and restored from the baselines
        2 Baselines include the requirements set by the cybersecurity architecture
        2 Baselines are reviewed on a schedule and after system or architecture changes
        3 Configurations are checked against the baselines for as long as assets are in use
    """,
    "ASSET-4": """
        1 Asset changes are assessed and approved first, even if informally
        1 Asset changes are recorded, even if informally
        2 What must be recorded for a change is defined and kept up to date
        2 Changes to higher priority assets are tested before release
        2 Changes and updates are carried out securely
        2 Changes to important assets can be rolled back
        2 Change management covers assets from purchase to retirement
        3 Changes to higher priority assets are tested for their security impact before release
        3 Change logs show which changes affect an asset's security requirements
    """,
    "THREAT-1": """
        1 Sources for learning about vulnerabilities are known, even if informally
        1 Vulnerability information is collected and interpreted, even if informally
        1 Vulnerability assessments are carried out, even if informally
        1 Relevant vulnerabilities are mitigated, even if informally
        2 The sources being monitored cover the higher priority assets
        2 Vulnerability assessments run on a schedule and after set triggers
        2 Vulnerabilities are analyzed, ranked and handled in that order
        2 The effect on operations is checked before patches or mitigations go live
        2 Vulnerability findings are shared with the agreed stakeholders
        3 The sources being monitored cover every IT and OT asset in scope
        3 Assessments are done by people independent of day-to-day operations
        3 Fixes are reviewed to confirm that they worked
        3 Outsiders can report possible vulnerabilities, and the reports are acted on
    """,
    "THREAT-2": """
        1 Internal and external threat information sources are known, even if informally
        1 Threat information is collected and interpreted, even if informally
        1 What attackers would want to achieve here is identified, even if informally
        1 Relevant threats are dealt with, even if informally
        2 A threat profile describes likely actors, motives, capabilities, targets and goals
        2 Sources covering the whole threat profile are ranked and monitored
        2 Threats are analyzed, ranked and handled in that order
        2 Threat information is exchanged with stakeholders such as peers, vendors and ISACs
        3 The threat profile is updated on a schedule and after set triggers
        3 Threat activities use, and can trigger, the predefined states of operation
        3 Threat information is sent and received securely in near real time
    """,
    "RISK-1": """
        1 A cyber risk strategy exists, even if informal
        2 The strategy is maintained and fits the security program strategy and enterprise architecture
        2 A cyber risk program puts the strategy into practice
        2 Risk information reaches the stakeholders who need it
        2 The cyber risk program has working governance
        2 Senior management visibly sponsors the cyber risk program
        3 The program supports the organization's mission and objectives
        3 The program is coordinated with enterprise risk management
    """,
    "RISK-2": """
        1 Cyber risks are identified, even if informally
        2 Risks are identified with a defined method
        2 The relevant operations and business teams help to identify risks
        2 Risks are grouped into categories such as ransomware or loss of OT control
        2 Risks and categories are kept in a risk register or similar record
        2 Every risk and category has an owner
        2 Risks are identified on a schedule and after set triggers
        3 Risk identification uses the asset inventory and its priorities
        3 Vulnerability information feeds into new and existing risks
        3 Threat information feeds into new and existing risks
        3 Third-party information feeds into new and existing risks
        3 Architecture gaps feed into new and existing risks
        3 Risks to and from critical infrastructure and interdependent organizations are considered
    """,
    "RISK-3": """
        1 Risks are ranked by estimated impact, even if informally
        2 Risks are ranked by defined criteria such as impact, likelihood and tolerance
        2 The impact of higher priority risks is estimated with a defined method
        2 Higher priority risks are analyzed with defined methods, including likelihood and susceptibility
        2 The relevant operations and business teams help to analyze higher priority risks
        2 Risks that no longer need tracking are removed from the register
        3 Risk analyses are updated on a schedule and after set triggers
    """,
    "RISK-4": """
        1 Risks are mitigated, accepted, avoided or transferred, even if informally
        2 Responses are chosen and carried out with a defined method, based on the analysis
        3 Controls are evaluated for sound design and working operation
        3 Leaders review impact analyses and control results together against risk tolerance
        3 Leaders periodically check that earlier risk responses still fit
    """,
    "ACCESS-1": """
        1 People, services and devices that need access are given identities, even if informally
        1 Credentials are issued to those who need access, even if informally
        1 Identities are removed when no longer needed, even if informally
        2 Password strength and reuse rules are set and enforced
        2 Identity repositories are reviewed on a schedule and after set triggers
        2 Unneeded identities are removed within a set time
        2 Privileged credentials are used only where a process requires them
        2 Higher risk access needs stronger, multifactor or single-use credentials
        3 Multifactor authentication covers all access where feasible
        3 Inactive identities are disabled after a set period where feasible
    """,
    "ACCESS-2": """
        1 Logical access controls are in place, even if informal
        1 Logical access is revoked when no longer needed, even if informally
        2 Logical access requirements are defined and maintained
        2 The requirements apply least privilege
        2 The requirements apply separation of duties
        2 Asset owners review and approve access requests
        2 Higher risk privileges get extra scrutiny and monitoring
        3 Privileges are reviewed on a schedule, after set triggers and after temporary elevation
        3 Unusual access attempts are monitored as possible security events
    """,
    "ACCESS-3": """
        1 Physical controls such as locks and fences are in place, even if informal
        1 Physical access is revoked when no longer needed, even if informally
        1 Physical access is logged, even if informally
        2 Physical access requirements are defined and maintained
        2 The requirements apply least privilege
        2 The requirements apply separation of duties
        2 Asset owners review and approve physical access requests
        2 Higher risk physical access gets extra scrutiny and monitoring
        3 Physical access rights are reviewed and updated
        3 Physical access is monitored for possible security events
    """,
    "SITUATION-1": """
        1 Important assets produce logs, even if informally arranged
        2 Assets an attacker could use are logged wherever feasible
        2 Logging requirements are maintained for important and attacker-useful assets
        2 Logging requirements are maintained for network and host monitoring tools
        2 Log data is brought together
        3 Higher priority assets are logged in more depth
    """,
    "SITUATION-2": """
        1 Logs are reviewed or other monitoring takes place periodically, even if informally
        1 Alerts from network and host monitoring tools are reviewed periodically, even if informally
        2 Monitoring requirements are maintained and call for timely review
        2 Signs of unusual activity are defined and watched for across IT and OT
        2 Alarms and alerts are set up and maintained to reveal security events
        2 Monitoring follows the threat profile
        3 Higher priority assets are monitored in more depth
        3 Risk analysis helps to define the signs of unusual activity
        3 Those signs are reviewed on a schedule and after set triggers
    """,
    "SITUATION-3": """
        2 There are set ways to communicate the current state of security
        2 Monitoring data is combined to show the operational state
        2 Relevant information from across the organization is available
        3 Reporting requirements are defined and get information to stakeholders in time
        3 Relevant outside information is collected and shared internally
        3 Monitoring outputs are correlated to give a near-real-time view of security
        3 Predefined states of operation are documented and can be put into effect when needed
    """,
    "RESPONSE-1": """
        1 Detected events are reported to a named person or role and recorded, even if informally
        2 Criteria define what counts as an event and where to look
        2 Events are recorded according to those criteria
        3 Event information is correlated to find patterns and trends
        3 Detection is adjusted to identified risks and the threat profile
        3 The current security picture is watched to help spot events
    """,
    "RESPONSE-2": """
        1 There are criteria for declaring an incident, even if informal
        1 Events are analyzed to decide whether they are incidents, even if informally
        2 Declaration criteria are formal and based on potential impact
        2 Incidents are declared according to the criteria
        2 The criteria are updated on a schedule and after set triggers
        2 Events and incidents are recorded in one place and tracked to closure
        2 Internal and external stakeholders are identified and told about incidents
        3 Declaration criteria match the criteria used to rank risks
        3 Incidents are compared to find patterns across them
    """,
    "RESPONSE-3": """
        1 Incident responders and their roles are identified, even if informally
        1 Incidents are responded to so as to limit impact and restore operations, even if informally
        1 Incidents are reported internally and externally, even if informally
        2 Response plans cover every phase of an incident and are maintained
        2 Incidents are handled according to the plans and procedures
        2 The plans include communication with internal and external stakeholders
        2 Response exercises are held on a schedule and after set triggers
        2 Lessons learned lead to corrective action and plan updates
        3 Root causes are analyzed and lead to corrective action and plan updates
        3 Responses are coordinated with vendors, police and others, including on evidence
        3 Responders take part in joint exercises with other organizations
        3 Responses use, and can trigger, the predefined states of operation
    """,
    "RESPONSE-4": """
        1 Plans exist to keep operating and recover after an incident, even if informal
        1 Backups are available and tested, even if informally
        1 IT and OT assets that need spares are identified, even if informally
        2 Continuity plans cover the effects of cybersecurity incidents
        2 Plans name the assets and activities needed for minimum operations
        2 Plans cover important IT, OT and information assets, including backups and spares
        2 Plans include recovery time and recovery point objectives for important assets
        2 The incident criteria that activate the plans are set and communicated
        2 Plans are tested on a schedule and after set triggers
        2 Backups are protected at least as well as the original data
        2 Backups are kept logically or physically apart from the original data
        2 Spares are available for selected IT and OT assets
        3 Plans cover the identified risks and the threat profile
        3 Plan exercises address the higher priority risks
        3 Test and activation results are compared with recovery objectives to improve the plans
        3 Plans are periodically reviewed and updated
    """,
    "THIRD-PARTIES-1": """
        1 Important IT and OT dependencies on third parties are identified, even if informally
        1 Third parties with access to, control of or custody of important assets are identified, even if informally
        2 Risks from suppliers and other third parties are identified with a defined method
        2 Third parties are ranked by set criteria
        2 Those whose failure or compromise would hurt most are given higher priority
        3 The ranking is updated on a schedule and after set triggers
    """,
    "THIRD-PARTIES-2": """
        1 Suppliers' security qualifications are considered in selection, even if informally
        1 Products' and services' security capabilities are considered in selection, even if informally
        2 Security requirements and controls for third-party risk follow a defined method
        2 Third parties are evaluated and selected with a defined method
        2 Higher priority third parties are subject to stricter controls
        2 Security requirements are written into agreements
        2 Third parties periodically attest that they can meet the requirements
        3 Requirements cover secure software and product development where appropriate
        3 Product selection considers end-of-life and end-of-support dates
        3 Selection considers protection against counterfeit or compromised products and services
        3 For higher priority assets, bills of material are evaluated
        3 For higher priority assets, third-party hosting and source data are evaluated
        3 Acceptance tests of purchased assets consider security requirements
    """,
    "WORKFORCE-1": """
        1 People are vetted when hired, even if informally
        1 Leaver procedures cover cybersecurity, even if informally
        2 People with access to important assets are vetted at hire and again periodically
        2 Leaver and transfer procedures cover cybersecurity, with extra vetting as needed
        2 People know their duties for protecting assets and using them acceptably
        3 Everyone, including vendors and contractors, is vetted in line with position risk
        3 A formal process, including discipline, applies when security policy is not followed
    """,
    "WORKFORCE-2": """
        1 Security awareness activities take place, even if informally
        2 Awareness objectives are set and maintained
        2 The objectives reflect the threat profile
        2 Awareness activities take place periodically
        3 Awareness activities are tailored to job roles
        3 Awareness activities cover the predefined states of operation
        3 Awareness results are evaluated on a schedule and after set triggers, then improved
    """,
    "WORKFORCE-3": """
        1 Security responsibilities are identified, even if informally
        1 Security responsibilities are given to specific people, even if informally
        2 Responsibilities are given to specific roles, including outside providers
        2 Responsibilities are documented
        3 Responsibilities and job requirements are reviewed on a schedule and after set triggers
        3 Cover for responsibilities is sufficient and backed up, with succession planning
    """,
    "WORKFORCE-4": """
        1 People with security duties can get training, even if informally
        1 Current and future skill needs and gaps are identified, even if informally
        2 Skill gaps are closed through training, hiring and retention
        2 Security training is required before access to important assets is granted
        3 Training is evaluated periodically and improved
        3 People with major security duties get continuing professional development
    """,
    "ARCHITECTURE-1": """
        1 A security architecture strategy exists, even if informal
        2 The strategy is maintained and fits the security program strategy and enterprise architecture
        2 A documented architecture covers IT and OT and reflects asset priorities
        2 Architecture governance includes periodic reviews and an exceptions process
        2 Senior management visibly sponsors the architecture program
        2 The architecture sets security requirements for the organization's assets
        2 Controls are chosen and put in place to meet those requirements
        3 The strategy and program align with those for enterprise architecture
        3 Systems and networks are checked against the architecture on a schedule and after set triggers
        3 Risk analysis and the threat profile guide the architecture
        3 The architecture covers the predefined states of operation
    """,
    "ARCHITECTURE-2": """
        1 Network protections are in place, even if informal
        1 IT and OT systems are segmented from each other, even if informally
        2 Protections are defined and enforced for selected asset types by risk and priority
        2 Important assets are segmented into security zones by their requirements
        2 Network protections apply least privilege and least functionality
        2 Traffic in selected zones is monitored, analyzed and controlled
        2 Web traffic and email are monitored, analyzed and controlled
        3 All assets are segmented into security zones by their requirements
        3 Separate networks with their own authentication are used where warranted
        3 OT can keep running while IT is down
        3 Only authorized devices can connect to the network
        3 Compromised assets can be isolated
    """,
    "ARCHITECTURE-3": """
        1 Access controls protect important assets where feasible, even if informally
        1 Endpoint protections cover important assets where feasible, even if informally
        2 Least privilege is enforced
        2 Least functionality is enforced
        2 Assets are deployed with secure configurations where feasible
        2 Device configurations include security software where feasible
        2 Removable media use is controlled
        2 Every asset is protected by its own or by compensating controls
        2 Every asset is covered by maintenance and capacity management
        2 The physical environment is controlled to protect the assets in it
        2 Higher priority assets have stricter controls
        3 Firmware configuration and changes are controlled for the asset's whole life
        3 Unauthorized code is prevented from running
    """,
    "ARCHITECTURE-4": """
        2 In-house software for higher priority assets is developed securely
        2 Vendors' secure development is considered when buying software for higher priority assets
        2 Bought and in-house software is deployed with secure configurations
        3 All in-house software is developed securely
        3 Vendors' secure development is considered for all software bought
        3 Architecture reviews assess new and changed applications before release
        3 Software and firmware are verified as authentic before deployment
        3 In-house and tailored applications are security tested on a schedule and after set triggers
    """,
    "ARCHITECTURE-5": """
        1 Sensitive data at rest is protected, even if informally
        2 Selected categories of data are fully protected at rest
        2 Selected categories of data are fully protected in transit
        2 Selected categories of data are encrypted at rest and in transit
        2 Keys are managed from creation to revocation and destruction
        2 Controls such as data loss prevention limit data leaving the organization
        3 Data on assets that could be lost or stolen is protected, for example by disk encryption
        3 Software, firmware and data are protected against unauthorized changes
    """,
    "PROGRAM-1": """
        1 A security program strategy exists, even if informal
        2 The strategy sets goals and objectives for security activities
        2 The documented strategy fits the mission, objectives and critical infrastructure risk
        2 The strategy sets out oversight and governance
        2 The strategy sets out how the program is organized
        2 The strategy names the standards and guidelines to follow
        2 The strategy names the compliance requirements that apply
        3 The strategy is updated on a schedule and after business, operating or threat changes
    """,
    "PROGRAM-2": """
        1 Senior managers with the right authority support the program, even if informally
        2 The program is set up according to its strategy
        2 Senior management visibly sponsors the program
        2 Senior management sponsors the writing, upkeep and enforcement of security policies
        2 A role with enough authority is responsible for the program
        2 Stakeholders in running the program are identified and involved
        3 Program activities are periodically checked against the strategy
        3 Security activities are independently reviewed against policy on a schedule and after set triggers
        3 The program supports legal and regulatory compliance
        3 The organization works with others on standards, good practice and lessons learned
    """,
}

# Every domain closes with the same six management practices.
_MANAGEMENT_ITEMS: Dict[str, str] = {
    "ASSET-5": "ASSET", "THREAT-3": "THREAT", "RISK-5": "RISK", "ACCESS-4": "ACCESS", "SITUATION-4": "SITUATION",
    "RESPONSE-5": "RESPONSE", "THIRD-PARTIES-3": "THIRD-PARTIES", "WORKFORCE-5": "WORKFORCE",
    "ARCHITECTURE-6": "ARCHITECTURE", "PROGRAM-3": "PROGRAM",
}
_MANAGEMENT = """
    2 Procedures for {code} activities are documented, followed and maintained
    2 {code} activities have enough people, funding and tools
    3 Current policies or directives set the requirements for {code} activities
    3 Named people are responsible and accountable for {code} activities, with the authority to do them
    3 The people doing {code} work have the skills and knowledge it needs
    3 How well {code} activities work is evaluated and tracked
"""


def _build(item_id: str, block: str) -> Tuple[SubPracticeSpec, ...]:
    lines = [line.strip() for line in block.strip().splitlines()]
    return tuple(
        SubPracticeSpec(id=f"{item_id}{chr(ord('a') + n)}", item_id=item_id, level=int(line[0]), summary=line[2:])
        for n, line in enumerate(lines)
    )


def build_c2m2_practices(item_ids: Tuple[str, ...]) -> Tuple[SubPracticeSpec, ...]:
    """Every practice, in the order of the objectives given."""
    blocks = {**_PRACTICES, **{i: _MANAGEMENT.format(code=code) for i, code in _MANAGEMENT_ITEMS.items()}}
    return tuple(p for item_id in item_ids for p in _build(item_id, blocks[item_id]))
