import React, { useMemo, useState } from 'react';
import {
  CheckCircle2,
  XCircle,
  FileText,
  Search,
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
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyState,
  ErrorBanner,
  Field,
  Input,
  LoadError,
  PageHeader,
  RefreshButton,
  Select,
  SkeletonRows,
  Tabs,
  toast,
} from '../ui';
import { BrandIcon, type Brand } from '../BrandIcon';
import { PostBadges } from '../PostBadges';
import { PostViewer } from '../PostViewer';
import {
  getAdminContentPost,
  reviewClient,
  getAdminClientDetail,
  getAdminClientWorkflows,
  triggerAdminRun,
  updateAdminSchedule,
  cancelWorkflow,
  deactivateClient,
  reactivateClient,
} from '../../api';
import { KEYS, useAdminClients, useAdminContent, useAdminLeads } from '../../lib/data';
import { mutate, useResource } from '../../lib/resource';
import type { AdminClient, AdminClientDetail, AdminContentPost, AdminScheduleFields, AdminWorkflowSummary, CmsPost } from '../../types';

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

const APPROVAL_COLOR = { approved: 'emerald', rejected: 'rose', pending: 'amber' } as const;

/** Clients' content, optionally just one client's. Read-only: it is theirs to change. */
const ContentList: React.FC<{ clientId?: string; names?: Map<string, string> }> = ({ clientId, names }) => {
  const content = useAdminContent();
  const [filter, setFilter] = useState<'all' | CmsPost['status']>('all');
  const [query, setQuery] = useState('');
  const [limit, setLimit] = useState(30);
  const [openId, setOpenId] = useState<string | null>(null);

  const mine = useMemo(
    () => (content.data ?? []).filter((p) => !clientId || p.clerk_user_id === clientId),
    [content.data, clientId]
  );
  const owner = (p: AdminContentPost) => names?.get(p.clerk_user_id) || p.website_name || p.owner_email || 'Unknown client';
  const q = query.trim().toLowerCase();
  const rows = mine.filter(
    (p) => (filter === 'all' || p.status === filter) && (!q || `${p.title} ${owner(p)}`.toLowerCase().includes(q))
  );
  const count = (s: CmsPost['status']) => mine.filter((p) => p.status === s).length;
  const open = mine.find((p) => p.id === openId);

  if (content.loading) return <SkeletonRows rows={4} className="h-16" />;
  if (!content.data) return <LoadError message={content.error} onRetry={() => void content.reload()} />;
  if (mine.length === 0)
    return (
      <EmptyState
        icon={<FileText className="w-8 h-8" />}
        title={clientId ? 'This client has no content yet' : 'No client has content yet'}
        sub="Articles and podcasts appear here as soon as they’re made."
      />
    );

  return (
    <div>
      <div className="flex flex-col-reverse lg:flex-row lg:items-center justify-between gap-3">
        <Tabs
          value={filter}
          onChange={setFilter}
          items={[
            { id: 'all', label: 'All', count: mine.length },
            { id: 'draft', label: 'Drafts', count: count('draft') },
            { id: 'approved', label: 'Approved', count: count('approved') },
            { id: 'published', label: 'Published', count: count('published') },
            { id: 'rejected', label: 'Rejected', count: count('rejected') },
          ]}
        />
        <SearchBox value={query} onChange={setQuery} label={clientId ? 'Search titles' : 'Search title or client'} />
      </div>
      {rows.length === 0 ? (
        <EmptyState title="Nothing matches" />
      ) : (
        <div className="mt-4 divide-y divide-slate-100">
          {rows.slice(0, limit).map((p) => (
            <button key={p.id} onClick={() => setOpenId(p.id)} className="group block w-full py-4 text-left cursor-pointer">
              <PostBadges post={p} />
              <span className="mt-1.5 block font-bold text-slate-900 group-hover:text-emerald-700 line-clamp-1">{p.title}</span>
              {!clientId && <span className="block text-sm text-slate-500 truncate">{owner(p)}</span>}
            </button>
          ))}
        </div>
      )}
      {rows.length > limit && (
        <Button variant="secondary" className="mt-4 w-full" onClick={() => setLimit(limit + 50)}>
          Show more ({rows.length - limit} left)
        </Button>
      )}
      {open && <PostViewer key={open.id} post={open} load={getAdminContentPost} onClose={() => setOpenId(null)} />}
    </div>
  );
};

const SearchBox: React.FC<{ value: string; onChange: (v: string) => void; label: string }> = ({ value, onChange, label }) => (
  <div className="relative sm:w-64 shrink-0">
    <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-400" />
    <Input value={value} onChange={(e) => onChange(e.target.value)} placeholder={label} aria-label={label} className="!pl-9" />
  </div>
);

export const Admin: React.FC = () => {
  const clients = useAdminClients();
  const leads = useAdminLeads();
  const content = useAdminContent();
  const [tab, setTab] = useState<'clients' | 'content' | 'leads'>('clients');
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const names = useMemo(
    () => new Map((clients.data ?? []).map((c) => [c.clerk_user_id, c.business_name || c.email])),
    [clients.data]
  );

  if (selectedId) {
    return <ClientDetail clerkUserId={selectedId} onBack={() => setSelectedId(null)} />;
  }

  return (
    <div>
      <PageHeader
        title="Admin"
        sub="Every client, everything they've made, and who's asked about a demo."
        action={
          <RefreshButton
            busy={clients.fetching || content.fetching || leads.fetching}
            onClick={() => {
              void clients.reload();
              void content.reload();
              void leads.reload();
            }}
          />
        }
      />
      <div className="mb-5">
        <Tabs
          value={tab}
          onChange={setTab}
          items={[
            { id: 'clients', label: 'Clients', count: clients.data?.length },
            { id: 'content', label: 'All content', count: content.data?.length },
            { id: 'leads', label: 'Demo leads', count: leads.data?.length },
          ]}
        />
      </div>

      {tab === 'clients' && <ClientList onOpen={setSelectedId} />}
      {tab === 'content' && (
        <Card className="p-5 sm:p-6">
          <ContentList names={names} />
        </Card>
      )}
      {tab === 'leads' &&
        (leads.loading ? (
          <SkeletonRows rows={3} className="h-14" />
        ) : !leads.data ? (
          <LoadError message={leads.error} onRetry={() => void leads.reload()} />
        ) : (
          <Card>
            {leads.data.length === 0 ? (
              <EmptyState icon={<Mail className="w-8 h-8" />} title="No demo leads yet" sub="Contacts left on the demo page appear here." />
            ) : (
              <div className="divide-y divide-slate-100">
                {leads.data.map((l) => (
                  <div key={l.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 px-6 py-4 text-sm">
                    <span className="font-semibold text-slate-900 break-all">{l.contact}</span>
                    <span className="text-slate-500">
                      {l.source.replace(/_/g, ' ')}, {new Date(l.created_at).toLocaleString()}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </Card>
        ))}
    </div>
  );
};

const ClientList: React.FC<{ onOpen: (id: string) => void }> = ({ onOpen }) => {
  const clients = useAdminClients();
  const [filter, setFilter] = useState<'all' | AdminClient['approval_status']>('all');
  const [query, setQuery] = useState('');
  const [busy, setBusy] = useState<string | null>(null);
  // The client already asked for a plan during sign-up; this only holds an
  // admin's choice to grant a different one.
  const [planOverrides, setPlanOverrides] = useState<Record<string, string>>({});

  const all = clients.data ?? [];
  // Whoever is waiting on a decision comes first. The order is fixed when the
  // set of clients changes, not on every click: re-sorting after an approval
  // would slide a different client under the admin's cursor.
  const ids = all.map((c) => c.clerk_user_id).join();
  const order = useMemo(() => {
    const sorted = [...all].sort((a, b) => Number(b.approval_status === 'pending') - Number(a.approval_status === 'pending'));
    return new Map(sorted.map((c, i) => [c.clerk_user_id, i]));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ids]);

  const q = query.trim().toLowerCase();
  const rows = all
    .filter(
      (c) =>
        (filter === 'all' || c.approval_status === filter) &&
        (!q || [c.business_name, c.contact_name, c.email, c.whatsapp_phone, c.website_url].join(' ').toLowerCase().includes(q))
    )
    .sort((a, b) => order.get(a.clerk_user_id)! - order.get(b.clerk_user_id)!);
  const count = (s: AdminClient['approval_status']) => all.filter((c) => c.approval_status === s).length;

  const review = async (client: AdminClient, status: 'approved' | 'rejected') => {
    const id = client.clerk_user_id;
    // Show the decision at once; put the old row back if the server refuses.
    const put = (row: AdminClient) =>
      mutate<AdminClient[]>(KEYS.adminClients, (list) => list.map((c) => (c.clerk_user_id === id ? row : c)));
    const grantPlan = status === 'approved' ? planOverrides[id] : undefined;
    const plan = (grantPlan || client.plan) as AdminClient['plan'];
    setBusy(`${id}:${status}`);
    put({
      ...client,
      approval_status: status,
      plan,
      // Mirrors the server's _stamp_demo_grant().
      demo_runs_remaining: status === 'approved' && plan === 'demo' ? 2 : client.demo_runs_remaining,
    });
    try {
      await reviewClient(id, status, grantPlan || undefined);
      toast(status === 'approved' ? 'Client approved' : 'Client rejected');
    } catch (e) {
      put(client);
      toast(e instanceof Error ? e.message : 'Failed to update client.', true);
    } finally {
      setBusy(null);
    }
  };

  if (clients.loading) return <SkeletonRows rows={5} className="h-24" />;
  if (!clients.data) return <LoadError message={clients.error} onRetry={() => void clients.reload()} />;

  return (
    <Card className="p-5 sm:p-6">
      <div className="flex flex-col-reverse lg:flex-row lg:items-center justify-between gap-3">
        <Tabs
          value={filter}
          onChange={setFilter}
          items={[
            { id: 'all', label: 'All', count: all.length },
            { id: 'pending', label: 'To review', count: count('pending') },
            { id: 'approved', label: 'Approved', count: count('approved') },
            { id: 'rejected', label: 'Rejected', count: count('rejected') },
          ]}
        />
        <SearchBox value={query} onChange={setQuery} label="Search clients" />
      </div>
      {rows.length === 0 ? (
        <EmptyState icon={<Users className="w-8 h-8" />} title={all.length ? 'Nothing matches' : 'No clients yet'} />
      ) : (
        <div className="mt-4 divide-y divide-slate-100">
          {rows.map((c) => (
            <div key={c.clerk_user_id} className="flex flex-col md:flex-row md:items-center justify-between gap-x-6 gap-y-3 py-4">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    onClick={() => onOpen(c.clerk_user_id)}
                    className="font-bold text-slate-900 hover:text-emerald-700 hover:underline cursor-pointer text-left"
                  >
                    {c.business_name || c.email || 'No name given'}
                  </button>
                  <Badge color={APPROVAL_COLOR[c.approval_status]}>
                    {c.approval_status === 'pending' ? 'To review' : c.approval_status === 'approved' ? 'Approved' : 'Rejected'}
                  </Badge>
                  {c.plan === 'demo' && (
                    <Badge color="amber">
                      Demo, {c.demo_runs_remaining} {c.demo_runs_remaining === 1 ? 'run' : 'runs'} left
                    </Badge>
                  )}
                  {c.deactivated_at && <Badge color="rose">Deactivated</Badge>}
                </div>
                <div className="text-sm text-slate-600 truncate mt-1">{[c.contact_name, c.email].filter(Boolean).join(', ')}</div>
                <div className="text-sm text-slate-500 truncate">
                  {[c.website_url, c.whatsapp_phone].filter(Boolean).join(', ') || 'No details submitted'}
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2 shrink-0">
                {c.approval_status !== 'approved' && (
                  <Select
                    aria-label="Plan to grant"
                    value={planOverrides[c.clerk_user_id] ?? c.plan}
                    onChange={(e) => setPlanOverrides((prev) => ({ ...prev, [c.clerk_user_id]: e.target.value }))}
                    className="!w-auto"
                  >
                    <option value="">No plan requested</option>
                    <option value="starter">Starter</option>
                    <option value="growth">Growth</option>
                    <option value="pro">Pro</option>
                    <option value="demo">Demo (2 days)</option>
                  </Select>
                )}
                {c.approval_status === 'pending' && (
                  <Button
                    variant="danger"
                    loading={busy === `${c.clerk_user_id}:rejected`}
                    disabled={!!busy}
                    onClick={() => review(c, 'rejected')}
                  >
                    <XCircle className="w-4 h-4" /> Reject
                  </Button>
                )}
                {c.approval_status !== 'approved' && (
                  <Button loading={busy === `${c.clerk_user_id}:approved`} disabled={!!busy} onClick={() => review(c, 'approved')}>
                    <CheckCircle2 className="w-4 h-4" /> Approve
                  </Button>
                )}
                {c.approval_status === 'approved' && (
                  <Button variant="secondary" onClick={() => onOpen(c.clerk_user_id)}>
                    Open
                  </Button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </Card>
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
  const detailRes = useResource<AdminClientDetail>(`admin-client:${clerkUserId}`, () => getAdminClientDetail(clerkUserId));
  const workflowsRes = useResource<AdminWorkflowSummary[]>(`admin-workflows:${clerkUserId}`, () =>
    getAdminClientWorkflows(clerkUserId)
  );
  const detail = detailRes.data;
  const workflows = workflowsRes.data;
  const [error, setError] = useState('');
  const [busyWf, setBusyWf] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [ranJustNow, setRanJustNow] = useState(false);

  // Schedule editor — holds only what the admin has changed since the last
  // save, so a background refresh can't overwrite a half-finished edit.
  const [edits, setEdits] = useState<Partial<AdminScheduleFields>>({});
  const p = detail?.profile;
  const plan = edits.plan ?? (p?.plan || 'starter');
  const timezone = edits.timezone ?? (p?.timezone || 'Asia/Kolkata');
  const runHour = edits.run_hour_local ?? p?.run_hour_local ?? 8;
  const publishHour = edits.publish_hour_local ?? p?.publish_hour_local ?? -1;
  const anchorWeekday = edits.anchor_weekday ?? p?.anchor_weekday ?? 0;
  const edit = (fields: Partial<AdminScheduleFields>) => setEdits((e) => ({ ...e, ...fields }));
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
    void detailRes.reload();
    void workflowsRes.reload();
  };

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
      const { profile } = await (detail.profile.deactivated_at ? reactivateClient : deactivateClient)(clerkUserId);
      const { deactivated_at } = profile;
      mutate<AdminClientDetail>(`admin-client:${clerkUserId}`, (d) => ({ ...d, profile: { ...d.profile, deactivated_at } }));
      mutate<AdminClient[]>(KEYS.adminClients, (rows) =>
        rows.map((c) => (c.clerk_user_id === clerkUserId ? { ...c, deactivated_at } : c))
      );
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
      const { profile } = await updateAdminSchedule(clerkUserId, edits);
      mutate<AdminClientDetail>(`admin-client:${clerkUserId}`, (d) => ({ ...d, profile: { ...d.profile, ...profile } }));
      mutate<AdminClient[]>(KEYS.adminClients, (rows) =>
        rows.map((c) => (c.clerk_user_id === clerkUserId ? { ...c, ...profile } : c))
      );
      setEdits({});
      setScheduleSaved(true);
      setTimeout(() => setScheduleSaved(false), 2500);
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

      {!detail ? (
        detailRes.loading ? (
          <SkeletonRows rows={3} className="h-40" />
        ) : (
          <LoadError message={detailRes.error} onRetry={load} />
        )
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
                        {status.replace(/_/g, ' ')}: {count}
                      </Badge>
                    ))}
                  </div>
                </div>
              </div>
            </Card>

            <Card>
              <CardHeader title="Connected platforms" />
              <div className="p-6 space-y-2 text-sm">
                {(
                  [
                    ['linkedin', 'LinkedIn', detail.connections.linkedin],
                    ['x', 'X', detail.connections.twitter],
                    ['instagram', 'Instagram', detail.connections.instagram],
                    ['facebook', 'Facebook', detail.connections.facebook],
                    ['googlebusiness', 'Google Business Profile', detail.connections.googlebusiness],
                  ] as Array<[Brand, string, boolean]>
                ).map(([brand, label, on]) => (
                  <div key={label} className="flex items-center gap-3 py-1">
                    <BrandIcon brand={brand} className={`w-5 h-5 ${on ? '' : 'opacity-50'}`} />
                    <span className="min-w-0 flex-1 truncate text-slate-800">
                      {label}
                      {brand === 'linkedin' && detail.connections.linkedin_org && (
                        <span className="text-slate-500"> ({detail.connections.linkedin_org})</span>
                      )}
                    </span>
                    <Badge color={on ? 'emerald' : 'slate'}>{on ? 'Connected' : 'Not connected'}</Badge>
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
                  <Select value={plan} onChange={(e) => edit({ plan: e.target.value as AdminScheduleFields['plan'] })}>
                    <option value="starter">Starter (weekly)</option>
                    <option value="growth">Growth (3-day)</option>
                    <option value="pro">Pro (weekdays)</option>
                    <option value="demo">Demo (2 days, runs automatically)</option>
                  </Select>
                </Field>
                <Field label="Topics time">
                  <Select value={runHour} onChange={(e) => edit({ run_hour_local: Number(e.target.value) })}>
                    {HOURS.map((h) => (
                      <option key={h} value={h}>
                        {h === 0 ? '12 AM' : h < 12 ? `${h} AM` : h === 12 ? '12 PM' : `${h - 12} PM`}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field label="Publish time">
                  <Select value={publishHour} onChange={(e) => edit({ publish_hour_local: Number(e.target.value) })}>
                    <option value={-1}>Immediately after approval</option>
                    {HOURS.map((h) => (
                      <option key={h} value={h}>
                        {h === 0 ? '12 AM' : h < 12 ? `${h} AM` : h === 12 ? '12 PM' : `${h - 12} PM`}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field label="Timezone">
                  <Select value={timezone} onChange={(e) => edit({ timezone: e.target.value })}>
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
                  onChange={(e) => edit({ anchor_weekday: Number(e.target.value) })}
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
                <Button onClick={saveSchedule} loading={savingSchedule} disabled={Object.keys(edits).length === 0}>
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

          <Card className="mb-5">
            <CardHeader title="Content" sub="Everything made for this client." />
            <div className="p-5 sm:p-6">
              <ContentList clientId={clerkUserId} />
            </div>
          </Card>

          <Card>
            <CardHeader title="Workflow history" sub="Abandon any non-terminal row stuck on this client's number." />
            <div className="p-6">
              {!workflows ? (
                workflowsRes.loading ? (
                  <SkeletonRows rows={3} className="h-16" />
                ) : (
                  <LoadError message={workflowsRes.error} onRetry={() => void workflowsRes.reload()} />
                )
              ) : workflows.length === 0 ? (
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
                              <Badge color={STATUS_COLOR[w.status] || 'slate'}>{w.status.replace(/_/g, ' ')}</Badge>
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
                                  {entry.status.replace(/_/g, ' ')}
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
