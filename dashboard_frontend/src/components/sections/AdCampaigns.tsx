import React, { useEffect, useState } from 'react';
import { CheckCircle2, XCircle, TrendingUp, Wallet } from 'lucide-react';
import { Card, CardHeader, Button, Field, Input, Badge, ErrorBanner, EmptyState, Spinner, PageHeader } from '../ui';
import { connectAds, getAdAccounts, setAdBudget, getAdCampaigns, approveAdCampaign, rejectAdCampaign } from '../../api';
import type { AdAccount, AdCampaign, BusinessProfile } from '../../types';

const PLATFORM_LABEL: Record<string, string> = { metaads: 'Meta Ads', linkedinads: 'LinkedIn Ads' };

const statusColor: Record<AdCampaign['status'], 'amber' | 'emerald' | 'rose' | 'slate'> = {
  proposed: 'amber',
  live: 'emerald',
  rejected: 'rose',
  error: 'rose',
  completed: 'slate',
};

export const AdCampaigns: React.FC<{ profile: BusinessProfile }> = ({ profile }) => {
  const [accounts, setAccounts] = useState<AdAccount[] | null>(null);
  const [campaigns, setCampaigns] = useState<AdCampaign[] | null>(null);
  const [budget, setBudget] = useState(profile.max_ad_budget_daily || 0);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState<string | null>(null);

  const load = () => {
    getAdAccounts()
      .then((d) => setAccounts(d.accounts))
      .catch(() => setAccounts([]));
    getAdCampaigns()
      .then((d) => setCampaigns(d.campaigns))
      .catch(() => setCampaigns([]));
  };

  useEffect(load, []);

  const withBusy = async (key: string, fn: () => Promise<void>) => {
    setBusy(key);
    setError('');
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Something went wrong.');
    } finally {
      setBusy(null);
    }
  };

  const reviewCampaign = async (id: string, action: 'approve' | 'reject') => {
    // Same fix as Admin.tsx's review(). Previously this awaited the POST,
    // fired an un-awaited load(), and cleared `busy` in a finally that ran
    // while the refetch was still in flight — so for the length of the
    // round-trip the row still rendered status 'proposed' with both buttons
    // live, and a second click landed in that window. On THIS screen that
    // second click is a request to spend real money; it is only harmless
    // because launch_ad_campaign() (ads_routes.py) refuses any campaign not
    // in 'proposed' status, so the duplicate 400s instead of launching
    // twice. Relying on that server guard for correctness is not a reason
    // to leave the window open — writing the new status straight into state
    // removes the buttons on the same tick, so the click cannot happen.
    setBusy(`${action}-${id}`);
    setError('');
    const previous = campaigns;
    const optimistic: AdCampaign['status'] = action === 'approve' ? 'live' : 'rejected';
    setCampaigns((rows) => (rows ? rows.map((c) => (c.id === id ? { ...c, status: optimistic } : c)) : rows));
    try {
      const d = action === 'approve' ? await approveAdCampaign(id) : await rejectAdCampaign(id);
      // Both endpoints return the saved row — reconcile against it rather
      // than keeping the guess, so fields the server set (zernio_ad_id, the
      // budget actually applied after the ceiling clamp) are reflected too.
      setCampaigns((rows) => (rows ? rows.map((c) => (c.id === id ? d.campaign : c)) : rows));
    } catch (e) {
      setCampaigns(previous); // roll back the optimistic change
      setError(e instanceof Error ? e.message : 'Something went wrong.');
    } finally {
      setBusy(null);
    }
  };

  const connectedPlatforms = new Set((accounts || []).map((a) => a.platform));

  const saveBudget = () =>
    withBusy('budget', async () => {
      await setAdBudget(budget);
    });

  return (
    <div>
      <PageHeader title="Ad Campaigns" sub="Connect ad accounts, set a spend ceiling, and review proposed campaigns." />
      {error && (
        <div className="mb-4">
          <ErrorBanner message={error} />
        </div>
      )}

      <Card className="mb-5">
        <CardHeader title="Ad accounts" />
        <div className="p-6 space-y-4">
          {(['metaads', 'linkedinads'] as const).map((platform) => {
            const connected = connectedPlatforms.has(platform);
            const account = (accounts || []).find((a) => a.platform === platform);
            return (
              <div
                key={platform}
                className="flex items-center justify-between gap-4 p-5 border border-slate-200 rounded-2xl"
              >
                <div>
                  <div className="font-bold text-slate-900">{PLATFORM_LABEL[platform]}</div>
                  <div className="text-sm text-slate-500">
                    {connected ? account?.ad_account_name || 'Connected' : 'Not connected'}
                  </div>
                </div>
                {connected ? (
                  <Badge color="emerald">
                    <CheckCircle2 className="w-3 h-3" /> Connected
                  </Badge>
                ) : (
                  <Button
                    loading={busy === platform}
                    onClick={() =>
                      withBusy(platform, async () => {
                        const { url } = await connectAds(platform);
                        window.open(url, '_blank', 'width=600,height=700');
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
      </Card>

      <Card className="mb-5">
        <CardHeader title="Daily budget ceiling" sub="The agent will never propose a campaign above this." />
        <div className="p-6">
          <Field label="Max daily ad budget (₹)">
            <div className="flex gap-3">
              <Input
                type="number"
                min={0}
                value={budget}
                onChange={(e) => setBudget(Number(e.target.value))}
                className="flex-1"
              />
              <Button loading={busy === 'budget'} onClick={saveBudget}>
                <Wallet className="w-4 h-4" /> Save
              </Button>
            </div>
          </Field>
        </div>
      </Card>

      <Card>
        <CardHeader title="Campaigns" />
        <div className="p-6">
          {campaigns === null ? (
            <Spinner />
          ) : campaigns.length === 0 ? (
            <EmptyState
              icon={<TrendingUp className="w-8 h-8" />}
              title="No campaigns yet"
              sub="After a blog is approved, the agent may propose an ad campaign here for you to review."
            />
          ) : (
            <div className="space-y-3">
              {campaigns.map((c) => (
                <div key={c.id} className="p-5 border border-slate-200 rounded-2xl">
                  <div className="flex items-start justify-between gap-4">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 mb-1.5">
                        <Badge color={statusColor[c.status]}>{c.status}</Badge>
                        <Badge>{PLATFORM_LABEL[c.platform]}</Badge>
                        <Badge>₹{c.budget_amount}/day</Badge>
                      </div>
                      <div className="font-bold text-slate-900">{c.name}</div>
                      <p className="text-sm text-slate-500 mt-1">{c.summary}</p>
                    </div>
                    {c.status === 'proposed' && (
                      <div className="flex items-center gap-2 shrink-0">
                        <Button
                          variant="secondary"
                          loading={busy === `reject-${c.id}`}
                          onClick={() => reviewCampaign(c.id, 'reject')}
                        >
                          <XCircle className="w-4 h-4" /> Reject
                        </Button>
                        <Button
                          loading={busy === `approve-${c.id}`}
                          onClick={() => reviewCampaign(c.id, 'approve')}
                        >
                          <CheckCircle2 className="w-4 h-4" /> Approve
                        </Button>
                      </div>
                    )}
                  </div>
                  {c.creative?.headline && (
                    <div className="mt-3 pt-3 border-t border-slate-100 text-sm text-slate-600">
                      <span className="font-semibold text-slate-800">{c.creative.headline}</span>
                      {c.creative.body && <div className="mt-0.5">{c.creative.body}</div>}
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
