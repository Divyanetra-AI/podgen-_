import React, { useEffect, useState } from 'react';
import { Check, Code2, Copy, ExternalLink, Globe, Rss } from 'lucide-react';
import { Card, CardHeader, Badge, PageHeader, Spinner, ErrorBanner } from '../ui';
import type { BusinessProfile } from '../../types';

// The backend for every element on this screen already exists and has for a
// while — public_content_routes.py serves GET /api/public/{slug}/posts and
// /podcasts (unauthenticated, CORS-open, live in production), and
// static/embed.js is a drop-in widget that reads from it. None of that was
// ever surfaced anywhere in the dashboard: a client's public_slug sat in the
// database with no screen showing it existed. This is that screen — no new
// backend work, just making a capability that was already live discoverable.
type CopyState = 'idle' | 'copied';

function useCopy(): [CopyState, (text: string) => void] {
  const [state, setState] = useState<CopyState>('idle');
  const copy = (text: string) => {
    navigator.clipboard.writeText(text).then(() => {
      setState('copied');
      setTimeout(() => setState('idle'), 1800);
    });
  };
  return [state, copy];
}

const CopyButton: React.FC<{ text: string }> = ({ text }) => {
  const [state, copy] = useCopy();
  return (
    <button
      onClick={() => copy(text)}
      className="shrink-0 inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-semibold text-slate-600 hover:bg-slate-100 border border-slate-200 cursor-pointer transition-colors"
    >
      {state === 'copied' ? <Check className="w-3.5 h-3.5 text-emerald-600" /> : <Copy className="w-3.5 h-3.5" />}
      {state === 'copied' ? 'Copied' : 'Copy'}
    </button>
  );
};

const CodeBlock: React.FC<{ code: string }> = ({ code }) => (
  <div className="flex items-start justify-between gap-3 p-4 rounded-xl bg-slate-950 overflow-x-auto">
    <pre className="text-[13px] text-emerald-300 font-mono leading-relaxed whitespace-pre">{code}</pre>
    <CopyButton text={code} />
  </div>
);

export const ConnectWebsite: React.FC<{ profile: BusinessProfile }> = ({ profile }) => {
  const [tab, setTab] = useState<'nocode' | 'developer'>('nocode');
  const [counts, setCounts] = useState<{ posts: number; podcasts: number } | null>(null);
  const [checkError, setCheckError] = useState('');

  // window.location.origin, not a hardcoded host: the dashboard is served by
  // the same FastAPI app the public API lives on, on every environment this
  // runs in (local, this Render service, or a future custom domain) — so
  // this is never stale the way a constant would be.
  const apiBase = window.location.origin;
  const slug = profile.public_slug;

  useEffect(() => {
    if (!slug) return;
    let cancelled = false;
    Promise.all([
      fetch(`${apiBase}/api/public/${slug}/posts?limit=1`).then((r) => r.json()),
      fetch(`${apiBase}/api/public/${slug}/podcasts?limit=1`).then((r) => r.json()),
    ])
      .then(([posts, podcasts]) => {
        if (cancelled) return;
        setCounts({ posts: posts.total ?? 0, podcasts: podcasts.total ?? 0 });
      })
      .catch(() => !cancelled && setCheckError('Could not reach the public API to check live status.'));
    return () => {
      cancelled = true;
    };
  }, [apiBase, slug]);

  if (!slug) {
    // db_generate_unique_public_slug() runs during onboarding — a missing
    // slug means a profile that predates that flow or was created manually.
    // Nothing on this screen works without it, so say so plainly rather than
    // rendering broken snippets referencing an empty slug.
    return (
      <div>
        <PageHeader title="Connect Your Website" sub="Pull your published blog posts and podcasts into your own site." />
        <Card>
          <div className="p-8 text-center">
            <p className="text-sm text-slate-500">
              No public slug is set on this account yet. Contact support to have one assigned.
            </p>
          </div>
        </Card>
      </div>
    );
  }

  const embedSnippet = `<div id="netrasocial-content"></div>
<script
  data-client="${slug}"
  data-api="${apiBase}"
  src="${apiBase}/static/embed.js">
</script>`;

  const postsUrl = `${apiBase}/api/public/${slug}/posts`;
  const podcastsUrl = `${apiBase}/api/public/${slug}/podcasts`;

  const fetchSnippet = `// Blog posts
fetch("${postsUrl}")
  .then((r) => r.json())
  .then(({ posts, total }) => console.log(total, posts));

// Podcast episodes
fetch("${podcastsUrl}")
  .then((r) => r.json())
  .then(({ podcasts, total }) => console.log(total, podcasts));`;

  return (
    <div>
      <PageHeader
        title="Connect Your Website"
        sub="Every approved post and podcast episode publishes here automatically — pull it into your own site two ways."
      />

      <Card className="mb-5">
        <CardHeader
          title="Your public feed"
          action={
            <Badge color={slug ? 'emerald' : undefined}>
              <Globe className="w-3 h-3 mr-1 inline" />
              {slug}
            </Badge>
          }
        />
        <div className="p-6">
          {checkError ? (
            <ErrorBanner message={checkError} />
          ) : counts === null ? (
            <Spinner label="Checking your live feed…" />
          ) : (
            <div className="grid grid-cols-2 gap-4">
              <div className="p-4 rounded-xl bg-[#FAFAF8] border border-slate-200">
                <div className="text-2xl font-black text-slate-900">{counts.posts}</div>
                <div className="text-xs font-semibold text-slate-500 mt-0.5">blog posts live</div>
              </div>
              <div className="p-4 rounded-xl bg-[#FAFAF8] border border-slate-200">
                <div className="text-2xl font-black text-slate-900">{counts.podcasts}</div>
                <div className="text-xs font-semibold text-slate-500 mt-0.5">podcast episodes live</div>
              </div>
            </div>
          )}
        </div>
      </Card>

      <Card>
        <CardHeader title="Get it onto your site" />
        <div className="px-6 pt-4">
          <div className="flex gap-2 p-1 bg-slate-100 rounded-xl w-fit mb-2">
            <button
              onClick={() => setTab('nocode')}
              className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-semibold cursor-pointer transition-colors ${
                tab === 'nocode' ? 'bg-white shadow-sm text-slate-900' : 'text-slate-500 hover:text-slate-700'
              }`}
            >
              <Rss className="w-4 h-4" /> No-code
            </button>
            <button
              onClick={() => setTab('developer')}
              className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-semibold cursor-pointer transition-colors ${
                tab === 'developer' ? 'bg-white shadow-sm text-slate-900' : 'text-slate-500 hover:text-slate-700'
              }`}
            >
              <Code2 className="w-4 h-4" /> Developer
            </button>
          </div>
        </div>

        <div className="p-6 pt-2 space-y-4">
          {tab === 'nocode' ? (
            <>
              <p className="text-sm text-slate-600">
                Paste this once, anywhere on your page. It renders a themeable feed of your latest posts and updates
                itself automatically — nothing to redeploy when a new one goes out.
              </p>
              <CodeBlock code={embedSnippet} />
              <p className="text-xs text-slate-400">
                Add <code className="px-1 py-0.5 rounded bg-slate-100 font-mono">data-type="podcasts"</code> to show
                episodes instead of posts, or <code className="px-1 py-0.5 rounded bg-slate-100 font-mono">data-limit="12"</code>{' '}
                to change how many appear.
              </p>
            </>
          ) : (
            <>
              <p className="text-sm text-slate-600">
                Two plain, unauthenticated JSON endpoints. The response shape mirrors a typical BlogPost/Podcast
                interface, so wiring an existing site up to it is usually a mechanical fetch-swap.
              </p>
              <CodeBlock code={fetchSnippet} />
              <div className="flex flex-wrap gap-3 pt-1">
                <a
                  href={postsUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 text-sm font-semibold text-emerald-700 hover:text-emerald-800"
                >
                  View posts JSON <ExternalLink className="w-3.5 h-3.5" />
                </a>
                <a
                  href={podcastsUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 text-sm font-semibold text-emerald-700 hover:text-emerald-800"
                >
                  View podcasts JSON <ExternalLink className="w-3.5 h-3.5" />
                </a>
              </div>
            </>
          )}
        </div>
      </Card>
    </div>
  );
};
