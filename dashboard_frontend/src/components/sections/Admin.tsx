import React, { useEffect, useState } from 'react';
import {
  CheckCircle2,
  XCircle,
  RefreshCw,
  Users,
  ArrowLeft,
  PlayCircle,
  StopCircle,
  Save,
  Check,
  UserX,
  UserCheck,
  ChevronDown,
  ChevronUp,
  Mail,
} from 'lucide-react';
import { Card, CardHeader, Button, Field, Select, Badge, Spinner, EmptyState, ErrorBanner, PageHeader } from '../ui';
import {
  getAdminClients,
  getAdminLeads,
  reviewClient,
  getAdminClientDetail,
  getAdminClientWorkflows,
  triggerAdminRun,
  updateAdminSchedule,
  cancelWorkflow,
  deactivateClient,
  reactivateClient,
} from '../../api';
import type { AdminClient, AdminClientDetail, AdminWorkflowSummary, DemoLead } from '../../types';

const TIMEZONES = [
  'Asia/Kolkata',
  'Asia/Dubai',
  'Asia/Singapore',
  'Asia/Tokyo',
  'Europe/London',
  'Europe/Berlin',
  'America/New_York',
  'America/Los_Angeles',
  'Australia/Sydney',
  'UTC',
];
const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const HOURS = Array.from({ length: 24 }, (_, h) => h);
const TERMINAL_STATUSES = new Set(['approved', 'rejected', 'error']);

export const Admin: React.FC = () => {
  const [clients, setClients] = useState<AdminClient[] | null>(null);
  const [leads, setLeads] = useState<DemoLead[] | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  // The client already requested a plan via the dashboard's plan-selection
  // screen before ever reaching this queue — this only tracks an admin
  // choosing to grant something DIFFERENT than what was requested. Keyed
  // separately from `clients` so editing it doesn't require touching the
  // list itself, and so it survives Approve's optimistic update.
  const [planOverrides, setPlanOverrides] = useState<Record<string, string>>({});
  const planFor = (c: AdminClient) => planOverrides[c.clerk_user_id] ?? c.plan;

  // Pending first — this list is a review queue, so whoever is waiting on a
  // decision belongs at the top. Applied only when loading the list fresh
  // (mount / Refresh), never after an approve or reject: re-sorting in
  // response to a click yanks the row the admin just acted on out from under
  // their cursor and slides a different client into that position.
  const sortPendingFirst = (rows: AdminClient[]): AdminClient[] =>
    [...rows].sort(
      (a, b) => Number(b.approval_status === 'pending') - Number(a.approval_status === 'pending')
    );

  const load = () => {
    setError('');
    getAdminLeads()
      .then((d) => setLeads(d.leads))
      .catch(() => {
        /* leads are a secondary panel — a failure here shouldn't block the client list from loading */
      });
    return getAdminClients()
      .then((d) => setClients(sortPendingFirst(d.clients)))
      .catch((e) => setError(e instanceof Error ? e.message : 'Failed to load clients.'));
  };

  useEffect(() => {
    void load();
  }, []);

  const review = async (id: string, status: 'approved' | 'rejected') => {
    // Update in place and immediately, then reconcile with the server.
    //
    // Previously this awaited the POST, fired an un-awaited load(), and
    // cleared `busy` in a finally that ran while that refetch was still in
    // flight. For the length of the round-trip the row therefore still
    // rendered the OLD approval_status with a re-enabled button, so the
    // click looked like it had done nothing and a second click landed in
    // that window — the server had already applied the first one (both
    // requests return 200; the double-apply was invisible because approving
    // twice is idempotent). Writing the new status straight into state
    // disables the button on the same tick, which both gives instant
    // feedback and makes the second click impossible.
    setBusy(`${id}:${status}`);
    setError('');
    const previous = clients;
    // Only relevant on approve — a granted plan on a rejection is meaningless.
    const grantPlan = status === 'approved' ? planOverrides[id] : undefined;
    setClients((rows) =>
      rows
        ? rows.map((c) => {
            if (c.clerk_user_id !== id) return c;
            const effectivePlan = (grantPlan || c.plan) as AdminClient['plan'];
            // Mirrors the server's _stamp_demo_grant() so the demo badge
            // appears on the same tick as everything else here, instead of
            // waiting for a manual Refresh. Reconciled with the real value
            // (including the exact next_run_at the server computed) on next load().
            const isNewDemoGrant = status === 'approved' && effectivePlan === 'demo';
            return {
              ...c,
              approval_status: status,
              plan: effectivePlan,
              demo_expires_at: isNewDemoGrant
                ? new Date(Date.now() + 3 * 24 * 60 * 60 * 1000).toISOString()
                : c.demo_expires_at,
              demo_runs_remaining: isNewDemoGrant ? 2 : c.demo_runs_remaining,
            };
          })
        : rows
    );
    try {
      await reviewClient(id, status, grantPlan || undefined);
    } catch (e) {
      setClients(previous); // roll back the optimistic change
      setError(e instanceof Error ? e.message : 'Failed to update client.');
    } finally {
      setBusy(null);
    }
  };

  if (selectedId) {
    return <ClientDetail clerkUserId={selectedId} onBack={() => setSelectedId(null)} />;
  }

  return (
    <div>
      <PageHeader
        title="Admin"
        sub="Review client plans, and open a client for detailed controls."
        action={
          <button
            onClick={() => void load()}
            className="inline-flex items-center gap-1.5 text-sm font-semibold text-slate-500 hover:text-emerald-700 cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" /> Refresh
          </button>
        }
      />
      {error && (
        <div className="mb-5">
          <ErrorBanner message={error} />
        </div>
      )}

      {leads !== null && leads.length > 0 && (
        <Card className="mb-5">
          <CardHeader
            title="Demo page leads"
            sub="Contacts left by visitors who weren't ready for the full sign-up."
          />
          <div className="p-6">
            <div className="space-y-2">
              {leads.map((l) => (
                <div
                  key={l.id}
                  className="flex items-center justify-between gap-4 p-3 border border-slate-200 rounded-xl text-sm"
                >
                  <div className="flex items-center gap-2.5 min-w-0">
                    <Mail className="w-4 h-4 text-slate-400 shrink-0" />
                    <span className="font-semibold text-slate-800 truncate">{l.contact}</span>
                  </div>
                  <div className="flex items-center gap-3 shrink-0 text-slate-400">
                    <Badge>{l.source}</Badge>
                    <span className="text-xs">{new Date(l.created_at).toLocaleString()}</span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </Card>
      )}

      <Card>
        <CardHeader title="Clients" />
        <div className="p-6">
          {clients === null ? (
            <Spinner />
          ) : clients.length === 0 ? (
            <EmptyState icon={<Users className="w-8 h-8" />} title="No clients yet" />
          ) : (
            <div className="space-y-3">
              {clients.map((c) => (
                <div
                  key={c.clerk_user_id}
                  className="flex items-center justify-between gap-4 p-4 border border-slate-200 rounded-2xl"
                >
                  <div className="min-w-0">
                    <button
                      onClick={() => setSelectedId(c.clerk_user_id)}
                      className="font-bold text-slate-900 truncate hover:text-emerald-700 hover:underline cursor-pointer text-left"
                    >
                      {c.business_name || c.email}
                    </button>
                    <div className="text-sm text-slate-500 truncate">
                      {c.contact_name ? `${c.contact_name} · ` : ''}
                      {c.email}
                    </div>
                    {/* The details submitted at onboarding — an admin is being
                        asked to approve this client, so show them what they're
                        approving rather than just a name and a plan badge. */}
                    <div className="text-xs text-slate-400 truncate mt-0.5">
                      {[c.website_url, c.whatsapp_phone].filter(Boolean).join('  ·  ') || 'No details submitted'}
                    </div>
                    <div className="flex items-center gap-2 mt-1.5">
                      <Select
                        value={planFor(c)}
                        onChange={(e) =>
                          setPlanOverrides((prev) => ({ ...prev, [c.clerk_user_id]: e.target.value }))
                        }
                        disabled={c.approval_status === 'approved'}
                        className="!w-auto !py-1 !px-2 !text-xs"
                      >
                        <option value="">No plan requested</option>
                        <option value="starter">Starter</option>
                        <option value="growth">Growth</option>
                        <option value="pro">Pro</option>
                        <option value="demo">Demo (2 days)</option>
                      </Select>
                      <Badge
                        color={
                          c.approval_status === 'approved'
                            ? 'emerald'
                            : c.approval_status === 'rejected'
                            ? 'rose'
                            : 'amber'
                        }
                      >
                        {c.approval_status}
                      </Badge>
                      {/* Approving with plan "demo" stamps these server-side
                          — this only renders once that round-trip has landed
                          back in `clients` via load()/optimistic update. */}
                      {c.plan === 'demo' && (
                        <Badge color="amber">
                          Demo — {c.demo_runs_remaining ?? 2} run{c.demo_runs_remaining === 1 ? '' : 's'} left
                        </Badge>
                      )}
                      {c.deactivated_at && <Badge color="rose">Deactivated</Badge>}
                    </div>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    {/* Busy is keyed by id AND action so only the button that
                        was actually clicked shows a spinner — keying on the
                        id alone span both buttons in the row at once. */}
                    <Button
                      variant="danger"
                      loading={busy === `${c.clerk_user_id}:rejected`}
                      disabled={c.approval_status === 'rejected'}
                      onClick={() => review(c.clerk_user_id, 'rejected')}
                    >
                      <XCircle className="w-4 h-4" /> Reject
                    </Button>
                    <Button
                      loading={busy === `${c.clerk_user_id}:approved`}
                      disabled={c.approval_status === 'approved'}
                      onClick={() => review(c.clerk_user_id, 'approved')}
                    >
                      <CheckCircle2 className="w-4 h-4" /> Approve
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </Card>
    </div>
  );
};

const STATUS_COLOR: Record<string, 'emerald' | 'rose' | 'amber' | 'slate'> = {
  approved: 'emerald',
  rejected: 'rose',
  error: 'rose',
  waiting_approval: 'amber',
  preview_sent: 'amber',
  waiting_selection: 'amber',
  // Phase 3: two-page topic list + Change focus
  loading_more: 'amber',
  waiting_focus: 'amber',
  waiting_custom: 'amber',
  researching_focus: 'amber',
  generating: 'amber',
  researching_topics: 'amber',
  submitted: 'slate',
};

const ClientDetail: React.FC<{ clerkUserId: string; onBack: () => void }> = ({ clerkUserId, onBack }) => {
  const [detail, setDetail] = useState<AdminClientDetail | null>(null);
  const [workflows, setWorkflows] = useState<AdminWorkflowSummary[] | null>(null);
  const [error, setError] = useState('');
  const [busyWf, setBusyWf] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [ranJustNow, setRanJustNow] = useState(false);

  // Schedule editor — seeded from the loaded profile, only sent to the
  // server on explicit Save (not live-synced) so an admin can freely change
  // several fields before committing, same UX as the client's own WhatsApp
  // Flow schedule card.
  const [plan, setPlan] = useState<'starter' | 'growth' | 'pro' | 'demo'>('starter');
  const [timezone, setTimezone] = useState('Asia/Kolkata');
  const [runHour, setRunHour] = useState(8);
  const [publishHour, setPublishHour] = useState(-1);
  const [anchorWeekday, setAnchorWeekday] = useState(0);
  const [savingSchedule, setSavingSchedule] = useState(false);
  const [scheduleSaved, setScheduleSaved] = useState(false);

  // Two-click confirm rather than a modal (none exists in ui.tsx) — first
  // click arms it, second click within the same render actually fires.
  // Deactivating is reversible (see admin_routes.py's deactivate_client
  // docstring: nothing else this client owns is touched), but it does
  // immediately cut off their dashboard access and automatic runs, so it
  // shouldn't fire on a single misclick.
  const [confirmingDeactivate, setConfirmingDeactivate] = useState(false);
  const [deactivating, setDeactivating] = useState(false);

  // Which workflow row's status timeline is expanded — one at a time is
  // plenty for a debugging view, keeps this a single string instead of a set.
  const [expandedWf, setExpandedWf] = useState<string | null>(null);

  const load = () => {
    setError('');
    Promise.all([getAdminClientDetail(clerkUserId), getAdminClientWorkflows(clerkUserId)])
      .then(([d, w]) => {
        setDetail(d);
        setWorkflows(w.workflows);
        setConfirmingDeactivate(false);
        setPlan((d.profile.plan || 'starter') as 'starter' | 'growth' | 'pro' | 'demo');
        setTimezone(d.profile.timezone || 'Asia/Kolkata');
        setRunHour(d.profile.run_hour_local ?? 8);
        setPublishHour(d.profile.publish_hour_local ?? -1);
        setAnchorWeekday(d.profile.anchor_weekday ?? 0);
      })
      .catch((e) => setError(e instanceof Error ? e.message : 'Failed to load client.'));
  };

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clerkUserId]);

  const handleAbandon = async (workflowId: string) => {
    setBusyWf(workflowId);
    setError('');
    try {
      await cancelWorkflow(workflowId);
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to abandon workflow.');
    } finally {
      setBusyWf(null);
    }
  };

  const handleRunNow = async () => {
    setRunning(true);
    setError('');
    setRanJustNow(false);
    try {
      await triggerAdminRun(clerkUserId);
      setRanJustNow(true);
      // The run happens in a background task server-side — give it a moment
      // then refresh so the new workflow shows up in the list below.
      setTimeout(load, 3000);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to trigger run.');
    } finally {
      setRunning(false);
    }
  };

  const handleToggleDeactivate = async () => {
    if (!detail) return;
    if (!detail.profile.deactivated_at && !confirmingDeactivate) {
      setConfirmingDeactivate(true);
      return;
    }
    setConfirmingDeactivate(false);
    setDeactivating(true);
    setError('');
    try {
      if (detail.profile.deactivated_at) {
        await reactivateClient(clerkUserId);
      } else {
        await deactivateClient(clerkUserId);
      }
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to update client status.');
    } finally {
      setDeactivating(false);
    }
  };

  const saveSchedule = async () => {
    setSavingSchedule(true);
    setError('');
    setScheduleSaved(false);
    try {
      await updateAdminSchedule(clerkUserId, {
        plan,
        timezone,
        run_hour_local: runHour,
        publish_hour_local: publishHour,
        anchor_weekday: anchorWeekday,
      });
      setScheduleSaved(true);
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to save schedule.');
    } finally {
      setSavingSchedule(false);
    }
  };

  return (
    <div>
      <button
        onClick={onBack}
        className="inline-flex items-center gap-1.5 text-sm font-semibold text-slate-500 hover:text-emerald-700 cursor-pointer mb-4"
      >
        <ArrowLeft className="w-4 h-4" /> Back to clients
      </button>

      {error && (
        <div className="mb-5">
          <ErrorBanner message={error} />
        </div>
      )}

      {!detail || !workflows ? (
        <Spinner />
      ) : (
        <>
          <PageHeader
            title={detail.profile.business_name || detail.profile.email}
            sub={[detail.profile.contact_name, detail.profile.email, detail.profile.whatsapp_phone]
              .filter(Boolean)
              .join('  ·  ')}
            action={
              <Button
                variant={detail.profile.deactivated_at ? 'secondary' : 'danger'}
                loading={deactivating}
                onClick={handleToggleDeactivate}
              >
                {detail.profile.deactivated_at ? (
                  <>
                    <UserCheck className="w-4 h-4" /> Reactivate
                  </>
                ) : confirmingDeactivate ? (
                  <>
                    <UserX className="w-4 h-4" /> Click again to confirm
                  </>
                ) : (
                  <>
                    <UserX className="w-4 h-4" /> Deactivate
                  </>
                )}
              </Button>
            }
          />

          <div className="grid grid-cols-1 md:grid-cols-2 gap-5 mb-5">
            <Card>
              <CardHeader title="Overview" />
              <div className="p-6 space-y-3 text-sm">
                <div className="flex items-center justify-between">
                  <span className="text-slate-500">Plan</span>
                  <Badge color={detail.profile.plan ? 'emerald' : 'slate'}>{detail.profile.plan || 'none'}</Badge>
                </div>
                {detail.profile.plan === 'demo' && (
                  <div className="flex items-center justify-between">
                    <span className="text-slate-500">Demo runs left</span>
                    <Badge color="amber">{detail.profile.demo_runs_remaining ?? 2} of 2</Badge>
                  </div>
                )}
                {detail.profile.deactivated_at && (
                  <div className="flex items-center justify-between">
                    <span className="text-slate-500">Status</span>
                    <Badge color="rose">Deactivated {new Date(detail.profile.deactivated_at).toLocaleDateString()}</Badge>
                  </div>
                )}
                <div className="flex items-center justify-between">
                  <span className="text-slate-500">Approval status</span>
                  <Badge
                    color={
                      detail.profile.approval_status === 'approved'
                        ? 'emerald'
                        : detail.profile.approval_status === 'rejected'
                        ? 'rose'
                        : 'amber'
                    }
                  >
                    {detail.profile.approval_status}
                  </Badge>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-slate-500">Website</span>
                  <span className="text-slate-800 truncate max-w-[220px]">{detail.profile.website_url || '—'}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-slate-500">Public slug</span>
                  <span className="text-slate-800">{detail.profile.public_slug || '—'}</span>
                </div>
                <div className="pt-2 border-t border-slate-100">
                  <div className="text-slate-500 mb-1.5">Workflows ({detail.workflow_total} total)</div>
                  <div className="flex flex-wrap gap-1.5">
                    {Object.entries(detail.workflow_counts).map(([status, count]) => (
                      <Badge key={status} color={STATUS_COLOR[status] || 'slate'}>
                        {status.replace('_', ' ')}: {count}
                      </Badge>
                    ))}
                  </div>
                </div>
              </div>
            </Card>

            <Card>
              <CardHeader title="Connected platforms" />
              <div className="p-6 space-y-2 text-sm">
                {[
                  ['LinkedIn', detail.connections.linkedin, detail.connections.linkedin_org],
                  ['Twitter / X', detail.connections.twitter, ''],
                  ['Instagram', detail.connections.instagram, ''],
                  ['Google Business Profile', detail.connections.googlebusiness, ''],
                  ['Facebook', detail.connections.facebook, ''],
                ].map(([label, connected, extra]) => (
                  <div key={label as string} className="flex items-center justify-between">
                    <span className="text-slate-700">
                      {label}
                      {extra ? <span className="text-slate-400"> · {extra as string}</span> : null}
                    </span>
                    <Badge color={connected ? 'emerald' : 'slate'}>{connected ? 'Connected' : 'Not connected'}</Badge>
                  </div>
                ))}
              </div>
            </Card>
          </div>

          <Card className="mb-5">
            <CardHeader title="Schedule & plan" sub="Ongoing control — takes effect on this client's next scheduled run." />
            <div className="p-6 space-y-4">
              <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                <Field label="Plan">
                  <Select value={plan} onChange={(e) => setPlan(e.target.value as typeof plan)}>
                    <option value="starter">Starter (weekly)</option>
                    <option value="growth">Growth (3-day)</option>
                    <option value="pro">Pro (weekdays)</option>
                    <option value="demo">Demo (2 days, runs automatically)</option>
                  </Select>
                </Field>
                <Field label="Topics time">
                  <Select value={runHour} onChange={(e) => setRunHour(Number(e.target.value))}>
                    {HOURS.map((h) => (
                      <option key={h} value={h}>
                        {h === 0 ? '12 AM' : h < 12 ? `${h} AM` : h === 12 ? '12 PM' : `${h - 12} PM`}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field label="Publish time">
                  <Select value={publishHour} onChange={(e) => setPublishHour(Number(e.target.value))}>
                    <option value={-1}>Immediately after approval</option>
                    {HOURS.map((h) => (
                      <option key={h} value={h}>
                        {h === 0 ? '12 AM' : h < 12 ? `${h} AM` : h === 12 ? '12 PM' : `${h - 12} PM`}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field label="Timezone">
                  <Select value={timezone} onChange={(e) => setTimezone(e.target.value)}>
                    {TIMEZONES.map((tz) => (
                      <option key={tz} value={tz}>
                        {tz}
                      </option>
                    ))}
                  </Select>
                </Field>
              </div>
              <Field label="Weekly anchor day" hint={plan === 'starter' ? undefined : 'Only used on the Starter (weekly) plan'}>
                <Select
                  value={anchorWeekday}
                  onChange={(e) => setAnchorWeekday(Number(e.target.value))}
                  disabled={plan !== 'starter'}
                  className="!w-auto"
                >
                  {WEEKDAYS.map((d, i) => (
                    <option key={d} value={i}>
                      {d}
                    </option>
                  ))}
                </Select>
              </Field>
              <div className="flex items-center gap-3">
                <Button onClick={saveSchedule} loading={savingSchedule}>
                  {scheduleSaved ? <Check className="w-4 h-4" /> : <Save className="w-4 h-4" />}
                  {scheduleSaved ? 'Saved' : 'Save schedule'}
                </Button>
                <Button variant="secondary" onClick={handleRunNow} loading={running}>
                  <PlayCircle className="w-4 h-4" />
                  {ranJustNow ? 'Run started' : 'Run pipeline now'}
                </Button>
              </div>
            </div>
          </Card>

          <Card>
            <CardHeader title="Workflow history" sub="Abandon any non-terminal row stuck on this client's number." />
            <div className="p-6">
              {workflows.length === 0 ? (
                <EmptyState icon={<Users className="w-8 h-8" />} title="No workflows yet" />
              ) : (
                <div className="space-y-2">
                  {workflows.map((w) => {
                    const stuck = !TERMINAL_STATUSES.has(w.status);
                    const expanded = expandedWf === w.id;
                    // status_history only records transitions from when this
                    // column shipped — created_at (the implicit "submitted"
                    // moment) is prepended so the timeline never looks like
                    // it's missing its own start.
                    const timeline = [{ status: 'submitted', at: w.created_at }, ...(w.status_history || [])];
                    return (
                      <div key={w.id} className="border border-slate-200 rounded-xl text-sm overflow-hidden">
                        <div className="flex items-center justify-between gap-4 p-3">
                          <div className="min-w-0">
                            <div className="flex items-center gap-2">
                              <span className="font-semibold text-slate-800">{w.id}</span>
                              <Badge color={STATUS_COLOR[w.status] || 'slate'}>{w.status.replace('_', ' ')}</Badge>
                            </div>
                            <div className="text-slate-500 truncate">
                              {w.selected_topic || w.website_name || w.url}
                            </div>
                            <div className="text-xs text-slate-400">
                              {new Date(w.created_at).toLocaleString()}
                            </div>
                            {/* Why it failed — without this an errored run shows
                                only 'error', which says nothing about whether it
                                was a delivery block, an API outage or bad input. */}
                            {w.error_detail && (
                              <div className="text-xs text-rose-600 mt-1">{w.error_detail}</div>
                            )}
                          </div>
                          <div className="flex items-center gap-2 shrink-0">
                            <button
                              onClick={() => setExpandedWf(expanded ? null : w.id)}
                              className="inline-flex items-center gap-1 text-xs font-semibold text-slate-500 hover:text-emerald-700 cursor-pointer px-2 py-1"
                            >
                              {expanded ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                              Log
                            </button>
                            {stuck && (
                              <Button
                                variant="danger"
                                loading={busyWf === w.id}
                                onClick={() => handleAbandon(w.id)}
                              >
                                <StopCircle className="w-4 h-4" /> Abandon
                              </Button>
                            )}
                          </div>
                        </div>
                        {expanded && (
                          <div className="border-t border-slate-100 bg-slate-50 px-3 py-2 space-y-1.5">
                            {timeline.map((entry, i) => (
                              <div key={i} className="flex items-center gap-2 text-xs">
                                <Badge color={STATUS_COLOR[entry.status] || 'slate'}>
                                  {entry.status.replace('_', ' ')}
                                </Badge>
                                <span className="text-slate-500">{new Date(entry.at).toLocaleString()}</span>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </Card>
        </>
      )}
    </div>
  );
};
