import React, { useState } from 'react';
import { CheckCircle2, Copy, RefreshCw, Sparkles, Star, XCircle } from 'lucide-react';
import { BrandIcon, BrandTile } from '../BrandIcon';
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyState,
  ErrorBanner,
  LoadError,
  PageHeader,
  SkeletonRows,
  Tabs,
  Textarea,
  toast,
} from '../ui';
import {
  applyGbpDescription,
  approveGbpReview,
  connectZernioPlatform,
  draftGbpDescription,
  getGbpListing,
  regenerateGbpReview,
  rejectGbpReview,
} from '../../api';
import { KEYS, refreshConnections, useGbp } from '../../lib/data';
import { mutate, useResource } from '../../lib/resource';
import { openOAuthPopup } from '../../lib/oauth';
import type { GbpListing, GbpReview } from '../../types';

const STATUS: Record<GbpReview['status'], { label: string; color: 'amber' | 'emerald' | 'rose' }> = {
  pending_approval: { label: 'Waiting for you', color: 'amber' },
  approved: { label: 'Approved', color: 'emerald' },
  posted: { label: 'Reply posted', color: 'emerald' },
  rejected: { label: 'Not replied', color: 'rose' },
  error: { label: 'Couldn’t post', color: 'rose' },
};

const NO_DESCRIPTION = 'No business description set.';
const errorText = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong. Please try again.');

const Connect: React.FC = () => {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const connect = async () => {
    setBusy(true);
    setError('');
    try {
      const { url } = await connectZernioPlatform('googlebusiness');
      openOAuthPopup(url, () => void refreshConnections(), setError);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card className="p-6 sm:p-10">
      <BrandTile brand="googlebusiness" />
      <h2 className="mt-5 text-xl font-black text-slate-900">Connect your Google Business Profile</h2>
      <ul className="mt-4 space-y-2.5 text-sm text-slate-700">
        {[
          'See what’s missing from your listing on Search and Maps',
          'Get a clearer business description, written for you',
          'Reply to reviews with one click',
          'Share a link that takes customers straight to your review page',
        ].map((t) => (
          <li key={t} className="flex gap-2.5">
            <CheckCircle2 className="w-4 h-4 mt-0.5 shrink-0 text-emerald-600" /> {t}
          </li>
        ))}
      </ul>
      {error && (
        <div className="mt-5">
          <ErrorBanner message={error} />
        </div>
      )}
      <Button className="mt-6" onClick={connect} loading={busy}>
        Connect Google Business
      </Button>
      <p className="mt-3 text-sm text-slate-500">Nothing changes on Google until you approve it.</p>
    </Card>
  );
};

const Listing: React.FC<{ listing: GbpListing }> = ({ listing }) => {
  const [draft, setDraft] = useState<string | null>(null);
  const [busy, setBusy] = useState<'draft' | 'apply' | null>(null);
  const [error, setError] = useState('');

  const write = async () => {
    setBusy('draft');
    setError('');
    try {
      setDraft((await draftGbpDescription()).description);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  };
  const apply = async () => {
    if (!draft?.trim()) return;
    setBusy('apply');
    setError('');
    try {
      await applyGbpDescription(draft);
      mutate<GbpListing>(KEYS.gbpListing, (l) => ({
        ...l,
        description: draft,
        issues: l.issues.filter((i) => i !== NO_DESCRIPTION),
      }));
      setDraft(null);
      toast('Updated on Google');
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="space-y-5">
      {listing.issues.length === 0 ? (
        <p className="flex items-center gap-2 text-sm font-semibold text-emerald-700">
          <CheckCircle2 className="w-4 h-4" /> Your listing looks complete
        </p>
      ) : (
        <div>
          <div className="text-sm font-bold text-slate-900 mb-2">
            {listing.issues.length === 1 ? '1 thing to improve' : `${listing.issues.length} things to improve`}
          </div>
          <ul className="space-y-1.5 list-disc pl-5 text-sm text-slate-700 marker:text-amber-500">
            {listing.issues.map((i) => (
              <li key={i}>{i}</li>
            ))}
          </ul>
        </div>
      )}
      <div>
        <div className="text-sm font-bold text-slate-900 mb-1.5">Business description</div>
        {error && (
          <div className="mb-3">
            <ErrorBanner message={error} />
          </div>
        )}
        {draft === null ? (
          <>
            <p className="max-w-[70ch] text-sm text-slate-600 mb-3">{listing.description || 'You haven’t added one yet.'}</p>
            <Button variant="secondary" loading={busy === 'draft'} onClick={write}>
              {busy !== 'draft' && <Sparkles className="w-4 h-4" />} {listing.description ? 'Suggest a better one' : 'Write one for me'}
            </Button>
          </>
        ) : (
          <>
            <Textarea value={draft} onChange={(e) => setDraft(e.target.value)} rows={5} maxLength={750} aria-label="Business description" />
            <div className="text-xs text-slate-500 mt-1 mb-3 tabular-nums">{draft.length} of 750 characters</div>
            <div className="flex flex-wrap gap-2">
              <Button loading={busy === 'apply'} disabled={!!busy || !draft.trim()} onClick={apply}>
                Put it on Google
              </Button>
              <Button variant="secondary" loading={busy === 'draft'} disabled={!!busy} onClick={write}>
                {busy !== 'draft' && <RefreshCw className="w-4 h-4" />} Try another
              </Button>
              <Button variant="ghost" disabled={!!busy} onClick={() => setDraft(null)}>
                Cancel
              </Button>
            </div>
          </>
        )}
      </div>
    </div>
  );
};

const Stars: React.FC<{ rating: number }> = ({ rating }) => (
  <span className="flex gap-0.5 text-amber-500" role="img" aria-label={`${rating} out of 5 stars`}>
    {[1, 2, 3, 4, 5].map((n) => (
      <Star key={n} className="w-4 h-4" fill={n <= rating ? 'currentColor' : 'none'} />
    ))}
  </span>
);

export const Reviews: React.FC = () => {
  const gbp = useGbp();
  const connected = gbp.data?.connected ?? false;
  const listing = useResource<GbpListing>(KEYS.gbpListing, getGbpListing, { enabled: connected, maxAgeMs: 5 * 60_000 });
  const [tab, setTab] = useState<'pending' | 'done'>('pending');
  const [busy, setBusy] = useState<string | null>(null);

  const reviews = gbp.data?.reviews ?? [];
  const pending = reviews.filter((r) => r.status === 'pending_approval');
  const done = reviews.filter((r) => r.status !== 'pending_approval');
  const shown = tab === 'pending' ? pending : done;

  const act = async (r: GbpReview, kind: 'approve' | 'reject' | 'regenerate') => {
    const put = (row: GbpReview) =>
      mutate<{ connected: boolean; reviews: GbpReview[] }>(KEYS.gbp, (d) => ({
        ...d,
        reviews: d.reviews.map((x) => (x.id === r.id ? row : x)),
      }));
    setBusy(`${kind}-${r.id}`);
    try {
      const call = { approve: approveGbpReview, reject: rejectGbpReview, regenerate: regenerateGbpReview }[kind];
      put((await call(r.id)).review);
      toast({ approve: 'Reply posted on Google', reject: 'Reply discarded', regenerate: 'New reply written' }[kind]);
    } catch (e) {
      toast(errorText(e), true);
      void gbp.reload();
    } finally {
      setBusy(null);
    }
  };

  const header = <PageHeader title="Google Business" sub="Your listing on Google Search and Maps, and replies to your reviews." />;

  if (gbp.loading) {
    return (
      <div>
        {header}
        <SkeletonRows rows={2} className="h-44" />
      </div>
    );
  }
  if (!gbp.data) {
    return (
      <div>
        {header}
        <LoadError message={gbp.error} onRetry={() => void gbp.reload()} />
      </div>
    );
  }
  if (!connected && reviews.length === 0) {
    return (
      <div>
        {header}
        <Connect />
      </div>
    );
  }

  const link = listing.data?.review_link;
  return (
    <div className="space-y-6">
      {header}

      {!connected ? (
        <Connect />
      ) : (
        <Card>
          <CardHeader title="Your listing" />
          <div className="p-5 sm:p-6">
            {listing.data ? (
              <Listing listing={listing.data} />
            ) : listing.loading ? (
              <SkeletonRows rows={2} className="h-16" />
            ) : (
              <LoadError message={listing.error} onRetry={() => void listing.reload()} />
            )}
          </div>
        </Card>
      )}

      {link && (
        <Card>
          <CardHeader title="Get more reviews" sub="Send this to a happy customer. The link opens your Google review page." />
          <div className="p-5 sm:p-6">
            <div className="rounded-xl bg-slate-50 border border-slate-200 p-4 text-sm text-slate-700">{link.message}</div>
            <div className="mt-4 flex flex-wrap gap-2">
              <Button onClick={() => window.open(link.whatsapp_share_url, '_blank', 'noopener')}>Share on WhatsApp</Button>
              <Button variant="secondary" onClick={() => navigator.clipboard.writeText(link.message).then(() => toast('Copied'))}>
                <Copy className="w-4 h-4" /> Copy message
              </Button>
            </div>
          </div>
        </Card>
      )}

      <Card>
        <CardHeader title="Reviews" />
        <div className="p-5 sm:p-6">
          <Tabs
            value={tab}
            onChange={setTab}
            items={[
              { id: 'pending', label: 'Waiting for you', count: pending.length },
              { id: 'done', label: 'Handled', count: done.length },
            ]}
          />
          {shown.length === 0 ? (
            <EmptyState
              icon={<Star className="w-8 h-8" />}
              title={tab === 'pending' ? 'No reviews waiting' : 'Nothing handled yet'}
              sub={tab === 'pending' ? 'New reviews appear here with a suggested reply.' : undefined}
            />
          ) : (
            <div className="mt-5 divide-y divide-slate-100">
              {shown.map((r) => (
                <div key={r.id} className="py-5 first:pt-0 last:pb-0">
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
                    <BrandIcon brand={r.platform === 'facebook' ? 'facebook' : 'googlebusiness'} className="w-4 h-4" />
                    <Stars rating={r.rating} />
                    <Badge color={STATUS[r.status]?.color ?? 'amber'}>{STATUS[r.status]?.label ?? r.status}</Badge>
                  </div>
                  <p className="mt-2 max-w-[70ch] text-sm text-slate-800">{r.review_text || 'They left a rating without a comment.'}</p>
                  {r.drafted_reply && (
                    <div className="mt-3 max-w-[70ch] rounded-xl bg-slate-50 p-4 text-sm">
                      <div className="font-semibold text-slate-900">{r.status === 'posted' ? 'Your reply' : 'Suggested reply'}</div>
                      <p className="mt-0.5 text-slate-600">{r.drafted_reply}</p>
                    </div>
                  )}
                  {r.error && <p className="mt-2 text-sm text-rose-600">{r.error}</p>}
                  {r.status === 'pending_approval' && (
                    <div className="mt-4 flex flex-wrap gap-2">
                      <Button loading={busy === `approve-${r.id}`} disabled={!!busy} onClick={() => act(r, 'approve')}>
                        Post reply
                      </Button>
                      <Button variant="secondary" loading={busy === `regenerate-${r.id}`} disabled={!!busy} onClick={() => act(r, 'regenerate')}>
                        {busy !== `regenerate-${r.id}` && <RefreshCw className="w-4 h-4" />} Try another
                      </Button>
                      <Button variant="ghost" loading={busy === `reject-${r.id}`} disabled={!!busy} onClick={() => act(r, 'reject')}>
                        <XCircle className="w-4 h-4" /> Don’t reply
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
