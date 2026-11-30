"""Shared display-name validation and stable, unique network hostnames."""
import re
import unicodedata
from wion_flash import require, mac


def names(value, address):
    address = mac(address)
    if value is None:
        return 'WiOn WeMo Plug', 'wion-' + address.replace(':', '')[-6:]
    friendly = value.strip()
    require(bool(friendly) and len(friendly.encode('utf-8')) <= 31,
            'Plug name must be 1..31 UTF-8 bytes (most names: 31 characters).')
    require(all(not unicodedata.category(c).startswith('C') for c in friendly),
            'Plug name cannot contain control or invisible formatting characters.')
    ascii_name = unicodedata.normalize('NFKD', friendly).encode('ascii', 'ignore').decode()
    prefix = re.sub(r'[^a-z0-9]+', '-', ascii_name.lower()).strip('-')[:24].rstrip('-') or 'wion'
    return friendly, prefix + '-' + address.replace(':', '')[-6:]
