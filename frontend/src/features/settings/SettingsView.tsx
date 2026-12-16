"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "@/lib/toast";
import { Icon } from "@/components/Icon";
import { apiFetch, errorHint, errorMessage } from "@/lib/api/client";
import { RichSelect, RichOption } from "@/components/RichSelect";
import { PageHeader } from "@/components/PageHeader";
import { Badge, Notice, SkeletonRows, Spinner, btn, btnSm, cardCls, coarseTallCls, cx, dangerConfirmBtnCls, iconBtnCls, iconBtnSmCls, iconBtnSmDangerCls, inputCls, menuItemCls, popoverCls, readingWidthCls, sectionTitleCls } from "@/components/ui";
import { ProviderLogo } from "@/components/ConnectorLogo";
import { BusinessTimezone } from "@/features/settings/BusinessTimezone";
import { IncidentControls, providerSwitchId, useOpsSwitches } from "@/features/settings/IncidentControls";
import { PRESET_OPTIONS, RoutingPreset, useRoutingPolicy } from "@/lib/routing";
import { KNOWN_PROVIDER_COUNT, humanize, providerLabel, useProviders, useServerDown, useWorkspace } from "@/lib/workspace";
import type { SaveProviderKeyRequest } from "@/lib/api/types";

const FALLBACK_OPTIONS: RichOption[] = [
  { value: "on", label: "Try another model", sublabel: "Recommended: the answer still comes through" },
  { value: "off", label: "Stop and show the error", sublabel: "Useful when you need one particular model" },
];

/** What each internal agent role does, in the words a non-specialist would use. */
const ROLE_NAMES: Record<string, string> = {
  planner: "Planning",
  data_specialist: "Analysis",
  reconciliation_specialist: "Cross-checks",
  evidence_reviewer: "Review",
  answer_composer: "Writing the answer",
  semantic_assistant: "Suggestions",
};
const roleName = (role: string) => ROLE_NAMES[role] ?? humanize(role);
const ROLE_ORDER = Object.keys(ROLE_NAMES);
const roleRank = (role: string) => (ROLE_ORDER.includes(role) ? ROLE_ORDER.indexOf(role) : ROLE_ORDER.length);

/** Where each provider hands out API keys, so "Add key" can say where to get one. */
const KEY_PAGES: Record<string, string> = {
  openai: "https://platform.openai.com/api-keys",
  anthropic: "https://console.anthropic.com/settings/keys",
  gemini: "https://aistudio.google.com/app/apikey",
  groq: "https://console.groq.com/keys",
  xai: "https://console.x.ai",
  kimi: "https://platform.moonshot.ai",
  nvidia_nim: "https://build.nvidia.com",
};

type Msg = { text: string; hint?: string | null; ok: boolean };

function sameList(a: string[], b: string[]): boolean {
  return a.length === b.length && a.every((v, i) => v === b[i]);
}

function AddModelPopover({
  roleLabel,
  options,
  disabled,
  onAdd,
}: {
  roleLabel: string;
  options: string[];
  disabled: boolean;
  onAdd: (modelId: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onPointer = (e: PointerEvent) => {
      if (!rootRef.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        triggerRef.current?.focus();
      }
    };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    menuRef.current?.querySelector<HTMLButtonElement>("[role=menuitem]")?.focus();
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  function onMenuKey(e: React.KeyboardEvent<HTMLDivElement>) {
    const items = Array.from(e.currentTarget.querySelectorAll<HTMLButtonElement>("[role=menuitem]"));
    if (!items.length) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const idx = items.indexOf(document.activeElement as HTMLButtonElement);
      const next = (idx + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
      items[next]?.focus();
    } else if (e.key === "Home" || e.key === "End") {
      e.preventDefault();
      items[e.key === "Home" ? 0 : items.length - 1]?.focus();
    }
  }

  if (options.length === 0) return <span className="px-1 text-xs text-secondary">No other connected model can do this step</span>;

  return (
    <div ref={rootRef} className="relative inline-block">
      <button
        ref={triggerRef}
        type="button"
        disabled={disabled}
        aria-expanded={open}
        aria-haspopup="menu"
        aria-label={`Add model to ${roleLabel}`}
        onClick={() => setOpen((o) => !o)}
        className={btnSm.secondary}
      >
        <Icon name="plus" className="h-3 w-3" />
        Add model
      </button>
      {open && (
        <div
          ref={menuRef}
          role="menu"
          tabIndex={-1}
          aria-label={`Available models for ${roleLabel}`}
          onKeyDown={onMenuKey}
          className={cx("absolute left-0 top-full z-40 mt-1 max-h-52 min-w-[210px] max-w-[calc(100vw-2rem)] animate-pop-in overflow-y-auto p-1", popoverCls)}
        >
          {options.map((modelId) => (
            <button
              key={modelId}
              type="button"
              role="menuitem"
              onClick={() => {
                onAdd(modelId);
                setOpen(false);
                triggerRef.current?.focus();
              }}
              className={cx(menuItemCls, "font-mono text-sm")}
            >
              {modelId}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

const SECTIONS = [
  { id: "providers", label: "AI providers" },
  { id: "answers", label: "Answers" },
  { id: "time-zone", label: "Time zone" },
  { id: "advanced", label: "Advanced" },
];
const PAGE_DESCRIPTION = "Connect an AI provider and choose how answers are made.";

/** The section whose top has scrolled past the page's top edge; the last one once the page is scrolled to the end. */
function useCurrentSection(): string {
  const [current, setCurrent] = useState(SECTIONS[0].id);
  useEffect(() => {
    let frame = 0;
    const update = () => {
      frame = 0;
      const atEnd = window.scrollY > 0 && window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 2;
      const passed = SECTIONS.filter((s) => (document.getElementById(s.id)?.getBoundingClientRect().top ?? Infinity) <= 120);
      setCurrent(atEnd ? SECTIONS[SECTIONS.length - 1].id : (passed.at(-1) ?? SECTIONS[0]).id);
    };
    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(update);
    };
    update();
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule);
    return () => {
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
      cancelAnimationFrame(frame);
    };
  }, []);
  return current;
}

export function SettingsView() {
  const ws = useWorkspace();
  const { data, isLoading, error, refetch } = useProviders();
  const switches = useOpsSwitches();
  const pausedSwitches = new Set((switches.data?.switches ?? []).filter((s) => s.paused).map((s) => s.switch_id));
  const routing = useRoutingPolicy(ws.id);

  const [chosenProvider, setChosenProvider] = useState<string | null>(null);
  const [apiKey, setApiKey] = useState("");
  const [showKey, setShowKey] = useState(false);
  const [saveMsg, setSaveMsg] = useState<Msg | null>(null);
  const [probeMsg, setProbeMsg] = useState<Msg | null>(null);
  const [saving, setSaving] = useState(false);
  const [probing, setProbing] = useState(false);
  const [confirmRemoveKey, setConfirmRemoveKey] = useState(false);
  const [removingKey, setRemovingKey] = useState(false);
  /** Whether the key editor is open. It sits inside the row of the provider it is for. */
  const [keyOpen, setKeyOpen] = useState(false);
  /** Providers whose model list is shown. Folded by default: most people only need to add a key. */
  const [modelsOpen, setModelsOpen] = useState<Set<string>>(() => new Set());

  const keyCardRef = useRef<HTMLFormElement>(null);
  const apiKeyInputRef = useRef<HTMLInputElement>(null);
  const cancelRemoveKeyRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (confirmRemoveKey) cancelRemoveKeyRef.current?.focus();
  }, [confirmRemoveKey]);

  // When the key editor opens in a provider's row, bring it into view and put the caret in its field.
  useEffect(() => {
    if (!keyOpen) return;
    keyCardRef.current?.scrollIntoView({ block: "nearest" });
    apiKeyInputRef.current?.focus({ preventScroll: true });
  }, [keyOpen, chosenProvider]);

  const [roleDraftState, setRoleDraftState] = useState<Record<string, string[]> | null>(null);
  const [ceilingDraft, setCeilingDraft] = useState("");
  const [customRolesOpen, setCustomRolesOpen] = useState(false);
  const [routingMsg, setRoutingMsg] = useState<Msg | null>(null);
  const [dragState, setDragState] = useState<{ role: string; index: number } | null>(null);

  const providerId =
    chosenProvider ?? data?.providers.find((p) => !p.configured)?.provider_id ?? data?.providers[0]?.provider_id ?? "";
  const provider = data?.providers.find((p) => p.provider_id === providerId);
  // Steps in the order an answer goes through them, so "Planning" comes first and "Writing the answer" near the end.
  const routeRoles = useMemo(
    () => Array.from(new Set((data?.models ?? []).flatMap((m) => m.roles))).sort((a, b) => roleRank(a) - roleRank(b) || a.localeCompare(b)),
    [data],
  );
  const enabledModelsByRole = useMemo(() => {
    const map = new Map<string, string[]>();
    for (const m of data?.models ?? []) {
      if (!m.enabled) continue;
      for (const r of m.roles) map.set(r, [...(map.get(r) ?? []), m.model_id]);
    }
    return map;
  }, [data]);

  // The default routes also name models that are switched off in the catalogue. Answers skip those, and the
  // server refuses to save a route that includes them, so the editor shows and saves only usable models;
  // otherwise every edit would be blocked until someone removed models they never added.
  const savedRoutes = useMemo(() => {
    const out: Record<string, string[]> = {};
    for (const [role, models] of Object.entries(routing.data?.role_routes ?? {})) {
      const usable = enabledModelsByRole.get(role) ?? [];
      out[role] = data ? models.filter((m) => usable.includes(m)) : [...models];
    }
    return out;
  }, [routing.data, data, enabledModelsByRole]);
  const savedCeiling = routing.data?.hard_cost_ceiling_usd ?? "";

  // Load saved values into the form when they actually change on the server. Saving only the preset or
  // fallback leaves routes and the ceiling unchanged, so unsaved edits to those fields are kept.
  const savedRoutesKey = JSON.stringify(savedRoutes);
  const routingLoaded = Boolean(routing.data);
  useEffect(() => {
    if (!routingLoaded) return;
    setRoleDraftState(JSON.parse(savedRoutesKey) as Record<string, string[]>);
  }, [routingLoaded, savedRoutesKey]);
  useEffect(() => {
    if (!routingLoaded) return;
    setCeilingDraft(savedCeiling);
  }, [routingLoaded, savedCeiling]);

  const roleDrafts = roleDraftState ?? savedRoutes;
  const changedRoles = routeRoles.filter((role) => !sameList(roleDrafts[role] ?? [], savedRoutes[role] ?? []));
  const ceilingChanged = ceilingDraft.trim() !== savedCeiling;
  const dirty = changedRoles.length > 0 || ceilingChanged;

  const ceilingNumber = Number(ceilingDraft);
  const ceilingError =
    ceilingDraft.trim() && (!Number.isFinite(ceilingNumber) || ceilingNumber <= 0)
      ? "Enter an amount above 0, or leave empty."
      : null;
  const roleErrors: Record<string, string> = {};
  for (const role of changedRoles) {
    const models = roleDrafts[role] ?? [];
    const allowed = enabledModelsByRole.get(role) ?? [];
    if (!models.length) roleErrors[role] = "Add at least one model.";
    else {
      const unknown = models.filter((m) => !allowed.includes(m));
      if (unknown.length) roleErrors[role] = `Can't be used for this step: ${unknown.join(", ")}. Remove to save.`;
    }
  }
  const hasRoleErrors = Object.keys(roleErrors).length > 0;
  const canSaveRouting = dirty && !ceilingError && !hasRoleErrors && !routing.updating;

  useEffect(() => {
    if (!dirty && !apiKey.trim()) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [dirty, apiKey]);

  function selectProviderForKey(targetId: string) {
    setChosenProvider(targetId);
    setApiKey("");
    setShowKey(false);
    setSaveMsg(null);
    setProbeMsg(null);
    setConfirmRemoveKey(false);
    setKeyOpen(true);
  }

  function closeKeyEditor() {
    setKeyOpen(false);
    setApiKey("");
    setShowKey(false);
    setSaveMsg(null);
    setProbeMsg(null);
    setConfirmRemoveKey(false);
  }

  function moveRoleModel(role: string, from: number, to: number) {
    setRoleDraftState((current) => {
      const prev = current ?? savedRoutes;
      const list = [...(prev[role] ?? [])];
      if (from < 0 || to < 0 || from >= list.length || to >= list.length || from === to) return prev;
      const [moved] = list.splice(from, 1);
      list.splice(to, 0, moved);
      return { ...prev, [role]: list };
    });
  }

  function removeRoleModel(role: string, index: number) {
    setRoleDraftState((current) => {
      const prev = current ?? savedRoutes;
      const list = [...(prev[role] ?? [])];
      list.splice(index, 1);
      return { ...prev, [role]: list };
    });
  }

  function addRoleModel(role: string, modelId: string) {
    setRoleDraftState((current) => {
      const prev = current ?? savedRoutes;
      const list = prev[role] ?? [];
      if (list.includes(modelId)) return prev;
      return { ...prev, [role]: [...list, modelId] };
    });
  }

  function saveRouting() {
    if (!canSaveRouting) return;
    setRoutingMsg(null);
    const patch: Parameters<typeof routing.update>[0] = {};
    if (changedRoles.length) patch.role_routes = Object.fromEntries(changedRoles.map((r) => [r, roleDrafts[r] ?? []]));
    if (ceilingChanged) patch.hard_cost_ceiling_usd = ceilingDraft.trim() || null;
    routing.update(patch, {
      onSuccess: () => toast("Saved."),
      onError: (err) => setRoutingMsg({ text: errorMessage(err, "Couldn't save."), hint: errorHint(err), ok: false }),
    });
  }

  function updateRoutingChoice(patch: Parameters<typeof routing.update>[0]) {
    setRoutingMsg(null);
    routing.update(patch, {
      onSuccess: () => toast(patch.preset !== undefined ? "Preference saved." : "Saved."),
      onError: (err) => setRoutingMsg({ text: errorMessage(err, "Couldn't save."), hint: errorHint(err), ok: false }),
    });
  }

  async function handleSaveKey(e: React.FormEvent) {
    e.preventDefault();
    if (!apiKey.trim() || !provider) return;
    const savedId = provider.provider_id;
    setSaveMsg(null);
    setProbeMsg(null);
    setSaving(true);
    try {
      await apiFetch<{ provider_id: string; status: string }>(ws.path("/settings/provider-key"), {
        method: "PUT",
        body: JSON.stringify({ provider_id: savedId, api_key: apiKey.trim() } satisfies SaveProviderKeyRequest),
      });
      setChosenProvider(savedId);
      setApiKey("");
      setShowKey(false);
      toast(`Key saved for ${providerLabel(savedId)}.`);
      setKeyOpen(false);
      setConfirmRemoveKey(false);
      await refetch();
    } catch (err) {
      setSaveMsg({ text: errorMessage(err, "Couldn't save the key."), hint: errorHint(err), ok: false });
    } finally {
      setSaving(false);
    }
  }

  async function handleRemoveKey() {
    if (!provider) return;
    const removedId = provider.provider_id;
    setSaveMsg(null);
    setProbeMsg(null);
    setRemovingKey(true);
    try {
      await apiFetch<{ provider_id: string; status: string }>(
        ws.path(`/settings/provider-key/${encodeURIComponent(removedId)}`),
        { method: "DELETE" },
      );
      setApiKey("");
      setShowKey(false);
      setConfirmRemoveKey(false);
      const updated = await refetch();
      const stillActive = updated.data?.providers.find((p) => p.provider_id === removedId)?.configured;
      if (stillActive) {
        setSaveMsg({
          text: `Saved key removed for ${providerLabel(removedId)}.`,
          hint: "A server environment API key is still active for this provider.",
          ok: true,
        });
      } else {
        toast(`Removed key for ${providerLabel(removedId)}.`);
        setKeyOpen(false);
      }
    } catch (err) {
      setSaveMsg({ text: errorMessage(err, "Couldn't remove the key."), hint: errorHint(err), ok: false });
    } finally {
      setRemovingKey(false);
    }
  }

  async function handleTestProvider() {
    setProbeMsg(null);
    setProbing(true);
    try {
      const res = await apiFetch<{ provider_id: string; status: string; message?: string; model_id?: string; latency_ms?: number }>(
        ws.path(`/providers/${encodeURIComponent(providerId)}/test`),
        { method: "POST" }
      );
      if (res.status === "ok") toast(`${providerLabel(res.provider_id)} answered with ${res.model_id ?? "a model"} in ${res.latency_ms ?? "?"} ms.`);
      else setProbeMsg({ text: `${providerLabel(res.provider_id)}: ${res.status.replaceAll("_", " ")}`, hint: res.message ?? null, ok: false });
    } catch (err) {
      setProbeMsg({ text: errorMessage(err, "The test failed."), hint: errorHint(err), ok: false });
    } finally {
      setProbing(false);
    }
  }

  const serverDown = useServerDown();
  const currentSection = useCurrentSection();
  const configuredCount = (data?.providers ?? []).filter((p) => p.configured).length;
  const rolesExpanded = customRolesOpen || hasRoleErrors;

  // The key editor. It is shown inside the row of the provider it belongs to, not as a separate card with a
  // provider picker, so the key, the provider's status and its models are all in one place.
  const keyEditor = provider ? (
    <form
      id="provider-key"
      ref={keyCardRef}
      onSubmit={handleSaveKey}
      className="mt-3 scroll-mt-28 space-y-3 rounded-lg border border-border bg-panel/40 p-3.5 sm:ml-[38px] sm:p-4"
    >
      <div className="max-w-[460px] space-y-1.5">
        <label htmlFor="provider-api-key" className="block text-sm font-medium text-body">
          {provider.configured ? `New ${providerLabel(provider.provider_id)} API key` : `${providerLabel(provider.provider_id)} API key`}
        </label>
        <div className="relative">
          <input
            ref={apiKeyInputRef}
            id="provider-api-key"
            type={showKey ? "text" : "password"}
            value={apiKey}
            onChange={(e) => setApiKey(e.target.value)}
            placeholder="Paste API key"
            autoComplete="new-password"
            spellCheck={false}
            className={cx(inputCls, "pr-10 [@media(pointer:coarse)]:pr-12")}
          />
          <button
            type="button"
            onClick={() => setShowKey((shown) => !shown)}
            aria-label={showKey ? "Hide API key" : "Show API key"}
            aria-pressed={showKey}
            className={cx(iconBtnCls, "absolute right-0.5 top-1/2 -translate-y-1/2")}
          >
            <Icon name={showKey ? "eye-off" : "eye"} className="h-4 w-4" />
          </button>
        </div>
        <p className="text-xs leading-relaxed text-secondary">
          {KEY_PAGES[provider.provider_id] && (
            <>
              <a href={KEY_PAGES[provider.provider_id]} target="_blank" rel="noreferrer" className="font-medium text-ink underline underline-offset-4">
                Get a key from {providerLabel(provider.provider_id)}
              </a>
              {". "}
            </>
          )}
          It&apos;s stored encrypted on this machine and can&apos;t be shown again after saving.
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button type="submit" disabled={!apiKey.trim() || saving || removingKey} className={btn.primary}>
          {saving && <Spinner />}
          {saving ? "Saving…" : "Save key"}
        </button>
        {provider.configured && (
          <button
            type="button"
            onClick={() => void handleTestProvider()}
            disabled={probing || removingKey || Boolean(apiKey.trim())}
            className={btn.secondary}
            title={apiKey.trim() ? "Save the new key first; the check uses the saved key" : undefined}
          >
            {probing && <Spinner />}
            {probing ? "Checking…" : "Check saved key"}
          </button>
        )}
        {provider.configured &&
          (confirmRemoveKey ? (
            <span className="flex flex-wrap items-center gap-2">
              <button type="button" disabled={removingKey} onClick={() => void handleRemoveKey()} className={dangerConfirmBtnCls}>
                {removingKey && <Spinner />}
                Confirm remove
              </button>
              <button ref={cancelRemoveKeyRef} type="button" disabled={removingKey} onClick={() => setConfirmRemoveKey(false)} className={btn.secondary}>
                Cancel
              </button>
            </span>
          ) : (
            <button type="button" disabled={saving || probing || removingKey} onClick={() => setConfirmRemoveKey(true)} className={btn.ghostDanger}>
              <Icon name="trash" className="h-3.5 w-3.5" />
              Remove key
            </button>
          ))}
        {!confirmRemoveKey && (
          <button type="button" onClick={closeKeyEditor} disabled={saving || removingKey} className={cx(btn.ghost, "ml-auto")}>
            Close
          </button>
        )}
      </div>
      {saveMsg && (
        <Notice tone={saveMsg.ok ? "ok" : "err"} title={saveMsg.text}>
          {saveMsg.hint}
        </Notice>
      )}
      {probeMsg && (
        <Notice tone={probeMsg.ok ? "ok" : "err"} title={probeMsg.text}>
          {probeMsg.hint}
        </Notice>
      )}
    </form>
  ) : null;

  if (serverDown) {
    return <PageHeader title="Settings" description={PAGE_DESCRIPTION} />;
  }

  return (
    // One readable column: forms this short don't gain anything from spreading across a wide screen. From 1280px the
    // section list moves beside it and stays in view, marking the section being read.
    <div className="xl:grid xl:grid-cols-[minmax(0,920px)_10rem] xl:gap-10">
      <div className={cx("min-w-0 space-y-6", readingWidthCls)}>
        <PageHeader title="Settings" description={PAGE_DESCRIPTION} />

        {/* Jump links, not actions: quiet text so they don't read as a row of buttons or as tabs with nothing selected. */}
        <nav aria-label="Settings sections" className="-ml-2.5 flex flex-wrap items-center gap-x-0.5 gap-y-1 xl:hidden">
          {SECTIONS.map((s) => (
            <a
              key={s.id}
              href={`#${s.id}`}
              className={btnSm.ghostMuted}
            >
              {s.label}
            </a>
          ))}
        </nav>

        {data && configuredCount === 0 && (
          <Notice tone="warn" title="Connect an AI provider to start">
            Add a key from any one provider below. Questions can&apos;t be answered until at least one is connected.
          </Notice>
        )}

        <section id="providers" className={cx(cardCls, "scroll-mt-28 space-y-4 p-5 sm:p-6")}>
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <div>
              <h2 className={sectionTitleCls}>AI providers</h2>
              <p className="mt-1 max-w-prose text-sm leading-relaxed text-secondary">
                Stitch uses an AI model to understand your question and write the answer. One provider is enough to start; you can add more
                later.
              </p>
            </div>
            {data && (
              <span className="text-xs text-secondary">
                {configuredCount} of {data.providers.length} connected
              </span>
            )}
          </div>
          {/* One placeholder per provider row at its real height, so the sections below don't move when the list arrives. */}
          {isLoading && <SkeletonRows rows={KNOWN_PROVIDER_COUNT} rowClassName="h-[101px] sm:h-[50px]" />}
          {error && <Notice tone="err" title="Couldn't load providers">{errorMessage(error)}</Notice>}
          {data && data.providers.length > 0 && (
            <ul aria-label="Providers" className="divide-y divide-border rounded-lg border border-border text-sm">
              {data.providers.map((p) => {
                const models = data.models.filter((m) => m.provider_id === p.provider_id);
                const showModels = modelsOpen.has(p.provider_id);
                const listId = `models-${p.provider_id}`;
                return (
                  // One row per provider: who it is, whether it is connected, and the one action most people need. Its
                  // models are folded away under "Show models" for anyone who wants to know which ones it brings.
                  <li key={p.provider_id} className="px-3.5 py-3.5 sm:px-4">
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                      <span className="inline-flex min-h-[28px] min-w-0 items-center gap-2.5 text-base font-medium text-ink">
                        <ProviderLogo providerId={p.provider_id} />
                        {providerLabel(p.provider_id)}
                      </span>
                      {p.key_status === "needs_key" ? (
                        <Badge tone="err" dot>
                          Key can&apos;t be read
                        </Badge>
                      ) : p.configured ? (
                        <Badge tone="ok" dot>
                          Connected
                        </Badge>
                      ) : (
                        <span className="text-sm text-secondary">Not connected</span>
                      )}
                      {/* Paused under Advanced: say so here too, or a connected provider would be skipped with no visible reason. */}
                      {pausedSwitches.has(providerSwitchId(p.provider_id)) && (
                        <Badge tone="warn" dot>
                          Paused
                        </Badge>
                      )}
                      <span className="ml-auto flex flex-wrap items-center justify-end gap-1">
                        {models.length > 0 && (
                          <button
                            type="button"
                            aria-expanded={showModels}
                            aria-controls={listId}
                            onClick={() =>
                              setModelsOpen((open) => {
                                const next = new Set(open);
                                if (next.has(p.provider_id)) next.delete(p.provider_id);
                                else next.add(p.provider_id);
                                return next;
                              })
                            }
                            className={btnSm.ghostMuted}
                          >
                            Models ({models.length})
                            <span className="sr-only"> for {providerLabel(p.provider_id)}</span>
                            <Icon name="chevron-down" className={cx("h-3.5 w-3.5 transition-transform", showModels && "rotate-180")} />
                          </button>
                        )}
                        <button
                          type="button"
                          aria-expanded={keyOpen && providerId === p.provider_id}
                          onClick={() => (keyOpen && providerId === p.provider_id ? closeKeyEditor() : selectProviderForKey(p.provider_id))}
                          className={cx(btnSm.secondary, "min-w-[96px]")}
                        >
                          {p.configured ? "Manage key" : p.key_status === "needs_key" ? "Replace key" : "Add key"}
                          <span className="sr-only"> for {providerLabel(p.provider_id)}</span>
                        </button>
                      </span>
                    </div>
                    {p.key_status === "needs_key" && (
                      <p className="mt-2 text-xs text-err sm:pl-[38px]">
                        Stitch can no longer read the saved key. Paste it again to reconnect {providerLabel(p.provider_id)}.
                      </p>
                    )}
                    {showModels && (
                      // Indented to sit under the provider's name, past its logo.
                      <div id={listId} className="mt-3 sm:pl-[38px]">
                        <ModelList models={models.map((m) => ({ id: m.model_id, roles: m.roles, enabled: m.enabled }))} hasKey={p.configured} />
                      </div>
                    )}
                    {keyOpen && providerId === p.provider_id && keyEditor}
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        <section id="answers" className={cx(cardCls, "scroll-mt-28 space-y-5 p-5 sm:p-6")}>
          <div className="flex items-start justify-between gap-3">
            <div>
              <h2 className={sectionTitleCls}>Answers</h2>
              <p className="mt-1 text-sm text-secondary">How Stitch picks a model for each question.</p>
            </div>
            {routing.updating && <span className="shrink-0 text-xs text-secondary">Saving…</span>}
          </div>

          {/* These two apply as soon as they are chosen; the limit and the models below wait for Save. */}
          <div className="grid gap-x-5 gap-y-4 sm:grid-cols-2">
            <RichSelect
              label="Prefer"
              value={routing.data?.preset ?? ""}
              placeholder={routing.isLoading ? "Loading…" : "Unavailable"}
              options={PRESET_OPTIONS}
              disabled={!routing.data || routing.updating}
              onChange={(v) => updateRoutingChoice({ preset: v as RoutingPreset })}
            />
            <RichSelect
              label="If a model fails"
              value={routing.data ? (routing.data.fallback_enabled ? "on" : "off") : ""}
              placeholder={routing.isLoading ? "Loading…" : "Unavailable"}
              options={FALLBACK_OPTIONS}
              disabled={!routing.data || routing.updating}
              onChange={(v) => updateRoutingChoice({ fallback_enabled: v === "on" })}
            />
            <p className="-mt-2 text-xs text-secondary sm:col-span-2">Both apply as soon as you choose.</p>
          </div>

          <form
            className="space-y-4 border-t border-border pt-4"
            onSubmit={(e) => {
              e.preventDefault();
              saveRouting();
            }}
          >
            <div>
              <h3 className="text-sm font-medium text-ink">Limits and models</h3>
              <p className="mt-0.5 text-xs text-secondary">Changes here wait for Save.</p>
            </div>
            <div className="space-y-1.5 sm:w-[calc(50%-0.625rem)]">
              <label htmlFor="cost-ceiling" className="block text-sm font-medium text-body">
                Spending limit per question
              </label>
              <div className="relative">
                {ceilingDraft !== "" && (
                  <span aria-hidden="true" className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-base text-secondary">
                    $
                  </span>
                )}
                <input
                  id="cost-ceiling"
                  type="number"
                  inputMode="decimal"
                  min="0"
                  step="0.01"
                  value={ceilingDraft}
                  disabled={!routing.data}
                  onChange={(event) => setCeilingDraft(event.target.value)}
                  placeholder="No limit"
                  aria-invalid={Boolean(ceilingError)}
                  aria-describedby="cost-ceiling-hint"
                  className={cx(inputCls, "pl-6", ceilingError && "border-err")}
                />
              </div>
              <p id="cost-ceiling-hint" className={cx("text-xs", ceilingError ? "text-err" : "text-secondary")}>
                {ceilingError ?? "In US dollars. A question stops before it would cost more than this. Leave empty for no limit."}
              </p>
            </div>

            {(routeRoles.length > 0 || isLoading) && (
              <div className="border-t border-border pt-3">
                <button
                  type="button"
                  disabled={routeRoles.length === 0}
                  aria-expanded={rolesExpanded}
                  aria-controls="routing-custom-roles"
                  onClick={() => setCustomRolesOpen((o) => !o)}
                  className={cx("flex min-h-[32px] w-full items-center justify-between gap-2 rounded-md text-left text-sm font-medium text-body transition-colors hover:text-ink disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:text-body", coarseTallCls)}
                >
                  <span className="flex items-center gap-2">
                    <span>Choose models for each step</span>
                    {changedRoles.length > 0 && <Badge tone="warn">Edited</Badge>}
                  </span>
                  <Icon name="chevron-down" className={cx("h-4 w-4 shrink-0 text-secondary transition-transform", rolesExpanded && "rotate-180")} />
                </button>

                {rolesExpanded && (
                  <div id="routing-custom-roles" className="mt-3 space-y-3.5">
                    <p className="text-xs text-secondary">
                      Optional. Each step of an answer tries these models in order, left to right. With Lower cost, Faster or Higher quality, Stitch
                      reorders them for you.
                    </p>
                    {routeRoles.map((role) => {
                      const current = roleDrafts[role] ?? [];
                      const suggestions = (enabledModelsByRole.get(role) ?? []).filter((m) => !current.includes(m));
                      const roleLabel = roleName(role);
                      const errId = `route-${role}-err`;
                      return (
                        <div key={role} className="space-y-1.5">
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-sm font-medium text-body">{roleLabel}</span>
                          </div>
                          <div
                            aria-describedby={roleErrors[role] ? errId : undefined}
                            className={cx(
                              "flex min-h-[42px] flex-wrap items-center gap-1.5 rounded-lg border bg-canvas p-2",
                              roleErrors[role] ? "border-err" : "border-border"
                            )}
                          >
                            {current.length === 0 && !changedRoles.includes(role) && <span className="px-1 text-sm text-placeholder">Automatic</span>}
                            {current.map((modelId, idx) => (
                              <span
                                key={modelId}
                                draggable={Boolean(routing.data) && current.length > 1}
                                onDragStart={() => setDragState({ role, index: idx })}
                                onDragOver={(e) => {
                                  if (dragState?.role === role) e.preventDefault();
                                }}
                                onDrop={(e) => {
                                  e.preventDefault();
                                  if (dragState?.role === role) moveRoleModel(role, dragState.index, idx);
                                  setDragState(null);
                                }}
                                onDragEnd={() => setDragState(null)}
                                className={cx(
                                  "inline-flex min-h-[28px] max-w-full items-center gap-0.5 rounded-md border bg-surface px-1 font-mono text-xs text-ink",
                                  dragState?.role === role && dragState.index === idx ? "border-dashed border-ink opacity-60" : "border-border",
                                  current.length > 1 && "cursor-grab active:cursor-grabbing"
                                )}
                              >
                                {current.length > 1 && (
                                  <button
                                    type="button"
                                    disabled={!routing.data || idx === 0}
                                    onClick={() => moveRoleModel(role, idx, idx - 1)}
                                    aria-label={`Move ${modelId} earlier in ${roleLabel}`}
                                    className={iconBtnSmCls}
                                  >
                                    <Icon name="chevron-left" className="h-3.5 w-3.5" />
                                  </button>
                                )}
                                <span className="break-all px-1">{modelId}</span>
                                {current.length > 1 && (
                                  <button
                                    type="button"
                                    disabled={!routing.data || idx === current.length - 1}
                                    onClick={() => moveRoleModel(role, idx, idx + 1)}
                                    aria-label={`Move ${modelId} later in ${roleLabel}`}
                                    className={iconBtnSmCls}
                                  >
                                    <Icon name="chevron-right" className="h-3.5 w-3.5" />
                                  </button>
                                )}
                                <button
                                  type="button"
                                  disabled={!routing.data}
                                  onClick={() => removeRoleModel(role, idx)}
                                  aria-label={`Remove ${modelId} from ${roleLabel}`}
                                  className={cx(iconBtnSmDangerCls, "ml-0.5")}
                                >
                                  <Icon name="x" className="h-3.5 w-3.5" />
                                </button>
                              </span>
                            ))}
                            <AddModelPopover
                              roleLabel={roleLabel}
                              options={suggestions}
                              disabled={!routing.data}
                              onAdd={(modelId) => addRoleModel(role, modelId)}
                            />
                          </div>
                          {roleErrors[role] && (
                            <p id={errId} className="text-xs text-err">
                              {roleErrors[role]}
                            </p>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}

            {/* Save and Discard appear once something here changes. The row keeps its height either way, so nothing below
                it moves. */}
            {routing.data && (
              <div className={cx("border-t pt-4", dirty || routing.updating ? "border-border" : "border-transparent")}>
                <div className={cx("flex min-h-[32px] flex-wrap items-center gap-x-3 gap-y-2", coarseTallCls)}>
                  {(dirty || routing.updating) && (
                    <button type="submit" className={btn.primary} disabled={!canSaveRouting}>
                      {routing.updating && <Spinner />}
                      Save
                    </button>
                  )}
                  {dirty && (
                    <button
                      type="button"
                      className={btn.secondary}
                      disabled={routing.updating}
                      onClick={() => {
                        setRoleDraftState(savedRoutes);
                        setCeilingDraft(savedCeiling);
                        setRoutingMsg(null);
                      }}
                    >
                      Discard changes
                    </button>
                  )}
                  {dirty && <span className="text-xs text-secondary">Unsaved changes</span>}
                </div>
              </div>
            )}
          </form>
          {routingMsg && (
            <Notice tone={routingMsg.ok ? "ok" : "err"} title={routingMsg.text}>
              {routingMsg.hint}
            </Notice>
          )}
          {routing.error && <Notice tone="err" title="Couldn't load these settings">{errorMessage(routing.error)}</Notice>}
        </section>

        <div id="time-zone" className="scroll-mt-28">
          <BusinessTimezone workspaceId={ws.id} />
        </div>

        <div id="advanced" className="scroll-mt-28">
          <IncidentControls />
        </div>
      </div>
      <nav aria-label="Settings sections" className="sticky top-8 hidden self-start xl:block">
        <p className="mb-2 text-xs font-medium text-secondary">On this page</p>
        <ul className="border-l border-border">
          {SECTIONS.map((s) => (
            <li key={s.id}>
              <a
                href={`#${s.id}`}
                aria-current={currentSection === s.id ? "location" : undefined}
                className={cx(
                  "-ml-px block border-l-2 py-1.5 pl-3 text-sm transition-colors [@media(pointer:coarse)]:py-3",
                  currentSection === s.id ? "border-ink font-medium text-ink" : "border-transparent text-secondary hover:text-ink",
                )}
              >
                {s.label}
              </a>
            </li>
          ))}
        </ul>
      </nav>
    </div>
  );
}

/** Every model a provider offers: its name, which steps of an answer it is used for, and whether it can run now. */
function ModelList({ models, hasKey }: { models: { id: string; roles: string[]; enabled: boolean }[]; hasKey: boolean }) {
  if (models.length === 0) return <span className="text-sm text-secondary">No models listed</span>;
  return (
    <ul className="space-y-1.5">
      {models.map((m) => (
        <li key={m.id} className="flex flex-wrap items-center gap-x-2 gap-y-1">
          {/* A fixed column for the name from tablet width up, so the tags of every model line up. */}
          <span className={cx("font-mono text-sm sm:min-w-[190px]", m.enabled ? "text-ink" : "text-secondary")}>{m.id}</span>
          <span className="text-xs text-secondary">{m.roles.map(roleName).join(" · ")}</span>
          {!m.enabled && <span className="text-xs text-secondary">{hasKey ? "Not enabled" : "Needs a key"}</span>}
        </li>
      ))}
    </ul>
  );
}
