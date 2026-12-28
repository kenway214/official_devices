#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 ASCP OS Project
# SPDX-License-Identifier: Apache-2.0

from pathlib import Path

from ota_feed import ValidationError, load_json, validate_ota_feed


def validate_devices(root: Path) -> None:
    api = root / 'API'
    team = load_json(api / 'team.json')['team']
    members = {member['github'] for member in team if not member.get('former')}
    devices = {path.stem: load_json(path) for path in (api / 'devices').glob('*.json')}
    feeds = {path.stem: load_json(path) for path in (api / 'updater').glob('*.json')}

    for codename, device in devices.items():
        if device['codename'] != codename:
            raise ValidationError(f'{codename}: device codename does not match filename')
        if device['active']:
            if not device['maintainers'] or not set(device['maintainers']) <= members:
                raise ValidationError(f'{codename}: missing active maintainer')
            if codename not in feeds:
                raise ValidationError(f'{codename}: missing OTA feed')
            if not (api / 'updater/changelogs' / f'{codename}.md').is_file():
                raise ValidationError(f'{codename}: missing updater changelog')

    for codename, feed in feeds.items():
        if codename not in devices:
            raise ValidationError(f'{codename}: OTA feed has no device record')
        validate_ota_feed(feed)
        latest = max(feed, key=lambda update: update['datetime'])
        if devices[codename]['download_link'] != latest['files'][0]['url']:
            raise ValidationError(f'{codename}: device download link does not match latest OTA')


    for path in (api / 'updater/canary').glob('*.json'):
        codename = path.stem
        if codename not in devices:
            raise ValidationError(f'{codename}: Canary feed has no device record')
        feed = load_json(path)
        if feed == []:
            continue
        validate_ota_feed(feed)
        if not (api / 'updater/canary/changelogs' / f'{codename}.md').is_file():
            raise ValidationError(f'{codename}: missing Canary changelog')


if __name__ == '__main__':
    validate_devices(Path(__file__).resolve().parents[1])
    print('Device and OTA metadata validated')
