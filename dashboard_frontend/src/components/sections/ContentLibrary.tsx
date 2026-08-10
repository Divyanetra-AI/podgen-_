import React, { useEffect, useState } from 'react';
import { Trash2, CheckCircle2, Rocket, FileText, RotateCcw, MessageCircle } from 'lucide-react';
import { Card, PageHeader, Badge, Spinner, EmptyState, ErrorBanner, Button } from '../ui';
import { listCmsPosts, updateCmsPostStatus, deleteCmsPost } from '../../api';
import type { CmsCounts, CmsPost } from '../../types';

const FILTERS: Array<{ id: 'all' | CmsPost['status']; label: string }> = [
  { id: 'all', label: 'All' },
  { id: 'draft', label: 'Draft' },
  { id: 'approved', label: 'Approved' },
  { id: 'published', label: 'Published' },
];

const statusColor: Record<CmsPost['status'], 'slate' | 'amber' | 'emerald'> = {
  draft: 'slate',
  approved: 'amber',
  published: 'emerald',
};

export const ContentLibrary: React.FC = () => {
  const [filter, setFilter] = useState<'all' | CmsPost['status']>('all');
  const [posts, setPosts] = useState<CmsPost[] | null>(null);
  const [counts, setCounts] = useState<CmsCounts | null>(null);
  const [error, setError] = useState('');
  const [busyId, setBusyId] = useState<string | null>(null);

  // Returns the promise so action handlers can await it — see changeStatus().
  const load = () => {
    setError('');
    return listCmsPosts(filter)
      .then((d) => {
        setPosts(d.posts);
        setCounts(d.counts);
      })
      .catch((e) => setError(e instanceof Error ? e.message : 'Failed to load content library.'));
  };

  useEffect(() => {
    setPosts(null);
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filter]);

  // Both handlers AWAIT the refetch before clearing busyId. Firing it
  // un-awaited (as they did) cleared the flag while the list request was
  // still in flight, so the row briefly re-enabled its buttons while still
  // showing pre-action data — the same window that made the admin Approve
  // button look like it had done nothing and invited a second click. Here a
  // second Delete would 404 on an already-deleted id. Awaiting is used
  // rather than an optimistic edit because the status counts have to come
  // from the server regardless.
  const changeStatus = async (post: CmsPost, status: CmsPost['status']) => {
    setBusyId(post.id);
    try {
      await updateCmsPostStatus(post.id, status);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to update status.');
    } finally {
      setBusyId(null);
    }
  };

  const remove = async (post: CmsPost) => {
    setBusyId(post.id);
    try {
      await deleteCmsPost(post.id);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to delete post.');
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div>
      <PageHeader
        title="Content Library"
        sub="Every blog post you've saved from the Blog tab, plus everything generated and approved through WhatsApp Flow."
      />

      <div className="flex gap-2 mb-5">
        {FILTERS.map((f) => (
          <button
            key={f.id}
            onClick={() => setFilter(f.id)}
            className={`px-3.5 py-1.5 rounded-full text-sm font-semibold border transition-colors cursor-pointer ${
              filter === f.id
                ? 'bg-emerald-600 border-emerald-600 text-white'
                : 'bg-white border-slate-200 text-slate-600 hover:border-slate-300'
            }`}
          >
            {f.label}
            {counts && (
              <span className="ml-1.5 opacity-70">
                {f.id === 'all' ? counts.total : counts[f.id]}
              </span>
            )}
          </button>
        ))}
      </div>

      {error && <ErrorBanner message={error} />}

      {posts === null ? (
        <Spinner label="Loading content library…" />
      ) : posts.length === 0 ? (
        <Card>
          <EmptyState
            icon={<FileText className="w-8 h-8" />}
            title="Nothing here yet"
            sub="Posts you save from the Blog tab, and blogs approved through WhatsApp Flow, will show up here."
          />
        </Card>
      ) : (
        <div className="space-y-3">
          {posts.map((post) => (
            <Card key={post.id} className="p-5">
              <div className="flex items-start justify-between gap-4">
                <div className="min-w-0">
                  <div className="flex items-center gap-2 mb-1.5">
                    <Badge color={statusColor[post.status]}>{post.status}</Badge>
                    {post.source === 'whatsapp_flow' && (
                      <Badge color="slate">
                        <MessageCircle className="w-3 h-3" /> via WhatsApp Flow
                      </Badge>
                    )}
                    {post.seo_score > 0 && <Badge>SEO {post.seo_score}/100</Badge>}
                    {post.word_count > 0 && <Badge>{post.word_count} words</Badge>}
                  </div>
                  <div className="font-bold text-slate-900 truncate">{post.title}</div>
                  {post.excerpt && <p className="text-sm text-slate-500 mt-1 line-clamp-2">{post.excerpt}</p>}
                </div>
                {post.source === 'cms' && (
                  <div className="flex items-center gap-2 shrink-0">
                    {post.status === 'draft' && (
                      <Button
                        variant="secondary"
                        onClick={() => changeStatus(post, 'approved')}
                        loading={busyId === post.id}
                      >
                        <CheckCircle2 className="w-4 h-4" /> Approve
                      </Button>
                    )}
                    {post.status === 'approved' && (
                      <Button
                        variant="secondary"
                        onClick={() => changeStatus(post, 'published')}
                        loading={busyId === post.id}
                      >
                        <Rocket className="w-4 h-4" /> Publish
                      </Button>
                    )}
                    {post.status === 'published' && (
                      <Button
                        variant="secondary"
                        onClick={() => changeStatus(post, 'approved')}
                        loading={busyId === post.id}
                      >
                        <RotateCcw className="w-4 h-4" /> Unpublish
                      </Button>
                    )}
                    <Button variant="danger" onClick={() => remove(post)} loading={busyId === post.id}>
                      <Trash2 className="w-4 h-4" />
                    </Button>
                  </div>
                )}
              </div>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
};
