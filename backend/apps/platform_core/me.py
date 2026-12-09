"""Extra sections of the "who am I" answer (/api/v1/auth/me) that belong to higher modules.

accounts sits below most business modules, so it cannot ask them directly. A module
registers a section at start-up (dependency inversion, like the policy evaluator); the till
caches the whole answer so it knows these settings offline.
"""

_sections = {}


def register_section(key, provider):
    """`provider(membership, device)` returns JSON-ready data for `key`."""
    _sections[key] = provider


def sections(membership, device):
    return {key: provider(membership, device) for key, provider in sorted(_sections.items())}
