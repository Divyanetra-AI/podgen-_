import React, { useEffect, useRef, useState } from 'react';
import { PenLine, X } from 'lucide-react';
import { Article } from './Article';
import { PostBadges } from './PostBadges';
import { Button, Field, Input, LoadError, SkeletonRows, Textarea, toast } from './ui';
import { updateCmsPost } from '../api';
import type { CmsPost } from '../types';
import { useResource } from '../lib/resource';

/** Reads one library item in a panel, and edits it when `editable`. */
export const PostViewer: React.FC<{
  post: CmsPost;
  load: (id: string) => Promise<CmsPost>;
  onClose: () => void;
  editable?: boolean;
  onSaved?: (post: CmsPost) => void;
  actions?: React.ReactNode;
}> = ({ post, load, onClose, editable, onSaved, actions }) => {
  const { data, error, reload } = useResource<CmsPost>(`post:${post.id}`, () => load(post.id));
  const [draft, setDraft] = useState<{ title: string; excerpt: string; content: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    dialog.current?.showModal();
  }, []);

  const save = async () => {
    if (!draft) return;
    setSaving(true);
    try {
      const saved = await updateCmsPost(post.id, draft);
      await reload();
      setDraft(null);
      onSaved?.(saved);
      toast('Changes saved');
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Could not save your changes.', true);
    } finally {
      setSaving(false);
    }
  };

  return (
    <dialog
      ref={dialog}
      onClose={onClose}
      onCancel={(e) => {
        if (draft) e.preventDefault(); // Escape shouldn't discard edits
      }}
      onClick={(e) => {
        if (e.target === dialog.current && !draft) dialog.current?.close();
      }}
      aria-label={post.title}
      className="m-auto w-[min(48rem,calc(100vw-1.5rem))] max-h-[calc(100dvh-2rem)] rounded-2xl bg-white p-0 shadow-2xl backdrop:bg-slate-900/50"
    >
      <div className="flex max-h-[calc(100dvh-2rem)] flex-col">
        <header className="flex items-start justify-between gap-4 border-b border-slate-100 px-5 sm:px-7 py-5">
          <div className="min-w-0">
            <PostBadges post={data ?? post} />
            <h2 className="mt-2 text-lg font-black text-slate-900 leading-snug">{(data ?? post).title}</h2>
          </div>
          <button
            onClick={() => dialog.current?.close()}
            aria-label="Close"
            className="p-2 -mr-2 rounded-lg text-slate-500 hover:bg-slate-100 cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </header>

        <div className="flex-1 overflow-y-auto px-5 sm:px-7 py-6">
          {!data ? (
            error ? <LoadError message={error} onRetry={() => void reload()} /> : <SkeletonRows rows={4} className="h-16" />
          ) : draft ? (
            <div className="space-y-4">
              <Field label="Title">
                <Input value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} />
              </Field>
              <Field label="Summary">
                <Textarea rows={2} value={draft.excerpt} onChange={(e) => setDraft({ ...draft, excerpt: e.target.value })} />
              </Field>
              <Field label={data.content_type === 'podcast' ? 'Script' : 'Article'} hint="Start a line with ## for a heading.">
                <Textarea
                  rows={18}
                  className="font-mono !text-[13px] leading-relaxed"
                  value={draft.content}
                  onChange={(e) => setDraft({ ...draft, content: e.target.value })}
                />
              </Field>
            </div>
          ) : (
            <>
              {data.cover_url && <img src={data.cover_url} alt="" className="mb-6 w-full rounded-xl" />}
              {data.audio_url && <audio controls src={data.audio_url} className="mb-6 w-full" />}
              {data.excerpt && <p className="mb-6 text-slate-600">{data.excerpt}</p>}
              <Article markdown={data.content || 'This item has no text.'} />
            </>
          )}
        </div>

        <footer className="flex flex-wrap items-center justify-end gap-2 border-t border-slate-100 px-5 sm:px-7 py-4 empty:hidden">
          {draft ? (
            <>
              <Button variant="secondary" onClick={() => setDraft(null)} disabled={saving}>
                Discard changes
              </Button>
              <Button onClick={save} loading={saving} disabled={!draft.title.trim()}>
                Save changes
              </Button>
            </>
          ) : (
            <>
              {editable && data && (
                <Button
                  variant="secondary"
                  onClick={() => setDraft({ title: data.title, excerpt: data.excerpt || '', content: data.content || '' })}
                >
                  <PenLine className="w-4 h-4" /> Edit
                </Button>
              )}
              {actions}
            </>
          )}
        </footer>
      </div>
    </dialog>
  );
};
