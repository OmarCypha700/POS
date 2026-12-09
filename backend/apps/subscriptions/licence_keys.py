"""The control centre's licence public keys, shipped with the app (ADR-057).

`{kid: raw Ed25519 public key, base64}`, printed by the control centre's
`manage.py licence_key public`. The private keys never leave the control centre's server.

EMPTY until the production signing key is made on that server (step 8.5). While it is empty,
licences are off everywhere (LICENCE_MODE "off"): local servers keep the plan their installer
set, exactly as before. The release that adds the first key switches local servers and
dedicated installations to licences.

Rotation: add the next key here in a release, then start signing with it in the control
centre (`licence_key add`); drop a key two releases after it stopped signing.

This module is plain Python on purpose: the settings read it before Django starts.
"""

PUBLIC_KEYS = {}
