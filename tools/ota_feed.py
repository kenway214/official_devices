#!/usr/bin/env python3

# SPDX-FileCopyrightText: 2026 PixelOS
# SPDX-License-Identifier: Apache-2.0

"""Generate and validate PixelOS Updater metadata."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


OTA_METADATA_PATH = "META-INF/com/android/metadata"
REQUIRED_AB_FILES = {
    "payload_metadata.bin",
    "payload.bin",
    "payload_properties.txt",
}
OTA_KEYS = {"datetime", "files", "type", "version"}
OTA_OPTIONAL_KEYS = {"additional_images", "incremental"}
OTA_FILE_REQUIRED_KEYS = {
    "filename",
    "os_patch_level",
    "os_sdk_level",
    "sha256",
    "size",
    "url",
}
OTA_FILE_OPTIONAL_KEYS = {"ota_property_files"}
SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
MAX_JSON_BYTES = 1024 * 1024
MAX_METADATA_BYTES = 1024 * 1024


class ValidationError(ValueError):
    """Raised when generated or supplied metadata is unsafe or malformed."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValidationError(message)


def _is_integer(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _require_exact_keys(
    value: dict[str, Any],
    required: set[str],
    optional: set[str] | None = None,
    *,
    label: str,
) -> None:
    optional = optional or set()
    actual = set(value)
    missing = required - actual
    unknown = actual - required - optional
    _require(not missing, f"{label} is missing keys: {', '.join(sorted(missing))}")
    _require(not unknown, f"{label} has unknown keys: {', '.join(sorted(unknown))}")


def _require_https(url: Any, label: str) -> str:
    _require(isinstance(url, str) and bool(url), f"{label} must be a non-empty string")
    parsed = urlparse(url)
    _require(
        parsed.scheme.lower() == "https" and bool(parsed.netloc),
        f"{label} must be an absolute HTTPS URL",
    )
    _require(parsed.username is None and parsed.password is None, f"{label} must not contain credentials")
    return url


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_ota_metadata(artifact: Path) -> dict[str, str]:
    _require(artifact.is_file(), f"OTA artifact does not exist: {artifact}")
    try:
        with zipfile.ZipFile(artifact) as archive:
            info = archive.getinfo(OTA_METADATA_PATH)
            _require(info.file_size <= MAX_METADATA_BYTES, "OTA metadata exceeds the size limit")
            raw = archive.read(info)
    except (KeyError, zipfile.BadZipFile) as error:
        raise ValidationError(f"Unable to read {OTA_METADATA_PATH}: {error}") from error

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValidationError("OTA metadata is not valid UTF-8") from error

    metadata: dict[str, str] = {}
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        if not raw_line.strip():
            continue
        _require("=" in raw_line, f"Malformed OTA metadata line {line_number}")
        key, value = raw_line.split("=", 1)
        key = key.strip()
        _require(bool(key), f"Empty OTA metadata key on line {line_number}")
        _require(key not in metadata, f"Duplicate OTA metadata key: {key}")
        metadata[key] = value
    return metadata


def _metadata_value(metadata: dict[str, str], key: str) -> str:
    _require(key in metadata, f"OTA metadata is missing {key}")
    value = metadata[key].strip()
    _require(bool(value), f"OTA metadata value is blank: {key}")
    return value


def parse_ota_property_files(value: Any, package_size: int) -> dict[str, tuple[int, int]]:
    _require(isinstance(value, str) and bool(value.strip()), "ota_property_files must be non-empty")
    ranges: dict[str, tuple[int, int]] = {}
    for token in value.split(","):
        parts = [part.strip() for part in token.split(":", 2)]
        _require(len(parts) == 3, f"Malformed ota_property_files entry: {token}")
        name, offset_text, size_text = parts
        _require(bool(name), "ota_property_files contains an empty name")
        _require(name not in ranges, f"ota_property_files contains duplicate name: {name}")
        try:
            offset = int(offset_text)
            size = int(size_text)
        except ValueError as error:
            raise ValidationError(f"Invalid range for {name}") from error
        _require(offset >= 0 and size > 0, f"Invalid range for {name}")
        _require(offset + size <= package_size, f"Range for {name} exceeds package size")
        ranges[name] = (offset, size)

    # Non-A/B packages only list their metadata.
    if "payload.bin" in ranges:
        missing = REQUIRED_AB_FILES - set(ranges)
        _require(
            not missing,
            "ota_property_files is missing required entries: " + ", ".join(sorted(missing)),
        )
    return ranges


def _metadata_integer(metadata: dict[str, str], key: str) -> int:
    value = _metadata_value(metadata, key)
    try:
        result = int(value)
    except ValueError as error:
        raise ValidationError(f"OTA metadata value is not an integer: {key}") from error
    _require(result > 0, f"OTA metadata value must be positive: {key}")
    return result


def ota_file(artifact: Path, url: str, metadata: dict[str, str]) -> dict[str, Any]:
    _require_https(url, "OTA URL")
    package_size = artifact.stat().st_size
    _require(package_size > 0, "OTA artifact is empty")
    result = {
        "filename": artifact.name,
        "os_patch_level": _metadata_value(metadata, "post-security-patch-level"),
        "os_sdk_level": _metadata_integer(metadata, "post-sdk-level"),
        "sha256": sha256_file(artifact),
        "size": package_size,
        "url": url,
    }
    if "ota-property-files" in metadata:
        result["ota_property_files"] = metadata["ota-property-files"]
    return result


def verify_incremental(full: dict[str, str], incremental: dict[str, str]) -> None:
    for key in ("pre-device", "post-build", "post-build-incremental", "post-timestamp",
                "post-security-patch-level", "post-sdk-level"):
        _require(_metadata_value(full, key) == _metadata_value(incremental, key),
                 f"Incremental OTA destination differs in {key}")
    _metadata_value(incremental, "pre-build")
    _metadata_value(incremental, "pre-build-incremental")


def build_ota_feed(artifact: Path, url: str, version: str, *, device: str | None = None,
                   incremental: Path | None = None, incremental_url: str | None = None) -> list[dict[str, Any]]:
    _require(bool(version.strip()), "version must not be blank")
    _require((incremental is None) == (incremental_url is None), "Provide both incremental OTA and URL")
    metadata = read_ota_metadata(artifact)
    _require("pre-build" not in metadata and "pre-build-incremental" not in metadata,
             "The full OTA must not require a source build")
    if device is not None:
        devices = re.split(r"[|,]", _metadata_value(metadata, "pre-device"))
        _require(device in devices, f"OTA does not support {device}")
    update = {
        "datetime": _metadata_integer(metadata, "post-timestamp"),
        "files": [ota_file(artifact, url, metadata)],
        "type": "ci",
        "version": version.strip(),
    }
    if incremental is not None:
        delta_metadata = read_ota_metadata(incremental)
        verify_incremental(metadata, delta_metadata)
        update["incremental"] = [ota_file(incremental, incremental_url, delta_metadata)]
    feed = [update]
    validate_ota_feed(feed)
    return feed


def validate_file(file_value: Any, label: str) -> None:
    _require(isinstance(file_value, dict), f"{label} must be an object")
    _require_exact_keys(file_value, OTA_FILE_REQUIRED_KEYS, OTA_FILE_OPTIONAL_KEYS, label=label)
    for key in ("filename", "os_patch_level"):
        _require(isinstance(file_value[key], str) and bool(file_value[key].strip()),
                 f"{label}.{key} must not be blank")
    _require(_is_integer(file_value["os_sdk_level"]) and file_value["os_sdk_level"] > 0,
             f"{label}.os_sdk_level must be positive")
    _require(isinstance(file_value["sha256"], str) and bool(SHA256_RE.fullmatch(file_value["sha256"])),
             f"{label}.sha256 must be lowercase hexadecimal")
    _require(_is_integer(file_value["size"]) and file_value["size"] > 0,
             f"{label}.size must be positive")
    _require_https(file_value["url"], f"{label}.url")
    if "ota_property_files" in file_value:
        parse_ota_property_files(file_value["ota_property_files"], file_value["size"])


def validate_ota_feed(data: Any, artifact: Path | None = None, incremental: Path | None = None) -> None:
    _require(isinstance(data, list) and bool(data), "OTA feed must be a non-empty JSON array")
    for update_index, update in enumerate(data):
        label = f"update[{update_index}]"
        _require(isinstance(update, dict), f"{label} must be an object")
        _require_exact_keys(update, OTA_KEYS, OTA_OPTIONAL_KEYS, label=label)
        _require(_is_integer(update["datetime"]) and update["datetime"] > 0, f"{label}.datetime must be positive")
        _require(update["type"] == "ci", f"{label}.type must be ci")
        _require(isinstance(update["version"], str) and bool(update["version"].strip()), f"{label}.version must not be blank")
        files = update["files"]
        _require(isinstance(files, list) and len(files) == 1, f"{label}.files must contain exactly one file")
        full = files[0]
        validate_file(full, f"{label}.files[0]")
        if "incremental" in update:
            deltas = update["incremental"]
            _require(isinstance(deltas, list) and len(deltas) == 1, f"{label}.incremental must contain exactly one file")
            delta = deltas[0]
            validate_file(delta, f"{label}.incremental[0]")
            for key in ("os_sdk_level", "os_patch_level"):
                _require(full[key] == delta[key], f"Incremental OTA differs in {key}")
            for key in ("filename", "sha256", "url"):
                _require(full[key] != delta[key], f"Incremental OTA duplicates full OTA {key}")

    _require(incremental is None or artifact is not None, "Incremental comparison requires the full artifact")
    if artifact is not None:
        _require(len(data) == 1, "Artifact comparison requires exactly one update")
        update = data[0]
        full_metadata = read_ota_metadata(artifact)
        _require("pre-build" not in full_metadata and "pre-build-incremental" not in full_metadata,
                 "The full OTA must not require a source build")
        expected = ota_file(artifact, update["files"][0]["url"], full_metadata)
        _require(update["files"][0] == expected, "Full OTA file metadata does not match the artifact")
        _require(update["datetime"] == _metadata_integer(full_metadata, "post-timestamp"), "OTA datetime does not match metadata")
        if incremental is not None:
            _require("incremental" in update, "Feed is missing incremental OTA")
            delta_metadata = read_ota_metadata(incremental)
            verify_incremental(full_metadata, delta_metadata)
            expected = ota_file(incremental, update["incremental"][0]["url"], delta_metadata)
            _require(update["incremental"][0] == expected, "Incremental OTA file metadata does not match the artifact")


def load_json(path: Path, max_bytes: int = MAX_JSON_BYTES) -> Any:
    _require(path.is_file(), f"JSON file does not exist: {path}")
    _require(path.stat().st_size <= max_bytes, "JSON file exceeds the size limit")
    try:
        with path.open(encoding="utf-8") as stream:
            return json.load(stream)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValidationError(f"Invalid JSON: {error}") from error


def write_json(data: Any, output: str) -> None:
    rendered = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    if output == "-":
        sys.stdout.write(rendered)
    else:
        Path(output).write_text(rendered, encoding="utf-8")


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    generate_ota = subparsers.add_parser("generate-ota", help="generate one OTA feed entry")
    generate_ota.add_argument("artifact", type=Path)
    generate_ota.add_argument("--url", required=True)
    generate_ota.add_argument("--version", required=True)
    generate_ota.add_argument("--device")
    generate_ota.add_argument("--output", default="-")
    generate_ota.add_argument("--incremental", type=Path)
    generate_ota.add_argument("--incremental-url")

    validate_ota = subparsers.add_parser("validate-ota", help="validate an OTA feed")
    validate_ota.add_argument("feed", type=Path)
    validate_ota.add_argument("--artifact", type=Path)
    validate_ota.add_argument("--incremental", type=Path)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = create_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "generate-ota":
            write_json(
                build_ota_feed(args.artifact, args.url, args.version, device=args.device,
                               incremental=args.incremental, incremental_url=args.incremental_url),
                args.output,
            )
        elif args.command == "validate-ota":
            validate_ota_feed(load_json(args.feed), artifact=args.artifact, incremental=args.incremental)
        else:  # pragma: no cover - argparse enforces the command choices.
            parser.error(f"Unknown command: {args.command}")
    except (OSError, ValidationError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
