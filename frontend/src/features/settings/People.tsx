"use client";

import React, { useId, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Icon } from "@/components/Icon";
import { RichSelect } from "@/components/RichSelect";
import { Badge, Notice, SkeletonRows, btn, btnSm, cardCls, cx, iconBtnSmDangerCls, inputCls, sectionTitleCls } from "@/components/ui";
import { apiFetch, errorMessage } from "@/lib/api/client";
import type { AddMemberRequest, ChangeRoleRequest, MemberOut, MembersOut } from "@/lib/api/types";
import { toast } from "@/lib/toast";
import { workspacePath } from "@/lib/workspace";

type Role = MemberOut["role"];

const ROLE_OPTIONS: { value: Role; label: string; sublabel: string }[] = [
  { value: "viewer", label: "Viewer", sublabel: "Asks questions, opens dashboards and exports answers" },
  { value: "editor", label: "Editor", sublabel: "Also imports data and edits dashboards and definitions" },
  { value: "owner", label: "Owner", sublabel: "Also changes settings, AI providers and who belongs here" },
];
const roleLabel = (role: Role) => ROLE_OPTIONS.find((option) => option.value === role)?.label ?? role;

function useMembers(workspaceId: string) {
  const qc = useQueryClient();
  const key = ["members", workspaceId];
  const path = workspacePath(workspaceId, "/members");
  const refresh = () => qc.invalidateQueries({ queryKey: key });
  const query = useQuery({ queryKey: key, queryFn: () => apiFetch<MembersOut>(path) });
  const add = useMutation({
    mutationFn: (body: AddMemberRequest) => apiFetch<MemberOut>(path, { method: "POST", body: JSON.stringify(body) }),
    onSuccess: refresh,
  });
  const change = useMutation({
    mutationFn: ({ userId, ...body }: ChangeRoleRequest & { userId: string }) =>
      apiFetch<MemberOut>(`${path}/${encodeURIComponent(userId)}`, { method: "PATCH", body: JSON.stringify(body) }),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: (userId: string) => apiFetch<void>(`${path}/${encodeURIComponent(userId)}`, { method: "DELETE" }),
    onSuccess: refresh,
  });
  return { query, add, change, remove };
}

function AddPerson({ onAdd, busy }: { onAdd: (body: AddMemberRequest, done: () => void) => void; busy: boolean }) {
  const id = useId();
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("viewer");
  const [password, setPassword] = useState("");
  return (
    <form
      className="grid gap-3 rounded-lg border border-border bg-panel/40 p-3.5 sm:grid-cols-2 sm:p-4"
      onSubmit={(e) => {
        e.preventDefault();
        onAdd({ email: email.trim(), role, ...(password ? { password } : {}) }, () => {
          setEmail("");
          setPassword("");
        });
      }}
    >
      <div className="space-y-1.5">
        <label htmlFor={`${id}-email`} className="block text-sm font-medium text-body">
          Email
        </label>
        <input id={`${id}-email`} type="email" required value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="off" className={inputCls} />
      </div>
      <RichSelect label="Role" value={role} options={ROLE_OPTIONS} onChange={(value) => setRole(value as Role)} />
      <div className="space-y-1.5 sm:col-span-2">
        <label htmlFor={`${id}-password`} className="block text-sm font-medium text-body">
          First password
        </label>
        <input
          id={`${id}-password`}
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          autoComplete="new-password"
          className={cx(inputCls, "sm:max-w-[calc(50%-0.375rem)]")}
        />
        <p className="text-xs leading-relaxed text-secondary">Only for someone without an account yet. Share it with them yourself; they sign in with it.</p>
      </div>
      <div className="sm:col-span-2">
        <button type="submit" disabled={busy || !email.trim()} className={btn.primary}>
          {busy ? "Adding…" : "Add person"}
        </button>
      </div>
    </form>
  );
}

export function People({ workspaceId }: { workspaceId: string }) {
  const id = useId();
  const { query, add, change, remove } = useMembers(workspaceId);
  const [error, setError] = useState<string | null>(null);
  const [removing, setRemoving] = useState<string | null>(null);
  const members = query.data?.members ?? [];
  const you = members.find((member) => member.user_id === query.data?.you);
  const manages = !query.data?.sign_in_required || you?.role === "owner";
  const failed = (fallback: string) => (err: unknown) => setError(errorMessage(err, fallback));
  return (
    <section aria-labelledby={`${id}-title`} className={cx(cardCls, "space-y-4 p-5 sm:p-6")}>
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 id={`${id}-title`} className={sectionTitleCls}>
            People
          </h2>
          <p className="mt-1 max-w-prose text-sm text-secondary">Who can open this workspace, and what each person can change.</p>
        </div>
        {you && <Badge>You are {roleLabel(you.role).toLowerCase()}</Badge>}
      </div>
      {query.data && !query.data.sign_in_required && (
        <Notice tone="warn" title="Roles apply once sign-in is on">
          This app runs without sign-in, so anyone who can reach it can change everything. Set SIGN_IN=required on the server to use these roles.
        </Notice>
      )}
      {query.isLoading && <SkeletonRows rows={2} />}
      {members.length > 0 && (
        <ul aria-label="People in this workspace" className="divide-y divide-border rounded-lg border border-border text-sm">
          {members.map((member) => (
            <li key={member.user_id} className="flex flex-wrap items-center gap-3 px-3.5 py-2.5">
              <span className="min-w-0 flex-1 basis-48 truncate text-ink">
                {member.email}
                {member.user_id === query.data?.you && <span className="text-secondary"> (you)</span>}
              </span>
              {manages ? (
                <div className="w-40">
                  <RichSelect
                    ariaLabel={`Role for ${member.email}`}
                    dense
                    value={member.role}
                    options={ROLE_OPTIONS}
                    disabled={change.isPending}
                    onChange={(value) => {
                      setError(null);
                      change.mutate(
                        { userId: member.user_id, role: value as Role },
                        { onSuccess: () => toast(`${member.email} is now ${roleLabel(value as Role).toLowerCase()}.`), onError: failed("Couldn't change the role.") },
                      );
                    }}
                  />
                </div>
              ) : (
                <Badge>{roleLabel(member.role)}</Badge>
              )}
              {manages &&
                (removing === member.user_id ? (
                  <span className="flex items-center gap-1.5">
                    <button
                      type="button"
                      className={btnSm.primary}
                      disabled={remove.isPending}
                      onClick={() => {
                        setError(null);
                        remove.mutate(member.user_id, {
                          onSuccess: () => toast(`${member.email} was removed from this workspace.`),
                          onError: failed("Couldn't remove this person."),
                          onSettled: () => setRemoving(null),
                        });
                      }}
                    >
                      Remove
                    </button>
                    <button type="button" className={btnSm.ghost} onClick={() => setRemoving(null)}>
                      Keep
                    </button>
                  </span>
                ) : (
                  <button type="button" aria-label={`Remove ${member.email}`} className={iconBtnSmDangerCls} onClick={() => setRemoving(member.user_id)}>
                    <Icon name="trash" className="h-3.5 w-3.5" />
                  </button>
                ))}
            </li>
          ))}
        </ul>
      )}
      {manages && (
        <AddPerson
          busy={add.isPending}
          onAdd={(body, done) => {
            setError(null);
            add.mutate(body, {
              onSuccess: (added) => {
                done();
                toast(`${added.email} was added as ${roleLabel(added.role).toLowerCase()}.`);
              },
              onError: failed("Couldn't add this person."),
            });
          }}
        />
      )}
      {error && <Notice tone="err" title={error} />}
      {query.error && <Notice tone="err" title="Couldn't load the people in this workspace">{errorMessage(query.error)}</Notice>}
    </section>
  );
}
