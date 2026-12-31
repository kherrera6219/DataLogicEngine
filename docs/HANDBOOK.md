# DataLogicEngine engineering handbook

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-00-002 |
| Title | Engineering handbook |
| Document version | v1.1.5 |
| Product version | 4.6.0 |
| Status | Reference |
| Assurance status | qualification_only |
| Audience | Evaluators, users, operators, developers, and reviewers |
| Owner | Product Engineering |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | [Master Index](MASTER_INDEX.md) and the linked guides |
| Confidentiality | Public |
| Last updated | 2026-12-30 |
| Last reviewed | pending |
| Next-review trigger | A change to a linked procedure, product version, or release decision |
| Requirements and evidence | [Product requirements](PRODUCT_REQUIREMENTS.md) and [release record](RELEASE_READINESS_RECORD.md) |

## Choose a task

DataLogicEngine 4.6.0 is for engineering evaluation. Check the
[release decision](RELEASE_READINESS_RECORD.md#current-decision) before
using a build. For a specific document, search the [Master Index](MASTER_INDEX.md)
by title or ID.

| I want to… | Start here | Check the result |
|---|---|---|
| Continue the 4.6.0 engineering review | [Read the handoff](../HANDOFF.md#december-30-restart-point) and [open work](../TODO.md#pr90-follow-up) | Match the finding ID to its [evidence and acceptance check](../reports/production-readiness/2026/pr90/README.md). |
| Try a first task with the app closed | [Review a saved answer](USER_GUIDE.md#review-your-first-governed-answer) | Follow `S1` to the source. Distinguish a returned answer from a rejected candidate. |
| Evaluate a Windows installer | [Identify the build](INSTALLATION_GUIDE.md#identify-the-windows-build) | Match the SHA-256 digest and source revision to the exact installer. |
| Set up a first session | [Supervised first use](INSTALLATION_GUIDE.md#prepare-for-supervised-first-use) and [first run](USER_GUIDE.md#first-run-workflow) | Confirm a verified recovery point and owner presence before launch. Check readiness and the retained profile before making changes. |
| Check an answer | [Conflicting sources exercise](USER_GUIDE.md#check-an-answer-against-conflicting-sources) | Compare the cited text with the other revision. Record the decision and each source ID. |
| Manage local knowledge | [Sources and graph](USER_GUIDE.md#7-explore-graph-and-knowledge-data) | Confirm the source revision and retrieval status before using the file. |
| Connect an application | [Same-host client](INTERFACE_INTEGRATION.md#connect-a-same-host-client) and [configuration](DEVELOPER_GUIDE.md#gateway-configuration-reference) | Check the client scope and compare the native or compatible response with [OpenAPI](openapi.yaml). |
| Test integration offline | [Gateway exercise](DEVELOPER_GUIDE.md#verify-the-gateway-without-a-provider) | Verify the compatibility baseline, scope denials, replay and trace ownership with test clients. |
| Configure a tool | [MCP connector operations](ADMINISTRATOR_OPERATIONS_GUIDE.md#mcp-connector-operations) | Check the command, allowed file roots and consent against the [connector contract](INTERFACE_INTEGRATION.md#mcp-integration-contract). |
| Monitor the desktop | [Read a monitoring snapshot](ADMINISTRATOR_OPERATIONS_GUIDE.md#read-a-monitoring-snapshot) | Check readiness and individual service state in Diagnostics. A live process can still be starting. |
| Recover or upgrade | [Check a backup receipt](MAINTENANCE_DISASTER_RECOVERY.md#check-a-managed-backup-receipt) and [test a restore](MAINTENANCE_DISASTER_RECOVERY.md#restore-procedure) | Verify an isolated restore and locate the [rollback procedure](INSTALLATION_GUIDE.md#rollback) before an [upgrade](INSTALLATION_GUIDE.md#upgrade). |
| Resolve an interrupted request | [Review the replay queue](TROUBLESHOOTING_SUPPORT_GUIDE.md#an-interrupted-request-needs-review) | Compare run ID, trace and usage before considering a retry. Avoid a duplicate charge. |
| Diagnose a failure | [Troubleshooting](TROUBLESHOOTING_SUPPORT_GUIDE.md#common-problems) | Identify the failing stage and check for an earlier completed action before retrying. Preview any support bundle. |
| Evaluate security and privacy | [Security architecture](SECURITY_ARCHITECTURE.md) and [privacy notice](PRIVACY_AI_NOTICE.md) | Trace which local excerpts a provider can receive. Check access, retention and the [reporting policy](../SECURITY.md). |
| Contribute a change | [Contribution workflow](../CONTRIBUTING.md#contribution-workflow) and [developer tests](DEVELOPER_GUIDE.md#daily-testing-workflow) | Run the affected tests and update the corresponding guides in the same change. |
| Edit documentation | [Documentation standards](DOCUMENTATION_STANDARDS.md) | Check the revision, owner, review status and links in the generated index. |
| Review the architecture | [Architecture atlas](atlas/README.md) and [review path](ARCHITECTURE.md#reviewer-architecture-path) | Compare a completed run with an admission block. Identify which layers ran and which source changed the outcome. |
| Assess release readiness | [Validation report](VERIFICATION_VALIDATION_REPORT.md) and [release record](RELEASE_READINESS_RECORD.md) | Match the source commit and installer hash to the evidence. Identify open gates and the owner’s decision. |
