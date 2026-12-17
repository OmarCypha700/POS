"use client";

import { TableScreenSkeleton } from "@/components/skeleton-screens";
import Link from "next/link";
import { Copy, Eye, Pencil, TriangleAlert } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { DataTable } from "@/components/data-table";
import { FormError, FormField } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { scopeText, sortRoles } from "@/features/staff/staff-logic";
import { useSync } from "@/features/sync/sync-provider";
import { errorMessage } from "@/lib/errors";
import { organisationApi } from "@/services/api/organisation";
import { rolesApi } from "@/services/api/roles";
import { staffApi } from "@/services/api/staff";

import {
  canTick,
  copyName,
  deleteProblem,
  DISCOUNT,
  groupPermissions,
  holders,
  limitText,
  parseLimit,
  peopleText,
  permissionChanges,
  POWERFUL,
  roleSummary,
} from "./roles-logic";

const badge = "w-fit rounded-full px-2 py-0.5 text-xs font-medium";

function useAction(onDone) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async (action) => {
    setBusy(true);
    setError("");
    try {
      const result = await action();
      await onDone?.(result);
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
 * Roles (step 5.1): what each role allows and who has it. The built-in roles are read-only;
 * copy one to make your own, change it, and delete it when nobody has it. Online only. The
 * server refuses anything beyond what the person doing it has.
 */
export function Roles() {
  const { till, online } = useSync();
  const mine = till.context?.permissions ?? [];
  const can = {
    create: mine.includes("access_control.role.create"),
    edit: mine.includes("access_control.role.edit"),
    limit: mine.includes("approvals.policy.manage"),
    people: mine.includes("access_control.member.view"),
    mine,
  };
  const [data, setData] = useState({ loading: true });
  const [version, setVersion] = useState(0);
  const [editing, setEditing] = useState(null);
  const reload = useCallback(() => setVersion((v) => v + 1), []);

  useEffect(() => {
    if (!online) return undefined;
    let cancelled = false;
    const none = Promise.resolve([]);
    Promise.all([
      rolesApi.list(),
      rolesApi.permissions(),
      can.people ? staffApi.list() : none,
      can.people ? organisationApi.listBranches() : none,
      can.people ? organisationApi.listRegisters() : none,
    ]).then(
      ([roles, catalogue, members, branches, registers]) =>
        !cancelled && setData({ roles: sortRoles(roles), catalogue, members, branches, registers }),
      (error) => !cancelled && setData({ error: errorMessage(error) }),
    );
    return () => {
      cancelled = true;
    };
  }, [online, version, can.people]);

  if (!online) {
    return (
      <section className="grid gap-2">
        <h1 className="text-2xl font-semibold sm:text-[1.75rem]">Roles</h1>
        <p className="text-sm text-muted-foreground">Connect to the server to see and change roles.</p>
      </section>
    );
  }
  if (data.error) return <FormError>{data.error}</FormError>;
  if (data.loading) return <TableScreenSkeleton buttons={1} columns={3} />;

  const builtIn = data.roles.filter((r) => r.is_template);
  const custom = data.roles.filter((r) => !r.is_template);
  const where = (a) => scopeText(a, data.branches, data.registers);
  const tableProps = {
    data,
    can,
    where,
    editing,
    onEdit: setEditing,
    onDone: reload,
    onCopied: (id) => {
      setEditing(id);
      reload();
    },
  };
  return (
    <section className="grid gap-4">
      <div>
        <h1 className="text-2xl font-semibold sm:text-[1.75rem]">Roles</h1>
        <p className="text-sm text-muted-foreground">
          A role says what someone may do. You give people roles in Staff, for the whole business, some branches or some
          tills. The built-in roles cannot be changed: copy one to make a role that fits your shop.
        </p>
      </div>
      <div className="grid gap-2">
        <h2 className="text-lg font-semibold">Your roles</h2>
        {custom.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            None yet. {can.create ? "Copy a built-in role below to start one." : ""}
          </p>
        ) : (
          <RoleTable label="Your roles" roles={custom} {...tableProps} />
        )}
      </div>
      <div className="grid gap-2">
        <h2 className="text-lg font-semibold">Built-in roles</h2>
        <RoleTable label="Built-in roles" roles={builtIn} {...tableProps} />
      </div>
    </section>
  );
}

const flipped = (set, id) => {
  const next = new Set(set);
  if (!next.delete(id)) next.add(id);
  return next;
};

function RoleTable({ label, roles, data, can, where, editing, onEdit, onDone, onCopied }) {
  const [showing, setShowing] = useState(() => new Set());
  const [copying, setCopying] = useState(() => new Set());
  return (
    <DataTable
      label={label}
      columns={[
        {
          id: "role",
          header: "Role",
          className: "w-full min-w-32 [overflow-wrap:anywhere]",
          sortValue: (role) => role.name,
          cell: (role) => (
            <>
              <span className="font-medium">{role.name}</span>
              {role.description && <span className="block text-muted-foreground">{role.description}</span>}
              <span className="block text-xs text-muted-foreground md:hidden">
                {peopleText(role.people)}, {limitText(role)}
              </span>
              {role.new_permissions.length > 0 && (
                <span className={`${badge} mt-1 block bg-highlight/20 text-highlight-foreground dark:text-highlight`}>
                  {role.new_permissions.length} new since you made this role
                </span>
              )}
            </>
          ),
        },
        {
          id: "people",
          header: "Who has it",
          hideBelow: "md",
          sortValue: (role) => role.people,
          cell: (role) => peopleText(role.people),
        },
        { id: "limit", header: "Discounts", hideBelow: "md", cell: (role) => limitText(role) },
      ]}
      rows={roles}
      rowKey={(role) => role.id}
      actions={(role) =>
        [
          {
            label: "What it allows", name: `What ${role.name} allows`, icon: Eye, primary: true,
            active: showing.has(role.id), onClick: () => setShowing((s) => flipped(s, role.id)),
          },
          can.create && !role.grants_all && {
            label: "Copy", name: `Copy ${role.name}`, icon: Copy,
            active: copying.has(role.id), onClick: () => setCopying((s) => flipped(s, role.id)),
          },
          can.edit && !role.is_template && {
            label: "Change", name: `Change ${role.name}`, icon: Pencil,
            active: editing === role.id, onClick: () => onEdit(editing === role.id ? null : role.id),
          },
        ].filter(Boolean)
      }
      panel={(role) => {
        const copy = copying.has(role.id);
        const show = showing.has(role.id);
        const edit = editing === role.id;
        if (!copy && !show && !edit) return null;
        return (
          <div role="group" aria-label={role.name} className="grid gap-3 text-sm">
            {copy && (
              <CopyRole
                role={role}
                roles={data.roles}
                onCopied={(id) => {
                  setCopying((s) => flipped(s, role.id));
                  onCopied(id);
                }}
              />
            )}
            {show && <Allows role={role} catalogue={data.catalogue} people={can.people ? holders(role, data.members, where) : null} />}
            {edit && (
              <div className="grid gap-4">
                <EditRole role={role} data={data} can={can} onDone={onDone} />
                <DeleteRole role={role} members={data.members} canCheck={can.people} onDone={onDone} />
              </div>
            )}
          </div>
        );
      }}
    />
  );
}

function Allows({ role, catalogue, people }) {
  return (
    <div className="grid gap-3 text-sm">
      {role.grants_all ? (
        <p>Everything, including anything added to the system later. Only an owner can give this role.</p>
      ) : role.permissions.length === 0 ? (
        <p>Nothing yet.</p>
      ) : (
        roleSummary(role, catalogue).map((group) => (
          <div key={group.module} className="grid gap-0.5">
            <h3 className="font-medium">{group.label}</h3>
            <ul className="ml-4 list-disc">
              {group.permissions.map((p) => (
                <li key={p.code}>
                  {p.description}
                  {p.switched_off && (
                    <span className="text-muted-foreground"> (off for this business)</span>
                  )}
                </li>
              ))}
            </ul>
          </div>
        ))
      )}
      {people && (
        <div className="grid gap-0.5">
          <h3 className="font-medium">Who has it</h3>
          {people.length === 0 ? (
            <p className="text-muted-foreground">Nobody.</p>
          ) : (
            <ul className="ml-4 list-disc">
              {people.map((p) => (
                <li key={p.id}>
                  {p.name}, {p.where}
                  {!p.active && <span className="text-muted-foreground"> (access turned off)</span>}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

function CopyRole({ role, roles, onCopied }) {
  const [name, setName] = useState(() => copyName(roles, role.name));
  const action = useAction((made) => onCopied(made.id));
  async function submit(event) {
    event.preventDefault();
    if (!name.trim()) return action.setError("Give the new role a name.");
    await action.run(() => rolesApi.copy(role.id, name.trim()));
  }
  return (
    <form onSubmit={submit} className="grid max-w-md gap-3">
      <FormField
        id={`copy-${role.id}`}
        label="Name of the new role"
        value={name}
        onChange={(e) => setName(e.target.value)}
        autoComplete="off"
        hint={`It starts with everything ${role.name} allows, and its discount limit. Then change it.`}
      />
      <FormError>{action.error}</FormError>
      <Button type="submit" className="w-fit" disabled={action.busy}>
        {action.busy ? "Copying…" : "Make the copy"}
      </Button>
    </form>
  );
}

function EditRole({ role, data, can, onDone }) {
  const [name, setName] = useState(role.name);
  const [description, setDescription] = useState(role.description ?? "");
  const [ticked, setTicked] = useState(() => new Set(role.permissions));
  // A discount ticked anew starts at 0% (as the server does), never at "no limit".
  const [limit, setLimit] = useState(() =>
    !role.gives_discount ? "0" : role.discount_limit === null ? "" : String(Number(role.discount_limit)),
  );
  const [done, setDone] = useState("");
  const action = useAction(onDone);
  const isNew = new Set(role.new_permissions);
  const toggle = (code) =>
    setTicked((t) => {
      const next = new Set(t);
      if (next.has(code)) next.delete(code);
      else next.add(code);
      return next;
    });

  async function submit(event) {
    event.preventDefault();
    setDone("");
    if (!name.trim()) return action.setError("Give the role a name.");
    const permissions = [...ticked].sort();
    const parsed = parseLimit(limit);
    const setsLimit = can.limit && ticked.has(DISCOUNT);
    if (setsLimit && parsed.error) return action.setError(parsed.error);
    const { added, removed } = permissionChanges(role.permissions, permissions);
    const ok = await action.run(async () => {
      await rolesApi.update(role.id, { name: name.trim(), description: description.trim(), permissions });
      const before = !role.gives_discount ? 0 : role.discount_limit === null ? null : Number(role.discount_limit);
      const after = parsed.value === null ? null : Number(parsed.value);
      if (setsLimit && (before !== after || added.includes(DISCOUNT))) {
        await rolesApi.setDiscountLimit(role.id, parsed.value);
      }
    });
    if (ok) {
      const parts = [added.length && `${added.length} added`, removed.length && `${removed.length} removed`];
      setDone(`Saved${parts.some(Boolean) ? ` (${parts.filter(Boolean).join(", ")})` : ""}. It applies at once.`);
    }
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <div className="grid max-w-md gap-3">
        <FormField id={`name-${role.id}`} label="Name" value={name} onChange={(e) => setName(e.target.value)} />
        <FormField
          id={`desc-${role.id}`}
          label="What the role is for (optional)"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
        />
      </div>
      <p className="text-sm text-muted-foreground">
        Tick what people with this role may do. You can only add what you may do yourself.
      </p>
      {groupPermissions(data.catalogue).map((group) => (
        <fieldset key={group.module} className="grid gap-1.5">
          <legend className="mb-1 text-sm font-medium">{group.label}</legend>
          {group.permissions.map((p) => {
            const enabled = canTick(p.code, {
              roleHas: role.permissions.includes(p.code),
              mine: can.mine,
              heldWhileOff: p.held_while_off,
            });
            return (
              <label key={p.code} className={`flex items-start gap-2 text-sm ${enabled ? "" : "opacity-60"}`}>
                <input
                  type="checkbox"
                  className="mt-1"
                  checked={ticked.has(p.code)}
                  disabled={!enabled}
                  onChange={() => toggle(p.code)}
                />
                <span className="grid gap-0.5">
                  <span>
                    {p.description}
                    {isNew.has(p.code) && (
                      <span className={`${badge} ml-2 bg-highlight/20 text-highlight-foreground dark:text-highlight`}>
                        New
                      </span>
                    )}
                  </span>
                  {POWERFUL[p.code] && ticked.has(p.code) && (
                    <span className="flex items-center gap-1 text-xs text-warning"><TriangleAlert aria-hidden className="size-3.5 shrink-0" />{POWERFUL[p.code]}</span>
                  )}
                  {p.switched_off && (
                    <span className="text-xs text-muted-foreground">
                      {p.switched_off} is off for this business. This applies when it is turned on.
                    </span>
                  )}
                  {!enabled && <span className="text-xs text-muted-foreground">You cannot do this yourself.</span>}
                </span>
              </label>
            );
          })}
          {group.module === "sales" && ticked.has(DISCOUNT) && (
            <div className="ml-6 max-w-xs">
              {can.limit ? (
                <FormField
                  id={`limit-${role.id}`}
                  label="Largest discount, in percent"
                  value={limit}
                  onChange={(e) => setLimit(e.target.value)}
                  inputMode="decimal"
                  hint="Leave empty for no limit. Above it, someone who may give more must approve."
                />
              ) : (
                <p className="text-xs text-muted-foreground">
                  {limitText({ gives_discount: true, discount_limit: role.discount_limit ?? "0" })}. Only someone who
                  may change approval rules can change it.
                </p>
              )}
            </div>
          )}
        </fieldset>
      ))}
      <FormError>{action.error}</FormError>
      {done && (
        <p role="status" className="text-sm text-success">
          {done}
        </p>
      )}
      <Button type="submit" className="w-fit" disabled={action.busy}>
        {action.busy ? "Saving…" : "Save role"}
      </Button>
    </form>
  );
}

function DeleteRole({ role, members, canCheck, onDone }) {
  const [confirming, setConfirming] = useState(false);
  const action = useAction(onDone);
  const problem = canCheck ? deleteProblem(role, members) : "";
  return (
    <div className="grid gap-2">
      <h3 className="text-sm font-medium">Delete this role</h3>
      {problem ? (
        <p className="text-sm text-muted-foreground">{problem}</p>
      ) : !confirming ? (
        <Button variant="outline" className="w-fit" onClick={() => setConfirming(true)}>
          Delete role
        </Button>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm">Delete {role.name}? This cannot be undone.</span>
          <Button variant="destructive" disabled={action.busy} onClick={() => action.run(() => rolesApi.remove(role.id))}>
            Delete
          </Button>
          <Button variant="ghost" onClick={() => setConfirming(false)}>
            Keep it
          </Button>
        </div>
      )}
      <FormError>{action.error}</FormError>
    </div>
  );
}

/** Settings card: a way to the Roles page for those who may see roles. */
export function RolesCard() {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Roles</CardTitle>
        <CardDescription>What each role allows, and roles of your own.</CardDescription>
      </CardHeader>
      <CardContent>
        <Link href="/roles/" className="text-sm font-medium underline underline-offset-4">
          Open Roles
        </Link>
      </CardContent>
    </Card>
  );
}
