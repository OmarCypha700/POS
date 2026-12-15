/**
 * Pure rules for Settings → Features (doc 27 §5.5). The server decides what may change and
 * says why not; this only turns its answer into what the row shows.
 */

/** For an on/off row: { checked, disabled, note }. */
export function featureRow(feature) {
  const checked = feature.on;
  if (!feature.allowed) {
    const note = feature.plan_needed
      ? `Included from the ${feature.plan_needed} plan.`
      : "Your plan doesn't include this.";
    return { checked, disabled: true, note };
  }
  if (feature.on && feature.blockers.length) {
    return { checked, disabled: true, note: `Can't be turned off yet. ${feature.blockers.join(" ")}` };
  }
  if (!feature.on && feature.turn_on_first.length) {
    return { checked, disabled: true, note: `Turn on ${feature.turn_on_first.join(" and ")} first.` };
  }
  return { checked, disabled: false, note: "" };
}

/** Till shifts keep three choices: the plan's default, on or off. */
export function shiftsValue(choice) {
  if (choice === true) return "on";
  return choice === false ? "off" : "default";
}

export function shiftsChoice(value) {
  return value === "default" ? null : value === "on";
}

/**
 * What a business type suggests changing, for the owner to confirm (doc 27 §5.4). Shifts and
 * modules the plan lacks are left out; one that can't be turned off now is listed in `kept`,
 * because the server applies a change all together or not at all.
 */
export function suggestion(features, startsOff) {
  const on = [];
  const off = [];
  const kept = [];
  for (const feature of features) {
    if (feature.key === "shifts" || !feature.allowed) continue;
    const wanted = !startsOff.includes(feature.key);
    if (feature.on === wanted) continue;
    if (wanted) on.push(feature);
    else if (feature.blockers.length) kept.push(feature);
    else off.push(feature);
  }
  const changes = {};
  for (const feature of on) changes[feature.key] = true;
  for (const feature of off) changes[feature.key] = false;
  return { on, off, kept, changes };
}
