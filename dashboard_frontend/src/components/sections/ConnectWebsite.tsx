import React, { useState } from 'react';
import { Check, Copy, ExternalLink, Globe, PenLine } from 'lucide-react';
import { BrandIcon, type Brand } from '../BrandIcon';
import { Badge, Button, Card, CardHeader, EmptyState, ErrorBanner, Field, Input, LoadError, PageHeader, SkeletonRows, toast } from '../ui';
import { setWebsite } from '../../api';
import { useResource } from '../../lib/resource';
import type { BusinessProfile } from '../../types';

type Platform = 'html' | 'wordpress' | 'shopify' | 'wix' | 'webflow' | 'squarespace' | 'react';

const PLATFORMS: Array<{ id: Platform; brand: Brand; label: string; steps: string[] }> = [
  {
    id: 'wordpress',
    brand: 'wordpress',
    label: 'WordPress',
    steps: ['Open the page where your posts should appear, and click Edit.', 'Add a “Custom HTML” block.', 'Paste the code into it, then click Update.'],
  },
  {
    id: 'shopify',
    brand: 'shopify',
    label: 'Shopify',
    steps: ['Go to Online Store, then Themes, then Customize.', 'Add a “Custom Liquid” section to your page.', 'Paste the code into it, then click Save.'],
  },
  {
    id: 'wix',
    brand: 'wix',
    label: 'Wix',
    steps: ['In the editor, click Add Elements, then Embed Code, then Embed HTML.', 'Choose “Code” and paste the code.', 'Stretch the box to the size you want, then Publish.'],
  },
  {
    id: 'webflow',
    brand: 'webflow',
    label: 'Webflow',
    steps: ['Drag a “Code Embed” element onto your page.', 'Paste the code and click Save & Close.', 'Publish the site. Posts show on the live site, not in the designer.'],
  },
  {
    id: 'squarespace',
    brand: 'squarespace',
    label: 'Squarespace',
    steps: ['Edit your page and add a “Code” block.', 'Set it to HTML and paste the code. Your Squarespace plan needs to allow JavaScript.', 'Save, then view the live page.'],
  },
  {
    id: 'html',
    brand: 'html',
    label: 'Any website',
    steps: ['Open the page’s HTML, or send the code to whoever looks after your site.', 'Paste it where the posts should appear.', 'Publish the page.'],
  },
  {
    id: 'react',
    brand: 'react',
    label: 'For developers',
    steps: ['Fetch these public addresses from your site. No key is needed.', 'Each post comes with a title, slug, image and ready-made HTML.'],
  },
];

const CodeBlock: React.FC<{ code: string }> = ({ code }) => {
  const [copied, setCopied] = useState(false);
  return (
    <div className="rounded-xl bg-slate-900 overflow-hidden">
      <pre className="overflow-x-auto p-4 text-[13px] leading-relaxed text-slate-100 font-mono">{code}</pre>
      <div className="border-t border-slate-700 p-2.5 flex justify-end">
        <button
          onClick={() =>
            navigator.clipboard.writeText(code).then(
              () => {
                setCopied(true);
                setTimeout(() => setCopied(false), 1800);
              },
              () => toast('Couldn’t copy. Select the code and copy it yourself.', true)
            )
          }
          className="inline-flex items-center gap-2 rounded-lg bg-emerald-500 px-3.5 py-2 text-sm font-semibold text-emerald-950 hover:bg-emerald-400 cursor-pointer"
        >
          {copied ? <Check className="w-4 h-4" /> : <Copy className="w-4 h-4" />}
          {copied ? 'Copied' : 'Copy code'}
        </button>
      </div>
    </div>
  );
};

const SiteForm: React.FC<{
  profile: BusinessProfile;
  onSaved: (p: BusinessProfile) => void;
  onCancel?: () => void;
}> = ({ profile, onSaved, onCancel }) => {
  const [name, setName] = useState(profile.business_name);
  const [url, setUrl] = useState(profile.website_url);
  const [path, setPath] = useState(profile.blog_path_prefix || '/blog');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError('');
    try {
      const { profile: saved } = await setWebsite({ business_name: name, website_url: url, blog_path_prefix: path });
      toast('Website saved');
      onSaved(saved);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save your website.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={save} className="p-5 sm:p-6 space-y-4">
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <Field label="Business name">
          <Input value={name} onChange={(e) => setName(e.target.value)} required placeholder="Bright Smile Dental" />
        </Field>
        <Field label="Website address">
          <Input value={url} onChange={(e) => setUrl(e.target.value)} required placeholder="https://brightsmile.com" inputMode="url" />
        </Field>
      </div>
      <Field label="Where your blog lives" hint="The part after your address, for example /blog or /news. Search engines use it to find each post.">
        <Input value={path} onChange={(e) => setPath(e.target.value)} className="sm:max-w-60" />
      </Field>
      {error && <ErrorBanner message={error} />}
      <div className="flex gap-3">
        <Button type="submit" loading={saving}>
          {profile.public_slug ? 'Save' : 'Connect website'}
        </Button>
        {onCancel && (
          <Button type="button" variant="secondary" onClick={onCancel}>
            Cancel
          </Button>
        )}
      </div>
    </form>
  );
};

interface Feed {
  posts: Array<{ title: string; slug: string; description: string; image: string; date: string }>;
  postTotal: number;
  podcastTotal: number;
}

const loadFeed = async (slug: string): Promise<Feed> => {
  const [posts, podcasts] = await Promise.all(
    [`posts?limit=3`, `podcasts?limit=1`].map(async (path) => {
      const r = await fetch(`/api/public/${encodeURIComponent(slug)}/${path}`);
      if (!r.ok) throw new Error('Your feed didn’t answer.');
      return r.json();
    })
  );
  return { posts: posts.posts ?? [], postTotal: posts.total ?? 0, podcastTotal: podcasts.total ?? 0 };
};

export const ConnectWebsite: React.FC<{
  profile: BusinessProfile;
  onProfile: (fields: Partial<BusinessProfile>) => void;
  onNavigate: (id: string) => void;
}> = ({ profile, onProfile, onNavigate }) => {
  const [platform, setPlatform] = useState<Platform>('wordpress');
  const [kind, setKind] = useState<'posts' | 'podcasts'>('posts');
  const [editing, setEditing] = useState(false);
  const slug = profile.public_slug;
  const feed = useResource<Feed>(`feed:${slug}`, () => loadFeed(slug), { enabled: !!slug });

  const header = (
    <PageHeader title="Connect Your Website" sub="Show everything you publish on your own site. Paste one piece of code once and it keeps itself up to date." />
  );

  if (!slug) {
    return (
      <div>
        {header}
        <Card>
          <CardHeader title="Which website is it?" sub="We’ll create your feed and give you the code for your site." />
          <SiteForm profile={profile} onSaved={onProfile} />
        </Card>
      </div>
    );
  }

  // The dashboard and the public feed are the same server, so this address is
  // right wherever the app runs.
  const origin = window.location.origin;
  const isLocal = ['localhost', '127.0.0.1'].includes(window.location.hostname);
  const chosen = PLATFORMS.find((p) => p.id === platform)!;
  const code =
    platform === 'react'
      ? `const res = await fetch("${origin}/api/public/${slug}/${kind}");
const { ${kind}, total } = await res.json();`
      : `<div id="netrasocial-content"></div>
<script
  data-client="${slug}"
  data-api="${origin}"${kind === 'podcasts' ? '\n  data-type="podcasts"' : ''}
  src="${origin}/static/embed.js">
</script>`;

  return (
    <div className="space-y-6">
      {header}

      <Card>
        {editing ? (
          <SiteForm
            profile={profile}
            onCancel={() => setEditing(false)}
            onSaved={(p) => {
              onProfile(p);
              setEditing(false);
            }}
          />
        ) : (
          <div className="flex flex-wrap items-center gap-4 p-5 sm:p-6">
            <div className="grid place-items-center w-11 h-11 rounded-xl bg-emerald-50 text-emerald-700 shrink-0">
              <Globe className="w-5 h-5" />
            </div>
            <div className="min-w-0 flex-1">
              <div className="font-bold text-slate-900 truncate">{profile.website_url || 'No website address yet'}</div>
              <div className="text-sm text-slate-500">
                {profile.business_name || slug}
                {feed.data && `, ${feed.data.postTotal} ${feed.data.postTotal === 1 ? 'article' : 'articles'} and ${feed.data.podcastTotal} ${feed.data.podcastTotal === 1 ? 'episode' : 'episodes'} in your feed`}
              </div>
            </div>
            <Button variant="secondary" onClick={() => setEditing(true)}>
              <PenLine className="w-4 h-4" /> {profile.website_url ? 'Change' : 'Add address'}
            </Button>
          </div>
        )}
      </Card>

      <Card>
        <CardHeader title="Add it to your site" sub="What is your website built with?" />
        <div className="p-5 sm:p-6">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            {PLATFORMS.map((p) => (
              <button
                key={p.id}
                onClick={() => setPlatform(p.id)}
                aria-pressed={platform === p.id}
                className={`flex items-center gap-2.5 rounded-xl border px-3.5 py-3 text-sm font-semibold text-left transition-colors cursor-pointer ${
                  platform === p.id
                    ? 'border-emerald-600 bg-emerald-50 ring-1 ring-emerald-600 text-slate-900'
                    : 'border-slate-200 text-slate-700 hover:border-slate-300'
                }`}
              >
                <BrandIcon brand={p.brand} /> {p.label}
              </button>
            ))}
          </div>

          <div className="mt-6 flex flex-wrap items-center gap-2 text-sm">
            <span className="font-semibold text-slate-700 mr-1">Show</span>
            {(['posts', 'podcasts'] as const).map((k) => (
              <button
                key={k}
                onClick={() => setKind(k)}
                aria-pressed={kind === k}
                className={`rounded-full border px-3 py-1 font-semibold cursor-pointer ${
                  kind === k ? 'border-emerald-600 bg-emerald-600 text-white' : 'border-slate-200 text-slate-600 hover:border-slate-300'
                }`}
              >
                {k === 'posts' ? 'Articles' : 'Podcast episodes'}
              </button>
            ))}
          </div>

          <ol className="mt-5 space-y-2 list-decimal pl-5 text-sm text-slate-700 marker:font-bold marker:text-slate-900">
            {chosen.steps.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ol>
          <div className="mt-5">
            <CodeBlock code={code} />
          </div>
          {isLocal && (
            <p className="mt-3 text-sm text-amber-700">
              You’re viewing this on your own computer, so this code points to it and won’t work on a public site. Copy it
              from your live dashboard instead.
            </p>
          )}
        </div>
      </Card>

      <Card>
        <CardHeader
          title="What visitors will see"
          action={
            <a
              href={`/api/public/${slug}/posts`}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 text-sm font-semibold text-emerald-700 hover:text-emerald-800"
            >
              Open raw feed <ExternalLink className="w-3.5 h-3.5" />
            </a>
          }
        />
        <div className="p-5 sm:p-6">
          {feed.loading ? (
            <SkeletonRows rows={1} className="h-40" />
          ) : !feed.data ? (
            <LoadError message={feed.error} onRetry={() => void feed.reload()} />
          ) : feed.data.posts.length === 0 ? (
            <EmptyState
              title="Your feed is empty"
              sub="Approve an article on WhatsApp and it will appear on your site by itself."
              action={
                <Button variant="secondary" onClick={() => onNavigate('whatsapp')}>
                  Open WhatsApp Flow
                </Button>
              }
            />
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-5">
              {feed.data.posts.map((p) => (
                <article key={p.slug} className="min-w-0">
                  {p.image ? (
                    <img src={p.image} alt="" loading="lazy" className="aspect-video w-full rounded-xl object-cover bg-slate-100" />
                  ) : (
                    <div className="grid aspect-video w-full place-items-center rounded-xl bg-slate-100">
                      <Badge>No image</Badge>
                    </div>
                  )}
                  <h3 className="mt-3 text-sm font-bold text-slate-900 line-clamp-2">{p.title}</h3>
                  <p className="mt-1 text-sm text-slate-500 line-clamp-2">{p.description}</p>
                </article>
              ))}
            </div>
          )}
        </div>
      </Card>
    </div>
  );
};
