import React, { useMemo, useState } from 'react';
import { CheckCircle2, FileText, RotateCcw, Search, Trash2, XCircle } from 'lucide-react';
import { PostBadges } from '../PostBadges';
import { PostViewer } from '../PostViewer';
import {
  Button,
  Card,
  ConfirmButton,
  EmptyState,
  Input,
  LoadError,
  PageHeader,
  RefreshButton,
  SkeletonRows,
  Tabs,
  toast,
} from '../ui';
import { deleteCmsPost, getCmsPost, saveCmsPost, updateCmsPostStatus } from '../../api';
import { KEYS, refreshLibrary, useLibrary } from '../../lib/data';
import { mutate } from '../../lib/resource';
import type { CmsPost } from '../../types';

type Filter = 'all' | CmsPost['status'];

const EMPTY: Record<Filter, { title: string; sub: string }> = {
  all: { title: 'Your library is empty', sub: 'Blogs and podcasts you save, and everything from WhatsApp Flow, appear here.' },
  draft: { title: 'No drafts', sub: 'Anything you save from Blog or Podcast starts here.' },
  approved: { title: 'Nothing approved yet', sub: 'Drafts you approve are kept here.' },
  published: { title: 'Nothing published yet', sub: 'Articles go live when you approve them on WhatsApp.' },
  rejected: { title: 'Nothing rejected', sub: 'Drafts you turn down, here or on WhatsApp, are kept in this list.' },
};

// No "published" here: going live only happens by approving on WhatsApp.
type SettableStatus = Exclude<CmsPost['status'], 'published'>;

const DONE: Record<SettableStatus, string> = {
  draft: 'Moved to drafts',
  approved: 'Approved',
  rejected: 'Moved to rejected',
};

export const ContentLibrary: React.FC<{ onNavigate: (id: string) => void }> = ({ onNavigate }) => {
  const { data: posts, error, loading, fetching, reload } = useLibrary();
  const [filter, setFilter] = useState<Filter>('all');
  const [query, setQuery] = useState('');
  const [busy, setBusy] = useState<string | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);

  const counts = useMemo(() => {
    const c: Record<Filter, number> = { all: 0, draft: 0, approved: 0, published: 0, rejected: 0 };
    for (const p of posts ?? []) {
      c.all++;
      c[p.status]++;
    }
    return c;
  }, [posts]);

  const q = query.trim().toLowerCase();
  const shown = (posts ?? []).filter(
    (p) => (filter === 'all' || p.status === filter) && (!q || `${p.title} ${p.excerpt}`.toLowerCase().includes(q))
  );
  const open = posts?.find((p) => p.id === openId);

  const act = async (post: CmsPost, work: () => Promise<unknown>, change: (rows: CmsPost[]) => CmsPost[], done: string) => {
    setBusy(post.id);
    try {
      await work();
      mutate<CmsPost[]>(KEYS.library, change);
      toast(done);
    } catch (e) {
      toast(e instanceof Error ? e.message : 'That didn’t work. Please try again.', true);
    } finally {
      setBusy(null);
    }
  };

  const setStatus = (post: CmsPost, status: SettableStatus) =>
    act(
      post,
      () => updateCmsPostStatus(post.id, status),
      (rows) => rows.map((p) => (p.id === post.id ? { ...p, status } : p)),
      DONE[status]
    );

  const remove = (post: CmsPost) =>
    act(post, () => deleteCmsPost(post.id), (rows) => rows.filter((p) => p.id !== post.id), 'Deleted');

  // WhatsApp Flow items belong to that flow, so a rejected one is reused by
  // copying it into an editable draft rather than by changing it.
  const reuse = async (post: CmsPost) => {
    setBusy(post.id);
    try {
      const full = await getCmsPost(post.id);
      await saveCmsPost({
        title: full.title,
        content: full.content,
        excerpt: full.excerpt,
        focus_keyword: full.focus_keyword,
        tags: full.tags,
        website_name: full.website_name,
        word_count: full.word_count,
      });
      await refreshLibrary();
      toast('Copied to your drafts');
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Could not copy it.', true);
    } finally {
      setBusy(null);
    }
  };

  const actions = (post: CmsPost) => {
    const waiting = busy === post.id;
    if (post.source === 'whatsapp_flow') {
      if (post.status === 'draft') return <span className="text-xs text-slate-500">Approve or reject it on WhatsApp</span>;
      if (post.status !== 'rejected') return null;
      return (
        <Button variant="secondary" onClick={() => reuse(post)} loading={waiting}>
          {!waiting && <RotateCcw className="w-4 h-4" />} Copy to drafts
        </Button>
      );
    }
    return (
      <>
        {post.status === 'draft' && (
          <>
            <Button variant="secondary" onClick={() => setStatus(post, 'rejected')} disabled={waiting}>
              <XCircle className="w-4 h-4" /> Reject
            </Button>
            <Button onClick={() => setStatus(post, 'approved')} loading={waiting}>
              {!waiting && <CheckCircle2 className="w-4 h-4" />} Approve
            </Button>
          </>
        )}
        {post.status === 'published' && (
          <ConfirmButton confirmLabel="Take it off your site?" onConfirm={() => setStatus(post, 'approved')} loading={waiting}>
            Unpublish
          </ConfirmButton>
        )}
        {post.status === 'rejected' && (
          <Button variant="secondary" onClick={() => setStatus(post, 'draft')} loading={waiting}>
            {!waiting && <RotateCcw className="w-4 h-4" />} Move to drafts
          </Button>
        )}
        <ConfirmButton
          variant="ghost"
          confirmLabel="Delete for good?"
          onConfirm={() => remove(post)}
          disabled={waiting}
          aria-label="Delete"
          className="!px-3"
        >
          <Trash2 className="w-4 h-4" />
        </ConfirmButton>
      </>
    );
  };

  return (
    <div>
      <PageHeader
        title="Content Library"
        sub="Everything you've saved, plus every article made through WhatsApp Flow."
        action={<RefreshButton busy={fetching} onClick={() => void reload()} />}
      />

      <div className="flex flex-col-reverse sm:flex-row sm:items-center justify-between gap-3 mb-5">
        <Tabs<Filter>
          value={filter}
          onChange={setFilter}
          items={[
            { id: 'all', label: 'All', count: posts && counts.all },
            { id: 'draft', label: 'Drafts', count: posts && counts.draft },
            { id: 'approved', label: 'Approved', count: posts && counts.approved },
            { id: 'published', label: 'Published', count: posts && counts.published },
            { id: 'rejected', label: 'Rejected', count: posts && counts.rejected },
          ]}
        />
        <div className="relative sm:w-56 shrink-0">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-400" />
          <Input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search" aria-label="Search your library" className="!pl-9 !bg-white" />
        </div>
      </div>

      {error && (
        <div className="mb-4">
          <LoadError message={error} onRetry={() => void reload()} />
        </div>
      )}

      {loading ? (
        <SkeletonRows rows={5} className="h-24" />
      ) : !posts ? null : shown.length === 0 ? (
        <Card>
          <EmptyState
            icon={<FileText className="w-8 h-8" />}
            title={q ? `Nothing matches “${query.trim()}”` : EMPTY[filter].title}
            sub={q ? undefined : EMPTY[filter].sub}
            action={
              !q && filter === 'all' ? <Button onClick={() => onNavigate('blog')}>Write your first article</Button> : undefined
            }
          />
        </Card>
      ) : (
        <Card className="divide-y divide-slate-100">
          {shown.map((post) => (
            <div key={post.id} className="flex flex-col md:flex-row md:items-center justify-between gap-x-6 gap-y-3 p-4 sm:px-6 sm:py-5">
              <button onClick={() => setOpenId(post.id)} className="group min-w-0 text-left cursor-pointer">
                <PostBadges post={post} />
                <div className="mt-1.5 font-bold text-slate-900 group-hover:text-emerald-700 line-clamp-2">
                  {post.title}
                </div>
                {post.excerpt && <p className="text-sm text-slate-500 mt-0.5 line-clamp-1">{post.excerpt}</p>}
              </button>
              <div className="flex flex-wrap items-center gap-2 shrink-0">{actions(post)}</div>
            </div>
          ))}
        </Card>
      )}

      {open && (
        <PostViewer
          key={open.id}
          post={open}
          load={getCmsPost}
          onClose={() => setOpenId(null)}
          editable={open.source === 'cms'}
          onSaved={(saved) =>
            mutate<CmsPost[]>(KEYS.library, (rows) =>
              rows.map((p) => (p.id === saved.id ? { ...saved, content: undefined } : p))
            )
          }
        />
      )}
    </div>
  );
};
