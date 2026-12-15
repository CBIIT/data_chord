#!/usr/bin/env python3
"""Validate and render one checked-in Cloud One deployment environment."""

from __future__ import annotations

import argparse
import ipaddress
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_FIELDS = {
    "account_id",
    "application_role_boundary_arn",
    "application_role_path",
    "certificate_arn",
    "hostname",
    "ingress_cidr_blocks",
    "internal_https_enabled",
    "manage_ecr_registry_scanning",
    "private_subnet_ids",
    "region",
    "schema_version",
    "state_bucket_name",
    "vpc_id",
}
_ACCOUNT = re.compile(r"^[0-9]{12}$")
_REGION = re.compile(r"^[a-z]{2}(?:-[a-z]+)+-[0-9]$")
_BUCKET = re.compile(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")
_SLUG = re.compile(r"^[a-z][a-z0-9-]*$")
_VPC = re.compile(r"^vpc-[0-9a-f]+$")
_SUBNET = re.compile(r"^subnet-[0-9a-f]+$")
_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
_CERTIFICATE_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_HOSTNAME = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"
)
_STAGES = {"dev", "qa", "staging", "prod"}
_CBIIT_HOSTNAMES = {
    "dev": "harmonization-dev.datacommons.cancer.gov",
    "qa": "harmonization-qa.datacommons.cancer.gov",
    "staging": "harmonization-stage.datacommons.cancer.gov",
    "prod": "harmonize.datacommons.cancer.gov",
}


class ConfigurationError(ValueError):
    """The Cloud One environment is incomplete, unsafe, or malformed."""


@dataclass(frozen=True)
class Environment:
    account_id: str
    application_role_boundary_arn: str
    application_role_path: str
    certificate_arn: str | None
    hostname: str | None
    ingress_cidr_blocks: tuple[str, ...]
    internal_https_enabled: bool
    manage_ecr_registry_scanning: bool
    private_subnet_ids: tuple[str, ...]
    region: str
    state_bucket_name: str
    vpc_id: str | None
    target: str
    stage: str

    @property
    def state_key(self) -> str:
        return f"datachord/{self.target}/{self.stage}/cloud-one/tofu.tfstate"

    def tofu_variables(self, *, runtime_enabled: bool, image_digest: str | None) -> dict[str, object]:
        image_environment = "dev" if self.target == "cbiit" and self.stage == "qa" else self.stage
        return {
            "application_role_boundary_arn": self.application_role_boundary_arn,
            "application_role_path": self.application_role_path,
            "aws_region": self.region,
            "certificate_arn": self.certificate_arn,
            "deployment_target": self.target,
            "environment": self.stage,
            "expected_account_id": self.account_id,
            "hostname": self.hostname,
            "image_digest": image_digest,
            "image_repository_name": f"data-chord-{image_environment}",
            "ingress_cidr_blocks": list(self.ingress_cidr_blocks),
            "internal_https_enabled": self.internal_https_enabled if runtime_enabled else False,
            "manage_ecr_registry_scanning": self.manage_ecr_registry_scanning,
            "manage_image_repository": self.manage_ecr_registry_scanning,
            "manage_macie_account": self.manage_ecr_registry_scanning,
            "private_subnet_ids": list(self.private_subnet_ids),
            "runtime_enabled": runtime_enabled,
            "vpc_id": self.vpc_id,
        }


def load(path: Path, target: str, stage: str) -> Environment:
    if not _SLUG.fullmatch(target):
        raise ConfigurationError("target must be a lowercase slug")
    if stage not in _STAGES:
        raise ConfigurationError("stage must be dev, qa, staging, or prod")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ConfigurationError(f"environment does not exist: {path}") from exc
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ConfigurationError(f"environment is unreadable: {path}") from exc
    if not isinstance(raw, dict):
        raise ConfigurationError("environment must contain one JSON object")
    document = {str(key): value for key, value in raw.items()}
    _require_fields(document)
    if document.get("schema_version") != 1:
        raise ConfigurationError("schema_version must be 1")
    environment = Environment(
        account_id=_string(document, "account_id"),
        application_role_boundary_arn=_string(document, "application_role_boundary_arn"),
        application_role_path=_string(document, "application_role_path"),
        certificate_arn=_optional_string(document, "certificate_arn"),
        hostname=_optional_string(document, "hostname"),
        ingress_cidr_blocks=_strings(document, "ingress_cidr_blocks"),
        internal_https_enabled=_boolean(document, "internal_https_enabled"),
        manage_ecr_registry_scanning=_boolean(document, "manage_ecr_registry_scanning"),
        private_subnet_ids=_strings(document, "private_subnet_ids"),
        region=_string(document, "region"),
        state_bucket_name=_string(document, "state_bucket_name"),
        vpc_id=_optional_string(document, "vpc_id"),
        target=target,
        stage=stage,
    )
    _validate(environment)
    return environment


def _validate(environment: Environment) -> None:
    if not _ACCOUNT.fullmatch(environment.account_id):
        raise ConfigurationError("account_id must be a 12-digit AWS account id")
    if not _REGION.fullmatch(environment.region):
        raise ConfigurationError("region is invalid")
    if not _BUCKET.fullmatch(environment.state_bucket_name):
        raise ConfigurationError("state_bucket_name is invalid")
    boundary_prefix = f"arn:aws:iam::{environment.account_id}:policy/"
    if not environment.application_role_boundary_arn.startswith(boundary_prefix):
        raise ConfigurationError("application_role_boundary_arn must be in account_id")
    if environment.application_role_path != "/application/":
        raise ConfigurationError("application_role_path must be /application/")
    if environment.vpc_id is not None and not _VPC.fullmatch(environment.vpc_id):
        raise ConfigurationError("vpc_id must be null or an AWS VPC id")
    invalid_subnets = [value for value in environment.private_subnet_ids if not _SUBNET.fullmatch(value)]
    if invalid_subnets:
        raise ConfigurationError(f"invalid private subnet id: {invalid_subnets[0]}")
    if len(set(environment.private_subnet_ids)) != len(environment.private_subnet_ids):
        raise ConfigurationError("private_subnet_ids must not contain duplicates")
    _validate_ingress_cidrs(environment.ingress_cidr_blocks)
    _validate_internal_https(environment)


def _validate_internal_https(environment: Environment) -> None:
    if environment.hostname is not None and not _HOSTNAME.fullmatch(environment.hostname):
        raise ConfigurationError("hostname must be a lowercase fully qualified DNS name")
    if environment.target == "cbiit" and environment.hostname is not None:
        expected_hostname = _CBIIT_HOSTNAMES[environment.stage]
        if environment.hostname != expected_hostname:
            raise ConfigurationError(f"cbiit {environment.stage} hostname must be {expected_hostname}")
    if environment.certificate_arn is not None:
        prefix = f"arn:aws:acm:{environment.region}:{environment.account_id}:certificate/"
        certificate_id = environment.certificate_arn.removeprefix(prefix)
        if not environment.certificate_arn.startswith(prefix) or not _CERTIFICATE_ID.fullmatch(certificate_id):
            raise ConfigurationError("certificate_arn must be an ACM certificate in account_id and region")
    if environment.internal_https_enabled and environment.stage == "prod":
        raise ConfigurationError("internal_https_enabled is restricted to non-production environments")
    if environment.internal_https_enabled and not environment.ingress_cidr_blocks:
        raise ConfigurationError("internal HTTPS requires at least one ingress_cidr_blocks entry")
    if environment.internal_https_enabled and environment.hostname is None:
        raise ConfigurationError("internal HTTPS requires hostname")
    if environment.internal_https_enabled and environment.certificate_arn is None:
        raise ConfigurationError("internal HTTPS requires certificate_arn")


def _validate_ingress_cidrs(cidrs: tuple[str, ...]) -> None:
    for cidr in cidrs:
        try:
            network = ipaddress.ip_network(cidr, strict=True)
        except ValueError as exc:
            raise ConfigurationError(f"invalid ingress CIDR: {cidr}") from exc
        if network.version != 4:
            raise ConfigurationError(f"ingress CIDR must be IPv4: {cidr}")


def require_network(environment: Environment) -> None:
    if environment.vpc_id is None:
        raise ConfigurationError("runtime deployment is blocked until vpc_id is populated from the VPC ticket")
    if len(environment.private_subnet_ids) < 2:
        raise ConfigurationError("runtime deployment requires at least two private_subnet_ids")


def require_runtime(environment: Environment, digest: str) -> None:
    require_network(environment)
    if not _DIGEST.fullmatch(digest):
        raise ConfigurationError("runtime image digest must be sha256 followed by 64 lowercase hex characters")


def require_aws_subnets(environment: Environment, document: object) -> None:
    """Verify that AWS returned the exact private, multi-AZ subnet contract."""

    require_network(environment)
    root = _object(document, "AWS subnet response")
    raw_subnets = root.get("Subnets")
    if not isinstance(raw_subnets, list):
        raise ConfigurationError("AWS subnet response must contain a Subnets list")
    subnets = [_object(item, "AWS subnet") for item in raw_subnets]
    expected_ids = set(environment.private_subnet_ids)
    returned_ids = {item.get("SubnetId") for item in subnets}
    if returned_ids != expected_ids or len(subnets) != len(expected_ids):
        raise ConfigurationError("AWS did not return exactly the configured private subnets")
    if any(item.get("VpcId") != environment.vpc_id for item in subnets):
        raise ConfigurationError("every subnet must belong to the configured VPC")
    if any(item.get("State") != "available" for item in subnets):
        raise ConfigurationError("every subnet must be available")
    if any(item.get("MapPublicIpOnLaunch") is not False for item in subnets):
        raise ConfigurationError("the internal runtime requires private subnets")
    zones = {item.get("AvailabilityZone") for item in subnets}
    if None in zones or len(zones) < 2:
        raise ConfigurationError("private subnets must span at least two Availability Zones")


def require_aws_certificate(environment: Environment, document: object) -> None:
    """Verify that AWS returned the configured issued certificate and hostname coverage."""

    if environment.certificate_arn is None or environment.hostname is None:
        raise ConfigurationError("certificate verification requires certificate_arn and hostname")
    root = _object(document, "AWS certificate response")
    certificate = _object(root.get("Certificate"), "AWS certificate")
    if certificate.get("CertificateArn") != environment.certificate_arn:
        raise ConfigurationError("AWS did not return the configured certificate_arn")
    if certificate.get("Status") != "ISSUED":
        raise ConfigurationError("the configured certificate must have ISSUED status")
    names = {certificate.get("DomainName")}
    subject_alternative_names = certificate.get("SubjectAlternativeNames", [])
    if not isinstance(subject_alternative_names, list):
        raise ConfigurationError("AWS certificate SubjectAlternativeNames must be a list")
    names.update(subject_alternative_names)
    suffix = environment.hostname.split(".", maxsplit=1)[1]
    if environment.hostname not in names and f"*.{suffix}" not in names:
        raise ConfigurationError("the configured certificate does not cover hostname")


def _require_fields(document: dict[str, object]) -> None:
    extra = sorted(set(document) - _FIELDS)
    missing = sorted(_FIELDS - set(document))
    if extra or missing:
        details = []
        if extra:
            details.append(f"unsupported fields: {', '.join(extra)}")
        if missing:
            details.append(f"missing fields: {', '.join(missing)}")
        raise ConfigurationError("; ".join(details))


def _string(document: dict[str, object], key: str) -> str:
    value = document.get(key)
    if not isinstance(value, str) or not value:
        raise ConfigurationError(f"{key} must be a non-empty string")
    return value


def _optional_string(document: dict[str, object], key: str) -> str | None:
    value = document.get(key)
    if value is not None and (not isinstance(value, str) or not value):
        raise ConfigurationError(f"{key} must be null or a non-empty string")
    return value


def _strings(document: dict[str, object], key: str) -> tuple[str, ...]:
    value = document.get(key)
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ConfigurationError(f"{key} must be a list of strings")
    return tuple(value)


def _boolean(document: dict[str, object], key: str) -> bool:
    value = document.get(key)
    if not isinstance(value, bool):
        raise ConfigurationError(f"{key} must be a boolean")
    return value


def _object(value: object, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConfigurationError(f"{label} must be a JSON object")
    return {str(key): item for key, item in value.items()}


def _json(path: Path, label: str) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ConfigurationError(f"{label} does not exist: {path}") from exc
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ConfigurationError(f"{label} is unreadable: {path}") from exc


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("validate", "get", "tofu-vars", "verify-certificate", "verify-subnets"))
    parser.add_argument("path", type=Path)
    parser.add_argument("target")
    parser.add_argument("stage")
    parser.add_argument("value", nargs="?")
    parser.add_argument("image_digest", nargs="?")
    return parser


def _validate_action(
    environment: Environment,
    value: str | None,
    image_digest: str | None,
) -> None:
    if value == "network" and image_digest is None:
        require_network(environment)
    elif value == "runtime":
        require_runtime(environment, image_digest or "")
    elif value not in (None, "bootstrap") or image_digest is not None:
        raise ConfigurationError("validate accepts only bootstrap, network, or runtime IMAGE_DIGEST")


def _get_action(environment: Environment, field: str | None, extra: str | None) -> None:
    if extra is not None:
        raise ConfigurationError("get accepts exactly one field")
    values: dict[str, str | tuple[str, ...] | None] = {
        "account_id": environment.account_id,
        "certificate_arn": environment.certificate_arn,
        "hostname": environment.hostname,
        "private_subnet_ids": environment.private_subnet_ids,
        "region": environment.region,
        "state_bucket_name": environment.state_bucket_name,
        "state_key": environment.state_key,
        "vpc_id": environment.vpc_id,
    }
    if field not in values:
        raise ConfigurationError(f"unknown environment field: {field}")
    value = values[field]
    if value is None:
        raise ConfigurationError(f"environment field is not populated: {field}")
    if isinstance(value, tuple):
        print(*value, sep="\n")
    else:
        print(value)


def _tofu_vars_action(environment: Environment, mode: str | None, image_digest: str | None) -> None:
    if mode == "bootstrap" and image_digest is None:
        variables = environment.tofu_variables(runtime_enabled=False, image_digest=None)
    elif mode == "runtime" and image_digest is not None:
        require_runtime(environment, image_digest)
        variables = environment.tofu_variables(runtime_enabled=True, image_digest=image_digest)
    else:
        raise ConfigurationError("tofu-vars requires bootstrap or runtime IMAGE_DIGEST")
    print(json.dumps(variables, separators=(",", ":"), sort_keys=True))


def main(arguments: list[str]) -> int:
    try:
        args = _parser().parse_args(arguments)
        environment = load(args.path, args.target, args.stage)
        if args.action == "validate":
            _validate_action(environment, args.value, args.image_digest)
        elif args.action == "get":
            _get_action(environment, args.value, args.image_digest)
        elif args.action == "verify-subnets":
            if args.value is None or args.image_digest is not None:
                raise ConfigurationError("verify-subnets requires exactly one AWS response path")
            require_aws_subnets(environment, _json(Path(args.value), "AWS subnet response"))
        elif args.action == "verify-certificate":
            if args.value is None or args.image_digest is not None:
                raise ConfigurationError("verify-certificate requires exactly one AWS response path")
            require_aws_certificate(environment, _json(Path(args.value), "AWS certificate response"))
        else:
            _tofu_vars_action(environment, args.value, args.image_digest)
        return 0
    except ConfigurationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
