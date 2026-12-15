from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from infra.scripts.cloud_one_environment import ConfigurationError, load, require_aws_subnets

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "infra" / "scripts" / "cloud_one_environment.py"


def _document() -> dict[str, object]:
    return {
        "account_id": "211125567571",
        "application_role_boundary_arn": ("arn:aws:iam::211125567571:policy/cbiit-datachord-application-role-boundary"),
        "application_role_path": "/application/",
        "certificate_arn": None,
        "hostname": None,
        "ingress_cidr_blocks": [],
        "internal_https_enabled": False,
        "manage_ecr_registry_scanning": True,
        "private_subnet_ids": [],
        "region": "us-east-1",
        "schema_version": 1,
        "state_bucket_name": "cbiit-datachord-state-211125567571-us-east-1",
        "vpc_id": None,
    }


def _environment(tmp_path: Path, document: dict[str, object] | None = None) -> Path:
    path = tmp_path / "dev.json"
    path.write_text(json.dumps(document or _document()), encoding="utf-8")
    return path


def _run(*arguments: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["python3", str(SCRIPT), *(str(argument) for argument in arguments)],
        check=False,
        capture_output=True,
        text=True,
    )


def test_bootstrap_allows_pending_network_but_runtime_fails_closed(tmp_path: Path) -> None:
    environment = _environment(tmp_path)
    digest = "sha256:" + "a" * 64

    bootstrap = _run("tofu-vars", environment, "cbiit", "dev", "bootstrap")
    runtime = _run("tofu-vars", environment, "cbiit", "dev", "runtime", digest)

    assert bootstrap.returncode == 0, bootstrap.stderr
    assert json.loads(bootstrap.stdout)["runtime_enabled"] is False
    assert json.loads(bootstrap.stdout)["manage_ecr_registry_scanning"] is True
    assert runtime.returncode == 2
    assert "blocked until vpc_id is populated" in runtime.stderr


def test_network_preflight_fails_before_an_image_is_built(tmp_path: Path) -> None:
    environment = _environment(tmp_path)

    result = _run("validate", environment, "cbiit", "dev", "network")

    assert result.returncode == 2
    assert "blocked until vpc_id is populated" in result.stderr


def test_runtime_renders_only_after_exact_network_and_digest(tmp_path: Path) -> None:
    document = _document()
    document["vpc_id"] = "vpc-0123456789abcdef0"
    document["private_subnet_ids"] = [
        "subnet-0123456789abcdef0",
        "subnet-0fedcba9876543210",
    ]
    document["ingress_cidr_blocks"] = ["10.208.0.0/21"]
    document["internal_https_enabled"] = True
    document["hostname"] = "harmonization-dev.datacommons.cancer.gov"
    document["certificate_arn"] = "arn:aws:acm:us-east-1:211125567571:certificate/0f4a0847-2cb8-4a61-bcdd-a526708fc525"
    environment = _environment(tmp_path, document)
    digest = "sha256:" + "b" * 64

    network = _run("validate", environment, "cbiit", "dev", "network")
    bootstrap = _run("tofu-vars", environment, "cbiit", "dev", "bootstrap")
    result = _run("tofu-vars", environment, "cbiit", "dev", "runtime", digest)

    assert network.returncode == 0, network.stderr
    assert bootstrap.returncode == 0, bootstrap.stderr
    assert json.loads(bootstrap.stdout)["internal_https_enabled"] is False
    assert result.returncode == 0, result.stderr
    variables = json.loads(result.stdout)
    assert variables["runtime_enabled"] is True
    assert variables["image_digest"] == digest
    assert variables["expected_account_id"] == "211125567571"
    assert variables["aws_region"] == "us-east-1"
    assert variables["internal_https_enabled"] is True
    assert variables["hostname"] == "harmonization-dev.datacommons.cancer.gov"
    assert variables["certificate_arn"].endswith("0f4a0847-2cb8-4a61-bcdd-a526708fc525")
    assert variables["manage_ecr_registry_scanning"] is True
    assert variables["manage_image_repository"] is True
    assert variables["manage_macie_account"] is True
    assert variables["image_repository_name"] == "data-chord-dev"


def test_qa_promotes_the_canonical_dev_image_without_owning_account_singletons(tmp_path: Path) -> None:
    document = _document()
    document["manage_ecr_registry_scanning"] = False
    document["vpc_id"] = "vpc-0123456789abcdef0"
    document["private_subnet_ids"] = [
        "subnet-0123456789abcdef0",
        "subnet-0fedcba9876543210",
    ]
    environment = _environment(tmp_path, document)
    digest = "sha256:" + "c" * 64

    result = _run("tofu-vars", environment, "cbiit", "qa", "runtime", digest)

    assert result.returncode == 0, result.stderr
    variables = json.loads(result.stdout)
    assert variables["image_repository_name"] == "data-chord-dev"
    assert variables["manage_image_repository"] is False
    assert variables["manage_macie_account"] is False


def test_internal_https_is_nonproduction_only_and_requires_its_endpoint_contract(tmp_path: Path) -> None:
    document = _document()
    document["internal_https_enabled"] = True

    missing_cidr = _run("validate", _environment(tmp_path, document), "cbiit", "dev")
    document["ingress_cidr_blocks"] = ["10.0.0.0/8"]
    missing_hostname = _run("validate", _environment(tmp_path, document), "cbiit", "dev")
    document["hostname"] = "harmonization-dev.datacommons.cancer.gov"
    missing_certificate = _run("validate", _environment(tmp_path, document), "cbiit", "dev")
    document["certificate_arn"] = "arn:aws:acm:us-east-1:211125567571:certificate/0f4a0847-2cb8-4a61-bcdd-a526708fc525"
    qa_document = {**document, "hostname": "harmonization-qa.datacommons.cancer.gov"}
    qa = _run("validate", _environment(tmp_path, qa_document), "cbiit", "qa")
    prod_document = {**document, "hostname": "harmonize.datacommons.cancer.gov"}
    prod = _run("validate", _environment(tmp_path, prod_document), "cbiit", "prod")

    assert missing_cidr.returncode == 2
    assert "requires at least one ingress_cidr_blocks" in missing_cidr.stderr
    assert missing_hostname.returncode == 2
    assert "requires hostname" in missing_hostname.stderr
    assert missing_certificate.returncode == 2
    assert "requires certificate_arn" in missing_certificate.stderr
    assert qa.returncode == 0, qa.stderr
    assert prod.returncode == 2
    assert "restricted to non-production" in prod.stderr


def test_checked_in_qa_contract_exposes_the_approved_internal_https_endpoint() -> None:
    environment = load(ROOT / "environments" / "cbiit" / "qa.json", "cbiit", "qa")

    assert environment.account_id == "211125567571"
    assert environment.hostname == "harmonization-qa.datacommons.cancer.gov"
    assert environment.certificate_arn == (
        "arn:aws:acm:us-east-1:211125567571:certificate/0f4a0847-2cb8-4a61-bcdd-a526708fc525"
    )
    assert environment.internal_https_enabled is True
    assert environment.ingress_cidr_blocks == ("0.0.0.0/0",)


def test_cbiit_hostname_and_certificate_must_match_the_environment(tmp_path: Path) -> None:
    document = _document()
    document["hostname"] = "harmonize.datacommons.cancer.gov"

    wrong_hostname = _run("validate", _environment(tmp_path, document), "cbiit", "dev")

    document["hostname"] = "harmonization-dev.datacommons.cancer.gov"
    document["certificate_arn"] = "arn:aws:acm:us-west-2:211125567571:certificate/0f4a0847-2cb8-4a61-bcdd-a526708fc525"
    wrong_certificate = _run("validate", _environment(tmp_path, document), "cbiit", "dev")

    assert wrong_hostname.returncode == 2
    assert "cbiit dev hostname must be harmonization-dev.datacommons.cancer.gov" in wrong_hostname.stderr
    assert wrong_certificate.returncode == 2
    assert "certificate_arn must be an ACM certificate in account_id and region" in wrong_certificate.stderr


@pytest.mark.parametrize(
    ("stage", "hostname"),
    [
        ("qa", "harmonization-qa.datacommons.cancer.gov"),
        ("staging", "harmonization-stage.datacommons.cancer.gov"),
    ],
)
def test_cbiit_internal_tiers_use_the_approved_hostname_convention(tmp_path: Path, stage: str, hostname: str) -> None:
    document = _document()
    document["hostname"] = hostname

    valid = _run("validate", _environment(tmp_path, document), "cbiit", stage)

    document["hostname"] = f"harmonize-{stage}.datacommons.cancer.gov"
    wrong = _run("validate", _environment(tmp_path, document), "cbiit", stage)

    assert valid.returncode == 0, valid.stderr
    assert wrong.returncode == 2
    assert f"cbiit {stage} hostname must be {hostname}" in wrong.stderr


def test_environment_contract_rejects_unknown_fields(tmp_path: Path) -> None:
    document = _document()
    document["role_arn"] = "not-owned-here"

    result = _run("validate", _environment(tmp_path, document), "cbiit", "dev")

    assert result.returncode == 2
    assert "unsupported fields: role_arn" in result.stderr


def test_aws_subnet_contract_requires_exact_private_multi_az_membership(tmp_path: Path) -> None:
    document = _document()
    document["vpc_id"] = "vpc-0123456789abcdef0"
    document["private_subnet_ids"] = [
        "subnet-0123456789abcdef0",
        "subnet-0fedcba9876543210",
    ]
    environment = load(_environment(tmp_path, document), "cbiit", "dev")
    response = {
        "Subnets": [
            {
                "SubnetId": document["private_subnet_ids"][0],
                "VpcId": document["vpc_id"],
                "State": "available",
                "MapPublicIpOnLaunch": False,
                "AvailabilityZone": "us-east-1a",
            },
            {
                "SubnetId": document["private_subnet_ids"][1],
                "VpcId": document["vpc_id"],
                "State": "available",
                "MapPublicIpOnLaunch": False,
                "AvailabilityZone": "us-east-1b",
            },
        ]
    }

    require_aws_subnets(environment, response)

    response["Subnets"][1]["MapPublicIpOnLaunch"] = True
    with pytest.raises(ConfigurationError, match="requires private subnets"):
        require_aws_subnets(environment, response)


def test_verify_subnets_cli_rejects_the_wrong_vpc(tmp_path: Path) -> None:
    document = _document()
    document["vpc_id"] = "vpc-0123456789abcdef0"
    document["private_subnet_ids"] = [
        "subnet-0123456789abcdef0",
        "subnet-0fedcba9876543210",
    ]
    environment = _environment(tmp_path, document)
    response = tmp_path / "subnets.json"
    response.write_text(
        json.dumps(
            {
                "Subnets": [
                    {
                        "SubnetId": subnet,
                        "VpcId": "vpc-0fedcba9876543210",
                        "State": "available",
                        "MapPublicIpOnLaunch": False,
                        "AvailabilityZone": zone,
                    }
                    for subnet, zone in zip(
                        document["private_subnet_ids"],
                        ("us-east-1a", "us-east-1b"),
                        strict=True,
                    )
                ]
            }
        ),
        encoding="utf-8",
    )

    result = _run("verify-subnets", environment, "cbiit", "dev", response)

    assert result.returncode == 2
    assert "must belong to the configured VPC" in result.stderr


def test_verify_certificate_requires_the_configured_issued_wildcard(tmp_path: Path) -> None:
    document = _document()
    document["hostname"] = "harmonization-dev.datacommons.cancer.gov"
    document["certificate_arn"] = "arn:aws:acm:us-east-1:211125567571:certificate/0f4a0847-2cb8-4a61-bcdd-a526708fc525"
    environment = _environment(tmp_path, document)
    response = tmp_path / "certificate.json"
    certificate = {
        "Certificate": {
            "CertificateArn": document["certificate_arn"],
            "DomainName": "*.datacommons.cancer.gov",
            "SubjectAlternativeNames": [
                "*.datacommons.cancer.gov",
                "datacommons.cancer.gov",
            ],
            "Status": "ISSUED",
        }
    }
    response.write_text(json.dumps(certificate), encoding="utf-8")

    valid = _run("verify-certificate", environment, "cbiit", "dev", response)

    certificate["Certificate"]["Status"] = "EXPIRED"
    response.write_text(json.dumps(certificate), encoding="utf-8")
    expired = _run("verify-certificate", environment, "cbiit", "dev", response)

    certificate["Certificate"]["Status"] = "ISSUED"
    certificate["Certificate"]["DomainName"] = "*.example.org"
    certificate["Certificate"]["SubjectAlternativeNames"] = ["*.example.org"]
    response.write_text(json.dumps(certificate), encoding="utf-8")
    wrong_domain = _run("verify-certificate", environment, "cbiit", "dev", response)

    assert valid.returncode == 0, valid.stderr
    assert expired.returncode == 2
    assert "must have ISSUED status" in expired.stderr
    assert wrong_domain.returncode == 2
    assert "does not cover hostname" in wrong_domain.stderr
