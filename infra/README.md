# Data Chord AWS infrastructure

This directory owns three application infrastructure roots. The separate
[`datachord-infrastructure`](https://github.com/CBIIT/datachord-infrastructure)
repository owns the AWS account foundation.

See [../DEPLOYMENT.md](../DEPLOYMENT.md) for the operator procedure.

## Infrastructure security scan

Run the same locked Checkov scan used by CI from the repository root:

```bash
just checkov
```

The wrapper scans the full application, Cloud One, customer-platform, and
shared data-plane roots independently. It writes JSON and SARIF evidence under
`.artifacts/checkov/` and fails when any root has an unsuppressed finding, the
scanner fails, a report is missing, or the explicit root manifest does not
cover every committed OpenTofu root.

Prefer remediation over suppression. A resource-level `checkov:skip`
annotation must include nonempty `reason`, `ref`, `owner`, and a real,
unexpired `review` date in `YYYY-MM-DD` form. The `ref` must identify a file in
this repository. The CI wrapper rejects undocumented or expired suppressions.

## Ownership

The account foundation provides:

- the versioned OpenTofu state bucket;
- one `/foundation/<name>-deployer` role;
- the deployer permission boundary;
- the application-role permission boundary; and
- the `/application/` IAM path.

The full root in `infra/` provides:

- the application VPC, load balancer, DNS record, certificate, and Cognito;
- ECS, ECR, CodeBuild, CloudWatch logs, and their IAM roles;
- the application workflow S3 bucket; and
- three DynamoDB tables for reference data, harmonization results, and CDE
  recommendations.

The foundation does not deploy application resources. The application
deployment does not create or change the foundation.

The `infra/cloud-one/` root is the initial CBIIT non-production deployment. It
creates the selected middle tier plus its private runtime:

- an immutable ECR repository with account-level Amazon Inspector enhanced
  scanning continuously monitoring every `data-chord-*` repository;
- one workflow S3 bucket and three DynamoDB tables;
- an ECS cluster, CloudWatch log group, bounded task roles, and (after network
  completion) one private Fargate service; and
- no VPC, public IP, DNS, certificate, Cognito user pool, or public endpoint.

For the no-user `cbiit/dev` preview, this root can additionally create an
internal HTTP Application Load Balancer in the approved private web subnets.
The preview accepts only the committed internal CIDR allowlist, enables the
application's explicit dev identity mode, and remains unavailable from the
public internet. It is not the production authentication or TLS design.

Bootstrap and runtime share
`datachord/<target>/<stage>/cloud-one/tofu.tfstate`. Bootstrap deliberately
leaves the ECS service disabled so ECR and the data plane can be created before
the first image exists and before the VPC ticket completes. Runtime enablement
requires an immutable image digest, a VPC id, and at least two private subnets.

The separate `infra/customer-platform/` root remains available for providers
that own their runtime. It creates only the shared data-plane module:

- one workflow S3 bucket;
- one S3 public-access block; and
- three DynamoDB tables.

It creates no IAM role, network, compute, registry, TLS, authentication, or
logging resource. It accepts either the foundation schema-v2 handoff or the
checked-in environment contract and uses
`datachord/<target>/<stage>/customer-platform/tofu.tfstate`. Its outputs give
the customer the runtime environment and policies for customer-owned roles.

## Environment contract

Each deployment reads one strict file:

```text
environments/<target>/<stage>.json
```

The target and stage come from the path. The stage must be `dev`, `qa`,
`staging`, or `prod`. The state key is always:

```text
datachord/<target>/<stage>/tofu.tfstate
```

The environment file contains application inputs, secret names, and selected
foundation outputs. It does not contain secret values, reference data, a state
key, or a CodeConnections ARN. `infra/scripts/environment.py` rejects missing
and extra fields.

The deployer role and application boundary must use the same foundation name
prefix. The deployment derives the deployer boundary from that prefix and
checks the live foundation before it plans.

The Cloud One root uses the narrower
`infra/scripts/cloud_one_environment.py` contract. Its checked-in file carries
only non-secret account, state, permissions-boundary, and network identifiers.
`vpc_id: null` and an empty `private_subnet_ids` list are valid only for
bootstrap; the runtime command fails closed until they are replaced with the
approved VPC ticket values.

Amazon ECR enhanced scanning is an account-and-Region singleton. Exactly one
environment state in each AWS account and Region must set
`manage_ecr_registry_scanning` to `true`; sibling environment states must set
it to `false`. The current CBIIT non-production owner is `cbiit/dev`. Its
registry rule continuously scans repositories named `data-chord-*`, so future
non-production DataChord repositories inherit coverage without competing for
the singleton configuration. Configuring enhanced scanning through ECR also
activates the account's Amazon Inspector ECR integration; the application
state does not attempt to manage organization-wide Inspector administration.

The image publisher checks both the registry configuration and the Amazon
Inspector coverage API before it can push. A missing or unavailable Inspector
integration therefore fails closed. After push, publication and deployment
require a completed scan with zero active Critical or High findings. Medium and
lower findings remain visible but do not block this development release policy.

CBIIT development owns the canonical `data-chord-dev` image repository. QA
promotion resolves the reviewed source tag to an immutable digest in that same
repository and deploys that exact digest. It does not rebuild, retag, or copy
the image. QA owns separate ECS, DynamoDB, S3, log, and state resources.

The singleton-owning environment also enables Amazon Macie. Every environment
creates a daily, 100-percent sensitive-data discovery job scoped to its own
workflow upload bucket. Macie is a detective control: it reports sensitive data
that reaches S3; it does not prevent an upload or replace application-level
data validation. Account-level alert routing remains an external security
operations decision.

See [Amazon Macie finding response](../docs/operations/macie-response.md) for
the operational review and escalation procedure. Active Cloud One runtimes also
create CloudWatch alarms for task loss and sustained CPU or memory pressure.
These alarms are visible in CloudWatch; routing them to a shared notification
destination remains a separate environment decision.

## Mutation safety

The `plan` command validates the source commit, environment, AWS identity,
foundation, and state. It displays a read-only resource forecast and saves
`.plans/<target>-<stage>.json`. It does not apply resources or build an image.

The receipt binds the forecast to the environment file, Git commit, AWS
account, Region, state location, and state lineage and serial.

The `deploy` command has no confirmation prompt. It rejects a changed receipt
or state, then:

- marks the receipt in progress before the first AWS change;
- creates and checks a saved prerequisite plan;
- builds or reuses an image tagged with the full Git commit;
- creates and checks a saved application plan; and
- waits for a stable ECS service and healthy load-balancer targets.

Each internal plan must stay inside the reviewed forecast. An unexpected
resource, deletion, or replacement stops the deployment before apply. The only
allowed replacement is the normal ECS task-definition revision for a new
image.

If a deployment stops after its first AWS change, the receipt remains in
progress. Inspect the failure and run `plan` again before a retry.

## Data and users

Deployment creates an empty reference-data table. Loading reference data is a
separate controlled operation. It is not an OpenTofu input.

The deployment also creates the Cognito user pool. User invitations are a
separate operation.

See [../DEPLOYMENT.md](../DEPLOYMENT.md) for the supported reference-data and
user-invitation commands.

## Current limits

- The application deployment rejects AWS GovCloud because ALB Cognito
  authentication is unavailable there. The account foundation can still be
  created in GovCloud.
- A deployment requests a four-hour deployer-role session. Before apply, it
  checks that at least three hours remain.
- A CI job that starts with the deployer role must set
  `AWS_CREDENTIAL_EXPIRATION` to the ISO 8601 STS expiration time.
- The environment owner controls the AWS profile, DNS delegation, GitHub App,
  programmatic API key, CodeConnections source credential, Bedrock access, and
  any controlled CI runner.
