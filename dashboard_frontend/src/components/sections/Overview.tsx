import React, { useState } from 'react';
import { ArrowRight, CalendarClock, Check, Megaphone, Mic, PenLine, Star } from 'lucide-react';
import { Badge, Button, Card, CardHeader, LoadError, SkeletonRows } from '../ui';
import { BrandIcon, type Brand } from '../BrandIcon';
import { PostBadges } from '../PostBadges';
import { useAdCampaigns, useGbp, useLibrary, useLinkedIn, useZernio } from '../../lib/data';
import { nextRun, planLabel } from '../../lib/profile';
import { setBlog, setPodcast, useBlogJob, usePodcastJob } from '../../lib/studio';
import type { BusinessProfile } from '../../types';

function greeting() {
  const h = new Date().getHours();
  return h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening';
}

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export const Overview: React.FC<{ profile: BusinessProfile; isAdmin: boolean; onNavigate: (id: string) => void }> = ({
  profile,
  isAdmin,
  onNavigate,
}) => {
  const library = useLibrary();
  const campaigns = useAdCampaigns();
  const gbp = useGbp();
  const linkedin = useLinkedIn();
  const zernio = useZernio();
  const blogJob = useBlogJob();
  const podcastJob = usePodcastJob();
  const [idea, setIdea] = useState('');

  const posts = library.data ?? [];
  const drafts = posts.filter((p) => p.status === 'draft');
  const proposed = (campaigns.data ?? []).filter((c) => c.status === 'proposed');
  const reviews = (gbp.data?.reviews ?? []).filter((r) => r.status === 'pending_approval');

  const z = zernio.data;
  const channels: Array<{ brand: Brand; name: string; on: boolean }> = [
    { brand: 'linkedin', name: 'LinkedIn', on: !!linkedin.data?.connected || !!z?.connected },
    { brand: 'x', name: 'X', on: !!z?.twitter_connected },
    { brand: 'instagram', name: 'Instagram', on: !!z?.instagram_connected },
    { brand: 'facebook', name: 'Facebook', on: !!z?.facebook_connected },
    { brand: 'googlebusiness', name: 'Google Business', on: !!z?.googlebusiness_connected },
  ];
  const connected = channels.filter((c) => c.on).length;
  const channelsKnown = !!z && !!linkedin.data;

  const todo: Array<{ key: string; icon: React.ReactNode; text: string; go: string; action: string }> = [];
  if (blogJob.result && blogJob.save !== 'saved')
    todo.push({ key: 'blog', icon: <PenLine className="w-4 h-4" />, text: 'Your new article isn’t saved yet', go: 'blog', action: 'Open it' });
  if (podcastJob.result && podcastJob.save !== 'saved')
    todo.push({ key: 'pod', icon: <Mic className="w-4 h-4" />, text: 'Your new episode isn’t saved yet', go: 'podcast', action: 'Open it' });
  if (drafts.length)
    todo.push({ key: 'drafts', icon: <PenLine className="w-4 h-4" />, text: `${plural(drafts.length, 'draft')} waiting for your decision`, go: 'library', action: 'Review' });
  if (reviews.length)
    todo.push({ key: 'reviews', icon: <Star className="w-4 h-4" />, text: `${plural(reviews.length, 'Google review reply', 'Google review replies')} to check`, go: 'reviews', action: 'Check' });
  if (proposed.length)
    todo.push({ key: 'ads', icon: <Megaphone className="w-4 h-4" />, text: `${plural(proposed.length, 'ad campaign')} waiting for approval`, go: 'ads', action: 'Review' });

  const steps = [
    { done: !!profile.business_name, text: 'Add your business details', go: 'settings' },
    { done: connected > 0, text: 'Connect a social account', go: 'socials' },
    { done: !!profile.public_slug, text: 'Connect your website', go: 'website' },
    { done: posts.length > 0, text: 'Create your first article', go: 'blog' },
  ];
  const setupKnown = channelsKnown && !!library.data;
  const setupLeft = steps.filter((s) => !s.done).length;

  const run = nextRun(profile);
  const start = (kind: 'blog' | 'podcast') => {
    const topic = idea.trim();
    // Don't rename a piece that's still being written.
    if (topic && kind === 'blog' && !blogJob.generating) setBlog({ topic });
    if (topic && kind === 'podcast' && !podcastJob.generating) setPodcast({ topic });
    onNavigate(kind);
  };
  const firstName = profile.contact_name.trim().split(/\s+/)[0];

  return (
    <div className="space-y-6">
      <section className="rounded-3xl bg-emerald-950 px-5 py-7 sm:px-9 sm:py-10 text-white">
        <h1 className="text-2xl sm:text-3xl font-black tracking-tight text-balance">
          {greeting()}
          {firstName && `, ${firstName}`}. What should we write about?
        </h1>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            start('blog');
          }}
          className="mt-5 flex flex-col lg:flex-row gap-3"
        >
          <input
            value={idea}
            onChange={(e) => setIdea(e.target.value)}
            aria-label="Topic"
            placeholder="Type a topic, or leave blank to see ideas"
            className="flex-1 min-w-0 rounded-xl bg-white px-4 py-3 text-sm text-slate-900 placeholder:text-slate-500 outline-none focus:ring-4 focus:ring-emerald-400/40"
          />
          <div className="flex gap-3">
            <Button type="submit" className="flex-1 lg:flex-none !bg-emerald-500 !text-emerald-950 hover:!bg-emerald-400">
              <PenLine className="w-4 h-4" /> Article
            </Button>
            <Button type="button" onClick={() => start('podcast')} className="flex-1 lg:flex-none !bg-emerald-900 hover:!bg-emerald-800">
              <Mic className="w-4 h-4" /> Podcast
            </Button>
          </div>
        </form>
      </section>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 items-start">
        <div className="lg:col-span-2 space-y-6 min-w-0">
          {setupKnown && setupLeft > 0 && (
            <Card>
              <CardHeader title="Finish setting up" sub={`${steps.length - setupLeft} of ${steps.length} done`} />
              <ul className="p-3">
                {steps.map((s) => (
                  <li key={s.go}>
                    <button
                      onClick={() => onNavigate(s.go)}
                      disabled={s.done}
                      className="group w-full flex items-center gap-3 rounded-xl px-3 py-2.5 text-left text-sm font-semibold enabled:hover:bg-slate-50 enabled:cursor-pointer"
                    >
                      <span
                        className={`grid place-items-center w-5 h-5 rounded-full border shrink-0 ${
                          s.done ? 'bg-emerald-600 border-emerald-600 text-white' : 'border-slate-300'
                        }`}
                      >
                        {s.done && <Check className="w-3 h-3" strokeWidth={3} />}
                      </span>
                      <span className={s.done ? 'text-slate-500' : 'text-slate-900'}>{s.text}</span>
                      {!s.done && <ArrowRight className="ml-auto w-4 h-4 text-slate-400 group-hover:text-emerald-700" />}
                    </button>
                  </li>
                ))}
              </ul>
            </Card>
          )}

          <Card>
            <CardHeader title="Waiting for you" />
            {todo.length > 0 ? (
              <ul className="p-3">
                {todo.map((t) => (
                  <li key={t.key}>
                    <button
                      onClick={() => onNavigate(t.go)}
                      className="w-full flex items-center gap-3 rounded-xl px-3 py-2.5 text-left hover:bg-slate-50 cursor-pointer"
                    >
                      <span className="text-emerald-700">{t.icon}</span>
                      <span className="text-sm font-semibold text-slate-900">{t.text}</span>
                      <span className="ml-auto shrink-0 text-sm font-semibold text-emerald-700">{t.action}</span>
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="px-6 py-5 text-sm text-slate-500">
                {library.loading ? 'Checking your drafts and approvals.' : 'You’re all caught up.'}
              </p>
            )}
          </Card>

          <Card>
            <CardHeader
              title="Recent content"
              action={
                posts.length > 0 ? (
                  <button onClick={() => onNavigate('library')} className="text-sm font-semibold text-emerald-700 hover:text-emerald-800 cursor-pointer">
                    See all {posts.length}
                  </button>
                ) : undefined
              }
            />
            {library.loading ? (
              <div className="p-5">
                <SkeletonRows rows={3} className="h-14" />
              </div>
            ) : library.error && !library.data ? (
              <div className="p-5">
                <LoadError message={library.error} onRetry={() => void library.reload()} />
              </div>
            ) : posts.length === 0 ? (
              <p className="px-6 py-5 text-sm text-slate-500">Your articles and episodes will show up here.</p>
            ) : (
              <ul className="divide-y divide-slate-100">
                {posts.slice(0, 5).map((p) => (
                  <li key={p.id}>
                    <button onClick={() => onNavigate('library')} className="w-full px-6 py-4 text-left hover:bg-slate-50 cursor-pointer">
                      <span className="block text-sm font-bold text-slate-900 line-clamp-1 mb-1">{p.title}</span>
                      <PostBadges post={p} />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>

        <div className="space-y-6">
          <Card className="p-6">
            <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <CalendarClock className="w-4 h-4 text-emerald-600" /> Next automatic topics
            </div>
            {run ? (
              <>
                <p className="mt-3 text-xl font-black text-slate-900">
                  {run.toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'short', timeZone: profile.timezone })}
                </p>
                <p className="text-sm text-slate-600">
                  {run.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit', timeZone: profile.timezone })} on
                  WhatsApp ({profile.timezone.replace('_', ' ')})
                </p>
              </>
            ) : (
              <p className="mt-3 text-sm text-slate-600">
                {isAdmin && !profile.onboarding_complete
                  ? 'Admin accounts don’t get automatic topics. You can run a demo for a client instead.'
                  : profile.plan === 'demo'
                  ? 'Your demo runs are finished.'
                  : profile.approval_status !== 'approved'
                  ? 'These start once your account is approved.'
                  : 'Add your WhatsApp number to start receiving topics.'}
              </p>
            )}
            <div className="mt-4 flex items-center justify-between gap-3">
              {profile.plan ? <Badge color="emerald">{planLabel(profile.plan)} plan</Badge> : <span />}
              <button onClick={() => onNavigate('whatsapp')} className="text-sm font-semibold text-emerald-700 hover:text-emerald-800 cursor-pointer">
                {isAdmin ? 'Open WhatsApp Flow' : 'Change schedule'}
              </button>
            </div>
          </Card>

          <Card className="p-6">
            <div className="flex items-center justify-between gap-3">
              <span className="text-sm font-bold text-slate-900">Where you publish</span>
              {channelsKnown && (
                <span className="text-sm text-slate-500 tabular-nums">
                  {connected} of {channels.length}
                </span>
              )}
            </div>
            <ul className="mt-4 space-y-3">
              {channels.map((c) => (
                <li key={c.brand} className="flex items-center gap-3 text-sm">
                  <BrandIcon brand={c.brand} className={`w-5 h-5 ${c.on ? '' : 'opacity-50'}`} />
                  <span className={c.on ? 'font-semibold text-slate-900' : 'text-slate-600'}>{c.name}</span>
                  {c.on ? (
                    <Check className="ml-auto w-4 h-4 text-emerald-600" aria-label="Connected" />
                  ) : (
                    channelsKnown && (
                      <button onClick={() => onNavigate('socials')} className="ml-auto font-semibold text-emerald-700 hover:text-emerald-800 cursor-pointer">
                        Connect
                      </button>
                    )
                  )}
                </li>
              ))}
            </ul>
          </Card>
        </div>
      </div>
    </div>
  );
};
