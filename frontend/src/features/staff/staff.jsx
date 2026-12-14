"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { Breadcrumbs } from "@/components/breadcrumbs";
import { FormError, FormField } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { AuditTrailLink } from "@/features/audit/audit-log";
import { useSync } from "@/features/sync/sync-provider";
import { errorMessage } from "@/lib/errors";
import { organisationApi } from "@/services/api/organisation";
import { sessionStore } from "@/services/api/session-store";
import { staffApi } from "@/services/api/staff";
import { twoStepApi } from "@/services/api/two-step";

import {
  isOwner,
  memberAbilities,
  newMemberBody,
  passwordProblem,
  scopeText,
  sortMembers,
  sortRoles,
  STATUS_TEXT,
} from "./staff-logic";

const selectClass = "h-10 rounded-lg border bg-card pl-3 text-sm shadow-xs";

function useAction(onDone) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async (action) => {
    setBusy(true);
    setError("");
    try {
      const result = await action();
      onDone?.(result);
      return true;
    } catch (err) {
      setError(errorMessage(err));
      return false;
    } finally {
      setBusy(false);
    }
  };
  return { run, error, busy, setError };
}

/**
 * Staff: who can sign in to this business, with which role and where. Owners and managers
 * add people, give a new password to someone who forgot theirs, and turn access off.
 * Online only. The server refuses giving anyone more than the person doing it has.
 */
export function Staff() {
  const { till, online } = useSync();
  const permissions = till.context?.permissions ?? [];
  const canAdd = permissions.includes("access_control.member.create");
  const [openId, setOpenId] = useState(null);
  const [data, setData] = useState({ loading: true });
  const [version, setVersion] = useState(0);
  const reload = useCallback(() => setVersion((v) => v + 1), []);

  useEffect(() => {
    if (!online) return undefined;
    let cancelled = false;
    Promise.all([
      staffApi.list(),
      staffApi.roles(),
      organisationApi.listBranches(),
      organisationApi.listRegisters(),
    ]).then(
      ([members, roles, branches, registers]) =>
        !cancelled && setData({ members: sortMembers(members), roles: sortRoles(roles), branches, registers }),
      (error) => !cancelled && setData({ error: errorMessage(error) }),
    );
    return () => {
      cancelled = true;
    };
  }, [online, version]);

  if (!online) {
    return (
      <section className="grid gap-2">
        <h1 className="text-2xl font-semibold sm:text-[1.75rem]">Staff</h1>
        <p className="text-sm text-muted-foreground">Connect to the server to see and change staff.</p>
      </section>
    );
  }
  if (data.error) return <FormError>{data.error}</FormError>;
  if (data.loading) return <p className="text-sm text-muted-foreground">Loading…</p>;

  const myId = sessionStore.getSession()?.membership_id;
  const me = data.members.find((m) => m.id === myId) ?? { id: myId, assignments: [] };
  const meOwner = isOwner(me, data.roles);
  // Only an owner may make someone an owner; others are not offered it.
  const ctx = meOwner ? data : { ...data, roles: data.roles.filter((r) => r.template_code !== "business_owner") };
  // `data.roles`, not `ctx.roles`: who is an owner must be known to everyone.
  const abilities = (member) => memberAbilities(member, { me, roles: data.roles, permissions });
  const open = data.members.find((m) => m.id === openId);

  if (open) {
    return (
      <MemberDetail
        member={open}
        ctx={ctx}
        isMe={open.id === myId}
        ownerOnly={!meOwner && isOwner(open, data.roles)}
        can={abilities(open)}
        onBack={() => setOpenId(null)}
        onDone={reload}
      />
    );
  }
  return (
    <section className="grid gap-4">
      <div>
        <h1 className="text-2xl font-semibold sm:text-[1.75rem]">Staff</h1>
        <p className="text-sm text-muted-foreground">
          Everyone who can sign in to this business. Each person has their own sign-in, so sales, refunds and
          approvals show who did them.
          {permissions.includes("access_control.role.view") && (
            <>
              {" "}
              <Link href="/roles/" className="underline underline-offset-4">
                What each role allows
              </Link>
            </>
          )}
        </p>
      </div>
      {canAdd && <AddStaff ctx={ctx} onDone={reload} />}
      <StaffTable members={data.members} ctx={ctx} myId={myId} abilities={abilities} onOpen={setOpenId} onDone={reload} />
    </section>
  );
}

function rolesText(member, ctx) {
  if (member.assignments.length === 0) return "No role: cannot do anything";
  return member.assignments
    .map((a) => `${a.role_name}, ${scopeText(a, ctx.branches, ctx.registers)}`)
    .join("; ");
}

const pausedText = (member) =>
  `Paused until ${new Date(member.paused_until).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} (too many wrong passwords)`;

const pill = "w-fit rounded-full px-2 py-0.5 text-xs font-medium";
const warnPill = `${pill} bg-highlight/20 text-highlight-foreground dark:text-highlight`;

function StatusPills({ member }) {
  return (
    <span className="flex flex-wrap items-center gap-1">
      <span className={member.status === "active" ? `${pill} bg-success/12 text-success` : warnPill}>
        {STATUS_TEXT[member.status] ?? member.status}
      </span>
      {member.paused_until && <span className={warnPill}>{pausedText(member)}</span>}
    </span>
  );
}

/** Turn a person's access off or on. Off signs them out at once, so it asks first. */
function setAccess(member) {
  const off = member.status === "active";
  const name = member.user.display_name || "this person";
  if (off && !window.confirm(`Turn off access for ${name}? They are signed out on every device at once.`)) return null;
  return () => staffApi.setStatus(member.id, off ? "suspended" : "active");
}

/** One row a person. The row opens their page; the last column holds the quick actions. */
function StaffTable({ members, ctx, myId, abilities, onOpen, onDone }) {
  const action = useAction(onDone);
  return (
    <div className="grid gap-2">
      <FormError>{action.error}</FormError>
      <div className="overflow-x-auto rounded-xl border bg-card shadow-card">
        <table className="w-full text-left text-sm" aria-label="Staff">
          <thead>
            <tr>
              <th scope="col">Name</th>
              <th scope="col" className="hidden md:table-cell">Role and where</th>
              <th scope="col" className="hidden sm:table-cell">Status</th>
              <th scope="col" className="text-right">Actions</th>
            </tr>
          </thead>
          <tbody>
            {members.map((member) => {
              const can = abilities(member);
              const name = member.user.display_name || "Unnamed";
              const contact = [member.user.phone, member.user.email].filter(Boolean).join(", ");
              return (
                <tr
                  key={member.id}
                  className="cursor-pointer align-top"
                  // The name is the keyboard way in; the rest of the row is a bigger target.
                  onClick={(e) => !e.target.closest("a, button") && onOpen(member.id)}
                >
                  <td className="max-w-0 min-w-40 sm:max-w-none">
                    <button
                      type="button"
                      onClick={() => onOpen(member.id)}
                      className="cursor-pointer text-left font-medium underline-offset-4 hover:underline"
                    >
                      {name}
                    </button>{" "}
                    {member.id === myId && <span className="text-muted-foreground">(you)</span>}
                    <span className="block text-muted-foreground [overflow-wrap:anywhere]">{contact}</span>
                    <span className="mt-1 block md:hidden">{rolesText(member, ctx)}</span>
                    <span className="mt-1 block sm:hidden">
                      <StatusPills member={member} />
                    </span>
                  </td>
                  <td className="hidden md:table-cell">{rolesText(member, ctx)}</td>
                  <td className="hidden sm:table-cell">
                    <StatusPills member={member} />
                    {member.two_step && (
                      <span className="mt-1 block text-xs text-muted-foreground">Two-step sign-in on</span>
                    )}
                  </td>
                  <td>
                    <span className="flex flex-wrap items-center justify-end gap-1">
                      <Button variant="outline" size="sm" aria-label={`Open ${name}`} onClick={() => onOpen(member.id)}>
                        Open
                      </Button>
                      {can.unpause && (
                        <Button
                          variant="outline"
                          size="sm"
                          className="hidden lg:inline-flex"
                          disabled={action.busy}
                          onClick={() => action.run(() => staffApi.unpause(member.id))}
                        >
                          Let them sign in now
                        </Button>
                      )}
                      {can.edit && (
                        <Button
                          variant="ghost"
                          size="sm"
                          className="hidden lg:inline-flex"
                          disabled={action.busy}
                          onClick={() => {
                            const change = setAccess(member);
                            if (change) action.run(change);
                          }}
                        >
                          {member.status === "active" ? "Turn off access" : "Turn access back on"}
                        </Button>
                      )}
                    </span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/** One person: their access, their history and everything that can be done for them. */
function MemberDetail({ member, ctx, isMe, ownerOnly, can, onBack, onDone }) {
  const { user } = member;
  const name = user.display_name || "Unnamed";
  const active = member.status === "active";
  return (
    <section className="grid gap-4" aria-labelledby="member-heading">
      <Breadcrumbs items={[{ label: "Staff", onClick: onBack }, { label: name }]} />
      <div className="grid gap-1">
        <h1 id="member-heading" className="text-2xl font-semibold sm:text-[1.75rem]">
          {name} {isMe && <span className="text-base font-normal text-muted-foreground">(you)</span>}
        </h1>
        <p className="text-sm text-muted-foreground [overflow-wrap:anywhere]">
          {[user.phone, user.email].filter(Boolean).join(", ")}
        </p>
      </div>
      <div className="grid gap-2 rounded-xl border bg-card p-4 text-sm shadow-card">
        <p>{rolesText(member, ctx)}</p>
        <StatusPills member={member} />
        {member.two_step && <p className="text-muted-foreground">Two-step sign-in on</p>}
        <p className="flex flex-wrap gap-3">
          <AuditTrailLink actor={member.id} label={`What ${user.display_name || "this person"} did`}>
            What they did
          </AuditTrailLink>
          <AuditTrailLink
            targetType={["membership", "user"]}
            targetId={[member.id, user.id]}
            label={`Changes to ${user.display_name || "this person"}'s access`}
          >
            Changes to their access
          </AuditTrailLink>
        </p>
      </div>
      {isMe && (
        <p className="text-sm text-muted-foreground">
          Change your own password in{" "}
          <Link href="/settings/" className="underline underline-offset-4">
            Settings
          </Link>
          .
        </p>
      )}
      {ownerOnly && !isMe && <p className="text-sm text-muted-foreground">Only an owner can change an owner.</p>}
      {can.any && (
        <div className="grid gap-4 md:grid-cols-2">
          {can.edit && (
            <Panel>
              <Roles member={member} ctx={ctx} onDone={onDone} />
              <AddRole member={member} ctx={ctx} onDone={onDone} />
            </Panel>
          )}
          <div className="grid content-start gap-4">
            {can.unpause && (
              <Panel>
                <LiftPause member={member} onDone={onDone} />
              </Panel>
            )}
            {can.edit && active && (
              <Panel>
                <NewPassword member={member} />
              </Panel>
            )}
            {can.resetTwoStep && (
              <Panel>
                <ResetTwoStep member={member} onDone={onDone} />
              </Panel>
            )}
            {can.edit && (
              <Panel>
                <Access member={member} onDone={onDone} />
              </Panel>
            )}
          </div>
        </div>
      )}
    </section>
  );
}

function Panel({ children }) {
  return <div className="grid content-start gap-4 rounded-xl border bg-card p-4 shadow-card">{children}</div>;
}

function Roles({ member, ctx, onDone }) {
  const action = useAction(onDone);
  return (
    <div className="grid gap-2">
      <h3 className="text-sm font-medium">Roles</h3>
      <ul className="grid gap-1">
        {member.assignments.map((a) => (
          <li key={a.id} className="flex items-center justify-between gap-2 text-sm">
            <span>
              {a.role_name}, {scopeText(a, ctx.branches, ctx.registers)}
            </span>
            <Button
              variant="ghost"
              size="sm"
              disabled={action.busy}
              onClick={() => action.run(() => staffApi.removeRole(member.id, a.id))}
            >
              Remove
            </Button>
          </li>
        ))}
      </ul>
      <FormError>{action.error}</FormError>
    </div>
  );
}

/** Role and where it applies: the whole business, some branches or some tills. */
function RoleFields({ idPrefix, ctx, value, onChange }) {
  const pick = (id) => {
    const ids = value.scopeIds.includes(id) ? value.scopeIds.filter((x) => x !== id) : [...value.scopeIds, id];
    onChange({ ...value, scopeIds: ids });
  };
  const places = value.scopeType === "branch" ? ctx.branches : value.scopeType === "register" ? ctx.registers : [];
  return (
    <>
      <div className="grid gap-1.5">
        <Label htmlFor={`${idPrefix}-role`}>Role</Label>
        <select
          id={`${idPrefix}-role`}
          className={selectClass}
          value={value.role}
          onChange={(e) => onChange({ ...value, role: e.target.value })}
        >
          <option value="">Choose a role…</option>
          {ctx.roles.map((r) => (
            <option key={r.id} value={r.id}>
              {r.name}
            </option>
          ))}
        </select>
        {value.role && (
          <p className="text-xs text-muted-foreground">{ctx.roles.find((r) => r.id === value.role)?.description}</p>
        )}
      </div>
      <fieldset className="grid gap-1.5">
        <legend className="mb-1 text-sm font-medium">Where</legend>
        {[
          ["business", "The whole business"],
          ["branch", "Some branches"],
          ["register", "Some tills"],
        ].map(([type, text]) => (
          <label key={type} className="flex items-center gap-2 text-sm">
            <input
              type="radio"
              name={`${idPrefix}-scope`}
              checked={value.scopeType === type}
              onChange={() => onChange({ ...value, scopeType: type, scopeIds: [] })}
            />
            {text}
          </label>
        ))}
        {places.length > 0 && (
          <div className="ml-6 grid gap-1">
            {places.map((p) => (
              <label key={p.id} className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={value.scopeIds.includes(p.id)} onChange={() => pick(p.id)} />
                {p.name}
              </label>
            ))}
          </div>
        )}
      </fieldset>
    </>
  );
}

const EMPTY_ROLE = { role: "", scopeType: "business", scopeIds: [] };

function AddStaff({ ctx, onDone }) {
  const [open, setOpen] = useState(false);
  const [fields, setFields] = useState({ name: "", identifier: "", password: "", repeat: "" });
  const [role, setRole] = useState(EMPTY_ROLE);
  const [added, setAdded] = useState("");
  const action = useAction(onDone);
  const set = (key) => (e) => setFields((f) => ({ ...f, [key]: e.target.value }));

  async function submit(event) {
    event.preventDefault();
    setAdded("");
    const { body, error } = newMemberBody({ ...fields, ...role });
    if (error) return action.setError(error);
    if (await action.run(() => staffApi.add(body))) {
      setAdded(`${body.display_name} can now sign in with ${body.phone || body.email} and the password you chose.`);
      setFields({ name: "", identifier: "", password: "", repeat: "" });
      setRole(EMPTY_ROLE);
      setOpen(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Add a person</CardTitle>
        <CardDescription>
          They sign in with their phone number or email and the password you set here. Tell them the password; they can
          change it in Settings.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3">
        {added && (
          <p role="status" className="text-sm text-success">
            {added}
          </p>
        )}
        {!open ? (
          <Button className="w-fit" onClick={() => setOpen(true)}>
            Add a person
          </Button>
        ) : (
          <form onSubmit={submit} className="grid max-w-md gap-3">
            <FormField id="staff-name" label="Name" value={fields.name} onChange={set("name")} autoComplete="off" />
            <FormField
              id="staff-identifier"
              label="Phone number or email"
              value={fields.identifier}
              onChange={set("identifier")}
              autoComplete="off"
              hint="If they already have an account (for example at another business), they keep their own password."
            />
            <FormField
              id="staff-password"
              label="Password"
              type="password"
              value={fields.password}
              onChange={set("password")}
              autoComplete="new-password"
              hint="At least 10 characters, not only numbers."
            />
            <FormField
              id="staff-repeat"
              label="The same password again"
              type="password"
              value={fields.repeat}
              onChange={set("repeat")}
              autoComplete="new-password"
            />
            <RoleFields idPrefix="staff-new" ctx={ctx} value={role} onChange={setRole} />
            <FormError>{action.error}</FormError>
            <div className="flex gap-2">
              <Button type="submit" disabled={action.busy}>
                {action.busy ? "Adding…" : "Add"}
              </Button>
              <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
                Cancel
              </Button>
            </div>
          </form>
        )}
      </CardContent>
    </Card>
  );
}

function AddRole({ member, ctx, onDone }) {
  const [role, setRole] = useState(EMPTY_ROLE);
  const action = useAction(() => {
    setRole(EMPTY_ROLE);
    onDone();
  });
  async function submit(event) {
    event.preventDefault();
    if (!role.role) return action.setError("Choose a role.");
    if (role.scopeType !== "business" && role.scopeIds.length === 0) return action.setError("Choose where.");
    await action.run(() =>
      staffApi.addRole(member.id, { role: role.role, scope_type: role.scopeType, scope_ids: role.scopeIds }),
    );
  }
  return (
    <form onSubmit={submit} className="grid max-w-md gap-3">
      <h3 className="text-sm font-medium">Give another role</h3>
      <RoleFields idPrefix={`staff-${member.id}`} ctx={ctx} value={role} onChange={setRole} />
      <FormError>{action.error}</FormError>
      <Button type="submit" variant="outline" className="w-fit" disabled={action.busy}>
        Add role
      </Button>
    </form>
  );
}

/** Step 5.6: too many wrong passwords; they can wait 15 minutes, or be let in now. */
function LiftPause({ member, onDone }) {
  const action = useAction(onDone);
  return (
    <div className="grid max-w-md gap-2">
      <h3 className="text-sm font-medium">Paused after wrong passwords</h3>
      <p className="text-sm text-muted-foreground">
        Someone typed the wrong password 10 times in a row, so signing in waits 15 minutes. If it was them, let them
        sign in now. If not, consider giving them a new password.
      </p>
      <FormError>{action.error}</FormError>
      <Button
        type="button"
        variant="outline"
        className="w-fit"
        disabled={action.busy}
        onClick={() => action.run(() => staffApi.unpause(member.id))}
      >
        Let them sign in now
      </Button>
    </div>
  );
}

/** Step 5.5: they lost their phone (and their recovery codes). */
function ResetTwoStep({ member, onDone }) {
  const action = useAction(onDone);
  const name = member.user.display_name || "this person";
  async function reset() {
    const ok = window.confirm(
      `Turn off two-step sign-in for ${name}? They sign in with their password and set it up again. Do this only after checking it is really them.`,
    );
    if (ok) await action.run(() => twoStepApi.resetFor(member.id));
  }
  return (
    <div className="grid max-w-md gap-2">
      <h3 className="text-sm font-medium">Lost their phone?</h3>
      <p className="text-sm text-muted-foreground">
        If they have no recovery codes left, turn off their two-step sign-in so they can set it up again.
      </p>
      <FormError>{action.error}</FormError>
      <Button type="button" variant="outline" className="w-fit" disabled={action.busy} onClick={reset}>
        Turn off two-step sign-in
      </Button>
    </div>
  );
}

function NewPassword({ member }) {
  const [password, setPassword] = useState("");
  const [repeat, setRepeat] = useState("");
  const [done, setDone] = useState("");
  const action = useAction();
  async function submit(event) {
    event.preventDefault();
    setDone("");
    const problem = passwordProblem(password, repeat);
    if (problem) return action.setError(problem);
    if (await action.run(() => staffApi.setPassword(member.id, password))) {
      setPassword("");
      setRepeat("");
      setDone("Saved. They were signed out on every device; they sign in again with the new password.");
    }
  }
  return (
    <form onSubmit={submit} className="grid max-w-md gap-3">
      <h3 className="text-sm font-medium">Forgot their password?</h3>
      <FormField
        id={`pw-${member.id}`}
        label="New password"
        type="password"
        value={password}
        onChange={(e) => setPassword(e.target.value)}
        autoComplete="new-password"
      />
      <FormField
        id={`pw2-${member.id}`}
        label="The same password again"
        type="password"
        value={repeat}
        onChange={(e) => setRepeat(e.target.value)}
        autoComplete="new-password"
      />
      <FormError>{action.error}</FormError>
      {done && (
        <p role="status" className="text-sm text-success">
          {done}
        </p>
      )}
      <Button type="submit" variant="outline" className="w-fit" disabled={action.busy}>
        Set new password
      </Button>
    </form>
  );
}

function Access({ member, onDone }) {
  const action = useAction(onDone);
  const active = member.status === "active";
  return (
    <div className="grid gap-2">
      <h3 className="text-sm font-medium">Access</h3>
      <p className="text-sm text-muted-foreground">
        {active
          ? "Turning access off signs them out on every device at once. Their sales and records stay."
          : "They cannot sign in. Turn access back on to let them."}
      </p>
      <FormError>{action.error}</FormError>
      <Button
        variant={active ? "destructive" : "outline"}
        className="w-fit"
        disabled={action.busy}
        onClick={() => action.run(() => staffApi.setStatus(member.id, active ? "suspended" : "active"))}
      >
        {active ? "Turn off access" : "Turn access back on"}
      </Button>
    </div>
  );
}

/** Settings card: change my own password. Other devices are signed out; this one stays. */
export function MyPasswordCard() {
  const [current, setCurrent] = useState("");
  const [password, setPassword] = useState("");
  const [repeat, setRepeat] = useState("");
  const [done, setDone] = useState("");
  const action = useAction();
  async function submit(event) {
    event.preventDefault();
    setDone("");
    const problem = passwordProblem(password, repeat);
    if (problem) return action.setError(problem);
    if (await action.run(() => staffApi.changeMyPassword(current, password))) {
      setCurrent("");
      setPassword("");
      setRepeat("");
      setDone("Password changed. Your other devices were signed out; this one stays signed in.");
    }
  }
  return (
    <Card>
      <CardHeader>
        <CardTitle>My password</CardTitle>
        <CardDescription>Change the password you sign in with.</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={submit} className="grid max-w-xs gap-3">
          <FormField
            id="my-current-password"
            label="Current password"
            type="password"
            value={current}
            onChange={(e) => setCurrent(e.target.value)}
            autoComplete="current-password"
          />
          <FormField
            id="my-new-password"
            label="New password"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="new-password"
            hint="At least 10 characters, not only numbers."
          />
          <FormField
            id="my-new-password-again"
            label="The same password again"
            type="password"
            value={repeat}
            onChange={(e) => setRepeat(e.target.value)}
            autoComplete="new-password"
          />
          <FormError>{action.error}</FormError>
          {done && (
            <p role="status" className="text-sm text-success">
              {done}
            </p>
          )}
          <Button type="submit" className="w-fit" disabled={action.busy}>
            Change password
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}
