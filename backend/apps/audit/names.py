"""Names for the ids an audit event mentions (step 5.3).

The audit app sits below the apps whose records it describes, so it cannot look their names
up itself. Those apps (through `apps.reporting.audit_names`) register a resolver per kind of
id instead: `register("variant", fn)` where `fn(ids)` returns `{id: "Fanta 500ml"}`. A
missing resolver or id simply leaves the name out; the audit log never fails for want of a
name (the record may since have been renamed or never existed on this server)."""

_resolvers = {}
_context = []


def register(kind, resolver):
    _resolvers[kind] = resolver


def register_context(provider):
    """`provider()` returns values every sentence may use, such as the business's currency."""
    _context.append(provider)


def resolve(wanted):
    """`wanted` is {kind: set of ids}; returns {kind: {id: name}} (ids as strings)."""
    found = {}
    for kind, ids in wanted.items():
        ids = {str(i) for i in ids if i}
        resolver = _resolvers.get(kind)
        if not ids or resolver is None:
            found[kind] = {}
            continue
        found[kind] = {str(k): v for k, v in resolver(ids).items()}
    return found


def context():
    values = {}
    for provider in _context:
        values.update(provider())
    return values
