# ADR-046: Free Mobile POS requires a one-time online sign-up

**Status:** Confirmed by product owner (30 Nov 2026)

## Problem
PRD §5.1A says "optional cloud account and synchronisation, according to the plan". An account-less, device-only mode would need a separate data mode, local-only entitlements and a device-to-cloud claim migration in the MVP.

## Decision
A one-time online registration creates the tenant, owner and device. Afterwards, sales work offline and sync when possible. How much cloud sync and backup the free plan includes is an entitlement setting (for example, limited or delayed sync), not a separate architecture.

## Impact
Device data always belongs to a cloud tenant, so "offline mobile to cloud migration" becomes ordinary sync (doc 06 §12).
