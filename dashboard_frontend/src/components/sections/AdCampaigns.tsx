import React, { useEffect, useState } from 'react';
import { CheckCircle2, TrendingUp, XCircle } from 'lucide-react';
import { BrandIcon, BrandTile, type Brand } from '../BrandIcon';
import {
  Badge,
  Button,
  Card,
  CardHeader,
  ConfirmButton,
  EmptyState,
  ErrorBanner,
  Field,
  Input,
  LoadError,
  PageHeader,
  SkeletonRows,
  toast,
} from '../ui';
import { approveAdCampaign, connectAds, disconnectAds, rejectAdCampaign, setAdBudget } from '../../api';
import { KEYS, refreshConnections, useAdAccounts, useAdCampaigns } from '../../lib/data';
import { mutate } from '../../lib/resource';
import { openOAuthPopup } from '../../lib/oauth';
import type { AdAccount, AdCampaign, BusinessProfile } from '../../types';

const PLATFORMS: Record<AdAccount['platform'], { label: string; brand: Brand; sub: string }> = {
  metaads: { label: 'Meta Ads', brand: 'meta', sub: 'Ads on Facebook and Instagram.' },
  linkedinads: { label: 'LinkedIn Ads', brand: 'linkedin', sub: 'Ads for professionals and businesses.' },
};

const STATUS: Record<AdCampaign['status'], { label: string; color: 'amber' | 'emerald' | 'rose' | 'slate' }> = {
  proposed: { label: 'Needs approval', color: 'amber' },
  launching: { label: 'Launching', color: 'amber' },
  live: { label: 'Live', color: 'emerald' },
  rejected: { label: 'Rejected', color: 'rose' },
  error: { label: 'Failed to launch', color: 'rose' },
  completed: { label: 'Finished', color: 'slate' },
};

const rupees = (n: number) => `₹${n.toLocaleString('en-IN')}`;

export const AdCampaigns: React.FC<{
  profile: BusinessProfile;
  onProfile: (fields: Partial<BusinessProfile>) => void;
}> = ({ profile, onProfile }) => {
  const accounts = useAdAccounts();
  const campaigns = useAdCampaigns();
  const limit = profile.max_ad_budget_daily || 0;
  const [budget, setBudget] = useState(limit ? String(limit) : '');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState<string | null>(null);

  useEffect(() => setBudget(limit ? String(limit) : ''), [limit]);

  const run = async (key: string, work: () => Promise<void>) => {
    setBusy(key);
    setError('');
    try {
      await work();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Something went wrong. Please try again.');
    } finally {
      setBusy(null);
    }
  };

  // Approving spends real money. The buttons go away the moment it is
  // confirmed, and the server also refuses anything not still "proposed", so
  // a campaign can't be launched twice.
  const review = (c: AdCampaign, action: 'approve' | 'reject') =>
    run(`${action}-${c.id}`, async () => {
      const put = (row: AdCampaign) =>
        mutate<AdCampaign[]>(KEYS.adCampaigns, (rows) => rows.map((r) => (r.id === c.id ? row : r)));
      put({ ...c, status: action === 'approve' ? 'launching' : 'rejected' });
      try {
        const d = action === 'approve' ? await approveAdCampaign(c.id) : await rejectAdCampaign(c.id);
        put(d.campaign);
        toast(action === 'approve' ? 'Campaign is live' : 'Campaign rejected');
      } catch (e) {
        put(c);
        void campaigns.reload(); // a failed launch changes its status on the server
        throw e;
      }
    });

  const saveBudget = (e: React.FormEvent) => {
    e.preventDefault();
    const amount = Number(budget);
    if (!(amount > 0)) return setError('Enter a daily limit above ₹0.');
    void run('budget', async () => {
      await setAdBudget(amount);
      onProfile({ max_ad_budget_daily: amount });
      toast('Daily limit saved');
    });
  };

  return (
    <div className="space-y-6">
      <PageHeader title="Ad Campaigns" sub="We suggest campaigns for your approved articles. Nothing is spent until you approve it." />
      {error && <ErrorBanner message={error} />}

      <Card>
        <CardHeader title="Ad accounts" />
        {accounts.error && !accounts.data ? (
          <div className="p-6">
            <LoadError message={accounts.error} onRetry={() => void accounts.reload()} />
          </div>
        ) : (
          <div className="divide-y divide-slate-100">
            {(Object.keys(PLATFORMS) as AdAccount['platform'][]).map((id) => {
              const p = PLATFORMS[id];
              const account = accounts.data?.find((a) => a.platform === id);
              return (
                <div key={id} className="flex flex-wrap items-center gap-x-4 gap-y-3 px-5 sm:px-6 py-4">
                  <BrandTile brand={p.brand} />
                  <div className="min-w-0 flex-1 basis-48">
                    <div className="font-bold text-slate-900">{p.label}</div>
                    <div className="text-sm text-slate-500">{account ? account.ad_account_name || 'Ready to run ads.' : p.sub}</div>
                  </div>
                  {!accounts.data ? (
                    <div className="h-10 w-24 rounded-xl bg-slate-100 animate-pulse" />
                  ) : account ? (
                    <div className="flex items-center gap-3">
                      <Badge color="emerald">
                        <CheckCircle2 className="w-3 h-3" /> Connected
                      </Badge>
                      <ConfirmButton
                        confirmLabel={`Disconnect ${p.label}?`}
                        loading={busy === id}
                        onConfirm={() =>
                          run(id, async () => {
                            await disconnectAds(id);
                            mutate<AdAccount[]>(KEYS.adAccounts, (rows) => rows.filter((a) => a.platform !== id));
                            toast(`${p.label} disconnected`);
                          })
                        }
                      >
                        Disconnect
                      </ConfirmButton>
                    </div>
                  ) : (
                    <Button
                      loading={busy === id}
                      onClick={() =>
                        run(id, async () => {
                          const { url } = await connectAds(id);
                          openOAuthPopup(url, () => void refreshConnections(), setError);
                        })
                      }
                    >
                      Connect
                    </Button>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </Card>

      <Card>
        <CardHeader title="Daily spending limit" sub="No campaign can go above this, even if you approve it." />
        <form onSubmit={saveBudget} className="flex flex-wrap items-end gap-3 p-5 sm:p-6">
          <div className="flex-1 basis-48">
            <Field label="Most you'll spend per day (₹)">
              <Input type="number" min={1} step="any" value={budget} onChange={(e) => setBudget(e.target.value)} placeholder="500" />
            </Field>
          </div>
          <Button type="submit" loading={busy === 'budget'} disabled={!budget || Number(budget) === limit}>
            Save limit
          </Button>
        </form>
        {!limit && <p className="px-5 sm:px-6 pb-5 text-sm text-amber-700">Set a limit first. Campaigns can’t launch without one.</p>}
      </Card>

      <Card>
        <CardHeader title="Campaigns" />
        <div className="p-5 sm:p-6">
          {campaigns.loading ? (
            <SkeletonRows rows={2} className="h-28" />
          ) : !campaigns.data ? (
            <LoadError message={campaigns.error} onRetry={() => void campaigns.reload()} />
          ) : campaigns.data.length === 0 ? (
            <EmptyState
              icon={<TrendingUp className="w-8 h-8" />}
              title="No campaigns yet"
              sub="After you approve an article, a suggested campaign may appear here for you to review."
            />
          ) : (
            <div className="space-y-4">
              {campaigns.data.map((c) => (
                <div key={c.id} className="rounded-2xl border border-slate-200 p-5">
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-sm text-slate-600">
                    <Badge color={STATUS[c.status]?.color ?? 'slate'}>{STATUS[c.status]?.label ?? c.status}</Badge>
                    <span className="inline-flex items-center gap-1.5">
                      <BrandIcon brand={PLATFORMS[c.platform]?.brand ?? 'meta'} className="w-4 h-4" />
                      {PLATFORMS[c.platform]?.label ?? c.platform}
                    </span>
                    <span className="tabular-nums">{rupees(c.budget_amount)} per day</span>
                  </div>
                  <div className="mt-2 font-bold text-slate-900">{c.name}</div>
                  {c.summary && <p className="mt-1 max-w-[70ch] text-sm text-slate-600">{c.summary}</p>}
                  {c.creative?.headline && (
                    <div className="mt-4 flex gap-4 rounded-xl bg-slate-50 p-4 text-sm">
                      {c.creative.imageUrl && (
                        <img src={c.creative.imageUrl} alt="" loading="lazy" className="w-20 h-20 rounded-lg object-cover shrink-0" />
                      )}
                      <div className="min-w-0">
                        <div className="font-semibold text-slate-900">{c.creative.headline}</div>
                        <div className="mt-0.5 text-slate-600">{c.creative.body}</div>
                      </div>
                    </div>
                  )}
                  {c.status === 'proposed' && (
                    <div className="mt-4 flex flex-wrap gap-2">
                      <ConfirmButton
                        variant="primary"
                        confirmLabel={`Spend up to ${rupees(limit ? Math.min(c.budget_amount, limit) : c.budget_amount)} a day?`}
                        onConfirm={() => review(c, 'approve')}
                        disabled={!!busy}
                      >
                        <CheckCircle2 className="w-4 h-4" /> Approve and launch
                      </ConfirmButton>
                      <Button variant="secondary" disabled={!!busy} onClick={() => review(c, 'reject')}>
                        <XCircle className="w-4 h-4" /> Reject
                      </Button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </Card>
    </div>
  );
};
