# Deterministic risk rules

All rules are local Python checks. They make no AI or cloud requests. A finding
contains a stable ID, address, resource type when provided, ordered actions,
severity, an authored explanation, and a recommended reviewer action.

| ID | Severity | Trigger |
| --- | --- | --- |
| IG001 | High | Any action list containing deletion without creation. |
| IG002 | High | Any action list containing both creation and deletion, in either order. |
| IG003 | High | Deletion/replacement of RDS instances/clusters, DynamoDB tables, S3 buckets, EBS volumes, or EFS file systems; potential persistent-data loss. |
| IG004 | High | Explicit false storage encryption on RDS instances/clusters or EBS volumes, on creation/replacement or a relevant update. |
| IG005 | Medium | Explicit public accessibility on an RDS instance/cluster. This does not establish network reachability. |
| IG006 | High | Explicit false deletion protection on RDS or DynamoDB resources. |
| IG007 | High | RDS configuration explicitly skips a final snapshot on creation/change, or a destructive operation's known prior configuration skips it. |
| IG008 | Medium | Planned ingress with known IPv4 or IPv6 source covering the whole Internet; actual reachability is not established. |
| IG009 | High | Public ingress with all protocols, all TCP/UDP ports, or TCP access including port 22 or 3389. |
| IG010 | High | Identity-policy Allow statement with `*` or service-wide wildcard actions and `*` resources. Conditions and other policy controls can constrain access. |
| IG011 | Medium | Explicit public-read/public-read-write S3 ACL; Block Public Access and other controls may prevent effective exposure. |

## Evaluation behavior

- Validate the full plan before assessing any resource. Deletion warnings never
  depend on attribute availability, encryption values, or an AI service.
- Preserve resource/action order. Preserve separate change objects even when they
  share an address, such as current and deposed Terraform objects.
- Configuration checks run for creation/update/replacement, not data-source reads,
  no-op actions, or an unsupported future action alone. Known identical settings
  on an unrelated update are skipped where the implemented comparison can prove
  them unchanged. Findings identify planned facts rather than claiming a new
  exposure when prior values are missing.
- Check nested unknown/sensitive masks, including ancestor booleans and list
  indices. A malformed mask blocks inference conservatively. An unknown protocol
  or port cannot prove administrative exposure, but a separately known public
  source can still require review.
- Supported security-group shapes: inline `aws_security_group.ingress`, ingress
  `aws_security_group_rule`, and `aws_vpc_security_group_ingress_rule`. Egress,
  prefix lists, route reachability, and cross-resource joins are not assessed.
- Supported IAM resources: `aws_iam_policy`, `aws_iam_role_policy`,
  `aws_iam_user_policy`, and `aws_iam_group_policy`. This is not an effective-access
  simulator; trust policies, `NotAction`, `NotResource`, permission boundaries,
  SCP evaluation, and semantic equivalence of differently serialized policies
  are outside this milestone. An invalid/unavailable policy cannot establish an
  insecure permission grant.
- No general S3/DynamoDB encryption inference: disabling a customer-managed key
  setting does not necessarily disable a service's default at-rest encryption.
- Findings retain only metadata and authored text. Raw passwords, CIDRs, policy
  documents, and other configuration values are not copied into results or logs.
  Human reports contain addresses; future AI payloads must remove those too.

Unknown, absent, masked, malformed, unsupported, or unchanged configuration can
produce no finding. Every report therefore states that no findings is not an
assurance of safety. A human must evaluate context, backups, authorization,
reachability, and provider behavior before deployment.

Reference semantics:
[Terraform change representation](https://developer.hashicorp.com/terraform/internals/json-format#change-representation),
[IAM Effect](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_elements_effect.html),
[IAM Resource wildcards](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_elements_resource.html),
[RDS encryption constraints](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Overview.Encryption.html).
