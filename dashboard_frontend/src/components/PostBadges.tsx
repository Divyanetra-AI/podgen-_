import React from 'react';
import { Mic } from 'lucide-react';
import { BrandIcon } from './BrandIcon';
import { Badge } from './ui';
import type { CmsPost } from '../types';

export const STATUS_LABEL: Record<CmsPost['status'], string> = {
  draft: 'Draft',
  approved: 'Approved',
  published: 'Published',
  rejected: 'Rejected',
};

const STATUS_COLOR: Record<CmsPost['status'], 'slate' | 'amber' | 'emerald' | 'rose'> = {
  draft: 'amber',
  approved: 'slate',
  published: 'emerald',
  rejected: 'rose',
};

export const StatusBadge: React.FC<{ status: CmsPost['status'] }> = ({ status }) => (
  <Badge color={STATUS_COLOR[status]}>{STATUS_LABEL[status]}</Badge>
);

export const formatDay = (iso: string | null) =>
  iso ? new Date(iso).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }) : '';

export const PostBadges: React.FC<{ post: CmsPost }> = ({ post }) => (
  <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-xs text-slate-500">
    <StatusBadge status={post.status} />
    {post.content_type === 'podcast' && (
      <span className="inline-flex items-center gap-1">
        <Mic className="w-3.5 h-3.5" /> Podcast{post.audio_url ? '' : ' script'}
      </span>
    )}
    {post.source === 'whatsapp_flow' && (
      <span className="inline-flex items-center gap-1">
        <BrandIcon brand="whatsapp" className="w-3.5 h-3.5" /> WhatsApp Flow
      </span>
    )}
    {post.word_count > 0 && <span className="tabular-nums">{post.word_count.toLocaleString()} words</span>}
    <span>{formatDay(post.created_at)}</span>
  </div>
);
