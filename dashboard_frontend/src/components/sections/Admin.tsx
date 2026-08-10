import React, { useEffect, useState } from 'react';
import { CheckCircle2, XCircle, RefreshCw, Users } from 'lucide-react';
import { Card, CardHeader, Button, Badge, Select, Spinner, EmptyState, ErrorBanner, PageHeader } from '../ui';
import { getAdminClients, reviewClient } from '../../api';
import type { AdminClient } from '../../types';

export const Admin: React.FC = () => {
  const [clients, setClients] = useState<AdminClient[] | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState<string | null>(null);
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
        ? rows.map((c) =>
            c.clerk_user_id === id
              ? { ...c, approval_status: status, plan: (grantPlan || c.plan) as AdminClient['plan'] }
              : c
          )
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

  return (
    <div>
      <PageHeader
        title="Admin"
        sub="Review and approve client plans."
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
                    <div className="font-bold text-slate-900 truncate">{c.business_name || c.email}</div>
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
