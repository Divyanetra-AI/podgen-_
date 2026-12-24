import React, { useEffect, useState } from 'react';
import { CheckCircle2, XCircle, RefreshCw, Star, Copy, MessageCircle, Sparkles } from 'lucide-react';
import { Card, CardHeader, Button, Textarea, Badge, ErrorBanner, EmptyState, Spinner, PageHeader } from '../ui';
import {
  getGbpReviews,
  approveGbpReview,
  rejectGbpReview,
  regenerateGbpReview,
  getGbpListing,
  draftGbpDescription,
  applyGbpDescription,
  getGbpReviewLink,
} from '../../api';
import { ApiError } from '../../api';
import type { GbpReview } from '../../types';

const statusColor: Record<GbpReview['status'], 'amber' | 'emerald' | 'rose' | 'slate'> = {
  pending_approval: 'amber',
  approved: 'emerald',
  posted: 'emerald',
  rejected: 'rose',
  error: 'rose',
};

// Both the listing and review-link cards below 400 the same way when GBP
// isn't connected yet (_connected_account_id in gbp_listing_routes.py) —
// treat that specific status as "not connected yet", not a real error, so
// the card can show a quiet prompt instead of a scary red banner.
const NOT_CONNECTED = 'not_connected';

const ListingCard: React.FC = () => {
  const [state, setState] = useState<'loading' | typeof NOT_CONNECTED | 'error' | 'ready'>('loading');
  const [issues, setIssues] = useState<string[]>([]);
  const [description, setDescription] = useState('');
  const [draft, setDraft] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState('');

  useEffect(() => {
    getGbpListing()
      .then((d) => {
        setIssues(d.issues);
        setDescription(d.description);
        setState('ready');
      })
      .catch((e) => setState(e instanceof ApiError && e.status === 400 ? NOT_CONNECTED : 'error'));
  }, []);

  if (state === 'loading') return <Spinner />;
  if (state === NOT_CONNECTED) {
    return (
      <EmptyState
        icon={<Star className="w-8 h-8" />}
        title="Google Business Profile not connected"
        sub="Connect it under Connect Socials to see your listing health and review tools here."
      />
    );
  }
  if (state === 'error') return <ErrorBanner message="Could not load your Google Business Profile listing." />;

  const draftNew = async () => {
    setBusy('draft');
    setMsg('');
    try {
      const d = await draftGbpDescription();
      setDraft(d.description);
    } catch (e) {
      setMsg(e instanceof Error ? e.message : 'Failed to draft a description.');
    } finally {
      setBusy(null);
    }
  };

  const apply = async () => {
    if (draft === null) return;
    setBusy('apply');
    setMsg('');
    try {
      await applyGbpDescription(draft);
      setDescription(draft);
      setDraft(null);
      setIssues((rows) => rows.filter((i) => i !== 'No business description set.'));
      setMsg('Live on your Google Business Profile.');
    } catch (e) {
      setMsg(e instanceof Error ? e.message : 'Failed to update your listing.');
    } finally {
      setBusy(null);
    }
  };

  return (
    <div>
      {issues.length > 0 && (
        <div className="mb-5 space-y-1.5">
          {issues.map((issue) => (
            <div key={issue} className="flex items-start gap-2 text-sm text-slate-600">
              <span className="w-1.5 h-1.5 rounded-full bg-amber-500 mt-1.5 shrink-0" />
              {issue}
            </div>
          ))}
        </div>
      )}

      <div className="text-sm font-semibold text-slate-800 mb-1.5">Business description</div>
      {draft === null ? (
        <>
          <p className="text-sm text-slate-600 mb-3">{description || <em className="text-slate-400">Not set.</em>}</p>
          <Button variant="secondary" loading={busy === 'draft'} onClick={draftNew}>
            <Sparkles className="w-4 h-4" /> {description ? 'Rewrite with AI' : 'Draft one with AI'}
          </Button>
        </>
      ) : (
        <>
          <Textarea value={draft} onChange={(e) => setDraft(e.target.value)} rows={5} maxLength={750} className="mb-2" />
          <div className="text-xs text-slate-400 mb-3">{draft.length}/750</div>
          <div className="flex items-center gap-2">
            <Button variant="secondary" onClick={() => setDraft(null)}>
              Discard
            </Button>
            <Button variant="secondary" loading={busy === 'draft'} onClick={draftNew}>
              <RefreshCw className="w-4 h-4" /> Redraft
            </Button>
            <Button loading={busy === 'apply'} onClick={apply}>
              <CheckCircle2 className="w-4 h-4" /> Apply to Google
            </Button>
          </div>
        </>
      )}
      {msg && <p className="text-sm text-slate-500 mt-3">{msg}</p>}
    </div>
  );
};

const ReviewLinkCard: React.FC = () => {
  const [state, setState] = useState<'loading' | typeof NOT_CONNECTED | 'error' | 'ready'>('loading');
  const [link, setLink] = useState<{ review_url: string; message: string; whatsapp_share_url: string } | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    getGbpReviewLink()
      .then((d) => {
        setLink(d);
        setState('ready');
      })
      .catch((e) => setState(e instanceof ApiError && e.status === 400 ? NOT_CONNECTED : 'error'));
  }, []);

  if (state === 'loading') return <Spinner />;
  if (state === NOT_CONNECTED) return null; // ListingCard above already explains this
  if (state === 'error' || !link) return <ErrorBanner message="Could not load your review link." />;

  return (
    <div>
      <p className="text-sm text-slate-600 mb-3">
        Forward this to a customer after a job — it links straight to your Google review box.
      </p>
      <div className="p-4 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-700 mb-3">{link.message}</div>
      <div className="flex items-center gap-2">
        <Button
          variant="secondary"
          onClick={() => {
            navigator.clipboard?.writeText(link.message).then(() => {
              setCopied(true);
              setTimeout(() => setCopied(false), 2000);
            });
          }}
        >
          <Copy className="w-4 h-4" /> {copied ? 'Copied' : 'Copy message'}
        </Button>
        <Button onClick={() => window.open(link.whatsapp_share_url, '_blank', 'noopener')}>
          <MessageCircle className="w-4 h-4" /> Share on WhatsApp
        </Button>
      </div>
    </div>
  );
};

export const Reviews: React.FC = () => {
  const [reviews, setReviews] = useState<GbpReview[] | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState<string | null>(null);

  const load = () => {
    getGbpReviews()
      .then((d) => setReviews(d.reviews))
      .catch(() => setReviews([]));
  };

  useEffect(load, []);

  // Same optimistic-then-reconcile shape as AdCampaigns.tsx's reviewCampaign()
  // — writing the new status into state on the same tick removes the
  // Approve/Reject buttons immediately, so a second click can't land in the
  // round-trip window and double-post a reply.
  const review = async (id: string, action: 'approve' | 'reject') => {
    setBusy(`${action}-${id}`);
    setError('');
    const previous = reviews;
    const optimistic: GbpReview['status'] = action === 'approve' ? 'posted' : 'rejected';
    setReviews((rows) => (rows ? rows.map((r) => (r.id === id ? { ...r, status: optimistic } : r)) : rows));
    try {
      const d = action === 'approve' ? await approveGbpReview(id) : await rejectGbpReview(id);
      setReviews((rows) => (rows ? rows.map((r) => (r.id === id ? d.review : r)) : rows));
    } catch (e) {
      setReviews(previous);
      setError(e instanceof Error ? e.message : 'Something went wrong.');
    } finally {
      setBusy(null);
    }
  };

  const regenerate = async (id: string) => {
    setBusy(`regen-${id}`);
    setError('');
    try {
      const d = await regenerateGbpReview(id);
      setReviews((rows) => (rows ? rows.map((r) => (r.id === id ? d.review : r)) : rows));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Something went wrong.');
    } finally {
      setBusy(null);
    }
  };

  const pending = (reviews || []).filter((r) => r.status === 'pending_approval');
  const resolved = (reviews || []).filter((r) => r.status !== 'pending_approval');

  const ReviewCard = ({ r }: { r: GbpReview }) => (
    <div key={r.id} className="p-5 border border-slate-200 rounded-2xl">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex items-center gap-2 mb-1.5">
            <Badge color={statusColor[r.status]}>{r.status.replace('_', ' ')}</Badge>
            <span className="flex items-center gap-0.5 text-amber-500">
              {Array.from({ length: 5 }).map((_, i) => (
                <Star key={i} className="w-3.5 h-3.5" fill={i < r.rating ? 'currentColor' : 'none'} />
              ))}
            </span>
          </div>
          <p className="text-sm text-slate-600 italic">"{r.review_text || '(no comment)'}"</p>
        </div>
      </div>
      <div className="mt-3 pt-3 border-t border-slate-100 text-sm">
        <span className="font-semibold text-slate-800">Suggested reply</span>
        <p className="text-slate-600 mt-0.5">{r.drafted_reply}</p>
      </div>
      {r.status === 'pending_approval' && (
        <div className="flex items-center gap-2 mt-4">
          <Button variant="secondary" loading={busy === `reject-${r.id}`} onClick={() => review(r.id, 'reject')}>
            <XCircle className="w-4 h-4" /> Reject
          </Button>
          <Button variant="secondary" loading={busy === `regen-${r.id}`} onClick={() => regenerate(r.id)}>
            <RefreshCw className="w-4 h-4" /> Regenerate
          </Button>
          <Button loading={busy === `approve-${r.id}`} onClick={() => review(r.id, 'approve')}>
            <CheckCircle2 className="w-4 h-4" /> Approve & post
          </Button>
        </div>
      )}
      {r.error && <p className="text-sm text-rose-600 mt-2">{r.error}</p>}
    </div>
  );

  return (
    <div>
      <PageHeader
        title="Google Business Profile"
        sub="Your live Google listing, in one place — health checklist, an AI-rewritten description, a ready review-request link, and review replies. Nothing posts or changes on Google until you approve it."
      />
      {error && (
        <div className="mb-4">
          <ErrorBanner message={error} />
        </div>
      )}

      <Card className="mb-5">
        <CardHeader title="Your listing" sub="What a customer sees on Search and Maps right now." />
        <div className="p-6">
          <ListingCard />
        </div>
      </Card>

      <Card className="mb-5">
        <CardHeader title="Get more reviews" />
        <div className="p-6">
          <ReviewLinkCard />
        </div>
      </Card>

      <Card className="mb-5">
        <CardHeader title="Awaiting your approval" />
        <div className="p-6">
          {reviews === null ? (
            <Spinner />
          ) : pending.length === 0 ? (
            <EmptyState
              icon={<Star className="w-8 h-8" />}
              title="No reviews waiting on you"
              sub="Once your Google Business Profile is connected, new reviews will show up here with a drafted reply."
            />
          ) : (
            <div className="space-y-3">
              {pending.map((r) => (
                <ReviewCard key={r.id} r={r} />
              ))}
            </div>
          )}
        </div>
      </Card>

      {resolved.length > 0 && (
        <Card>
          <CardHeader title="History" />
          <div className="p-6 space-y-3">
            {resolved.map((r) => (
              <ReviewCard key={r.id} r={r} />
            ))}
          </div>
        </Card>
      )}
    </div>
  );
};
