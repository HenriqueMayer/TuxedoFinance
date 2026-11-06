# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Versioned instructions are application code, never financial record text.

Version 7 is the persona of 2.0.0 (docs/v2/assistant.md#persona-and-instructions).
The texts of versions 1 to 6 were removed with the version 1 assistant; they
stay in Git history at commit 7d09d22.
"""
from pathlib import Path

INSTRUCTIONS_VERSION = 7
SUPPORTED_INSTRUCTIONS_VERSIONS = (7,)


def load_instructions(version=INSTRUCTIONS_VERSION):
    """Return the template text of one instructions version."""
    if version not in SUPPORTED_INSTRUCTIONS_VERSIONS:
        raise ValueError('Unsupported assistant instructions version.')
    return (Path(__file__).parent / f'v{version}' / 'system.txt').read_text(encoding='utf-8')
