import React, { useEffect, useRef, useState } from 'react';
import { Check, Copy, Send, Sparkles } from 'lucide-react';
import { Article } from '../Article';
import { BrandIcon } from '../BrandIcon';
import { SaveBar } from '../SaveBar';
import { TopicStrip } from '../TopicStrip';
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyState,
  ErrorBanner,
  Field,
  Input,
  LoadError,
  PageHeader,
  RefreshButton,
  Select,
  toast,
} from '../ui';
import { generateSocialSnippet, notifyWhatsapp } from '../../api';
import { loadTopics, saveBlog, setBlog, useBlogJob, writeBlog } from '../../lib/studio';
import type { BlogResult, BusinessProfile } from '../../types';

const TONES = ['professional', 'conversational', 'authoritative', 'friendly', 'technical'];
const LENGTHS = [
  { label: 'Short, about 800 words', value: 800 },
  { label: 'Best for search, about 1,400 words', value: 1400 },
  { label: 'In-depth, about 2,000 words', value: 2000 },
  { label: 'Comprehensive, about 2,500 words', value: 2500 },
];

export const Blog: React.FC<{ profile: BusinessProfile; onNavigate: (id: string) => void }> = ({
  profile,
  onNavigate,
}) => {
  const job = useBlogJob();
  const site = profile.business_name || profile.website_url || window.S?.site || '';
  const settings = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (site) void loadTopics(site);
  }, [site]);

  return (
    <div>
      <PageHeader title="Blog" sub="Pick an idea or type your own topic, and get a finished article." />

      <Card className="mb-6 overflow-hidden">
        <CardHeader
          title="Topic ideas"
          sub={
            job.topicsLoading
              ? 'Searching the latest news for your business. The first search can take a minute.'
              : site
              ? `Based on current news for ${site}`
              : undefined
          }
          action={site ? <RefreshButton busy={job.topicsLoading} onClick={() => void loadTopics(site, true)} /> : undefined}
        />
        {!site ? (
          <EmptyState
            title="Tell us your business name first"
            sub="Topic ideas are researched for your business. You can still write your own topic below."
            action={
              <Button variant="secondary" onClick={() => onNavigate('settings')}>
                Add business details
              </Button>
            }
          />
        ) : job.topicsError && !job.topics ? (
          <div className="p-6">
            <LoadError message={job.topicsError} onRetry={() => void loadTopics(site, true)} />
          </div>
        ) : job.topics?.length === 0 ? (
          <EmptyState title="No ideas found this time" sub="Refresh to search again, or write your own topic below." />
        ) : (
          <TopicStrip
            topics={job.topics}
            selected={job.topic}
            onSelect={(topic) => {
              setBlog({ topic });
              settings.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
            }}
          />
        )}
      </Card>

      <div ref={settings}>
        <Card>
          <CardHeader title="Your article" />
          <form
            className="p-5 sm:p-6 space-y-4"
            onSubmit={(e) => {
              e.preventDefault();
              void writeBlog(site);
            }}
          >
            <Field label="Topic">
              <Input
                value={job.topic}
                onChange={(e) => setBlog({ topic: e.target.value })}
                placeholder="e.g. How small clinics can cut no-shows"
              />
            </Field>
            <Field label="Target keywords" hint="Separate with commas. Leave blank and we'll choose them.">
              <Input
                value={job.keywords}
                onChange={(e) => setBlog({ keywords: e.target.value })}
                placeholder="clinic scheduling, appointment reminders"
              />
            </Field>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <Field label="Tone">
                <Select value={job.tone} onChange={(e) => setBlog({ tone: e.target.value })}>
                  {TONES.map((t) => (
                    <option key={t} value={t}>
                      {t[0].toUpperCase() + t.slice(1)}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="Length">
                <Select value={job.wordCount} onChange={(e) => setBlog({ wordCount: Number(e.target.value) })}>
                  {LENGTHS.map((l) => (
                    <option key={l.value} value={l.value}>
                      {l.label}
                    </option>
                  ))}
                </Select>
              </Field>
            </div>
            {job.error && <ErrorBanner message={job.error} />}
            <Button type="submit" className="w-full" loading={job.generating}>
              {!job.generating && <Sparkles className="w-4 h-4" />}
              {job.generating ? 'Writing your article' : job.result ? 'Write a new article' : 'Write article'}
            </Button>
          </form>
        </Card>
      </div>

      {job.generating && (
        <Card className="mt-6 p-6 sm:p-8">
          <div className="space-y-3 animate-pulse" aria-hidden="true">
            <div className="h-7 w-3/4 rounded-lg bg-slate-100" />
            {[100, 96, 88, 60, 100, 92, 70].map((w, i) => (
              <div key={i} className="h-3.5 rounded bg-slate-100" style={{ width: `${w}%` }} />
            ))}
          </div>
          <p className="mt-5 text-sm text-slate-500">
            This usually takes a minute or two. You can open other sections; your article keeps going.
          </p>
        </Card>
      )}

      {job.result && <Result key={job.startedAt} result={job.result} profile={profile} site={site} />}

      {(job.generating || job.result) && (
        <SaveBar
          writing={job.generating}
          startedAt={job.startedAt}
          writingLabel="Writing your article"
          readyLabel="Your article is ready"
          saveWhenReady={job.saveWhenReady}
          onSaveWhenReady={(saveWhenReady) => setBlog({ saveWhenReady })}
          save={job.save}
          onSave={() => void saveBlog(site)}
          onOpenLibrary={() => onNavigate('library')}
        />
      )}
    </div>
  );
};

const Result: React.FC<{ result: BlogResult; profile: BusinessProfile; site: string }> = ({ result, profile, site }) => {
  const [phone, setPhone] = useState(profile.whatsapp_phone || '');
  const [sending, setSending] = useState(false);
  const [sent, setSent] = useState(false);
  const [writing, setWriting] = useState<'linkedin' | 'twitter' | null>(null);
  const [post, setPost] = useState<{ name: string; text: string } | null>(null);
  const [error, setError] = useState('');

  const writePost = async (platform: 'linkedin' | 'twitter', name: string) => {
    setWriting(platform);
    setError('');
    try {
      const d = await generateSocialSnippet(platform, result.blog_content, result.meta_title, site);
      setPost({ name, text: d.post_text });
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to write the post.');
    } finally {
      setWriting(null);
    }
  };

  const send = async () => {
    if (!phone.trim()) return setError('Enter a WhatsApp number first.');
    setSending(true);
    setError('');
    try {
      await notifyWhatsapp({
        to_number: phone,
        blog_title: result.meta_title,
        blog_desc: result.meta_description,
        blog_slug: result.slug,
        read_time: result.estimated_read_time,
        tags: result.tags,
      });
      setSent(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to send for approval.');
    } finally {
      setSending(false);
    }
  };

  return (
    <Card className="mt-6">
      <CardHeader
        title={result.meta_title}
        sub={[result.estimated_read_time, result.focus_keyword].filter(Boolean).join(', ')}
      />
      <div className="p-5 sm:p-8">
        <div className="mx-auto max-w-[68ch]">
          <Article markdown={result.blog_content} />
          {result.faq?.length > 0 && (
            <div className="mt-8 border-t border-slate-100 pt-6">
              <h2 className="text-lg font-extrabold text-slate-900 mb-4">Common questions</h2>
              <div className="space-y-4">
                {result.faq.map((f) => (
                  <div key={f.question}>
                    <div className="text-sm font-bold text-slate-900">{f.question}</div>
                    <div className="text-sm text-slate-600 mt-0.5">{f.answer}</div>
                  </div>
                ))}
              </div>
            </div>
          )}
          {result.tags?.length > 0 && (
            <div className="mt-6 flex flex-wrap gap-1.5">
              {result.tags.map((t) => (
                <Badge key={t}>{t}</Badge>
              ))}
            </div>
          )}
        </div>
      </div>

      <div className="border-t border-slate-100 p-5 sm:p-6 space-y-5">
        {error && <ErrorBanner message={error} />}
        <div>
          <div className="text-sm font-bold text-slate-900 mb-3">Turn it into a social post</div>
          <div className="flex flex-wrap gap-3">
            <Button variant="secondary" loading={writing === 'linkedin'} disabled={!!writing} onClick={() => writePost('linkedin', 'LinkedIn post')}>
              <BrandIcon brand="linkedin" className="w-4 h-4" /> LinkedIn post
            </Button>
            <Button variant="secondary" loading={writing === 'twitter'} disabled={!!writing} onClick={() => writePost('twitter', 'X thread')}>
              <BrandIcon brand="x" className="w-4 h-4" /> X thread
            </Button>
          </div>
          {post && (
            <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-700">
              <div className="flex items-center justify-between gap-3 mb-2">
                <span className="font-bold text-slate-900">{post.name}</span>
                <button
                  onClick={() => navigator.clipboard.writeText(post.text).then(() => toast('Copied'))}
                  className="inline-flex items-center gap-1.5 font-semibold text-slate-600 hover:text-emerald-700 cursor-pointer"
                >
                  <Copy className="w-3.5 h-3.5" /> Copy
                </button>
              </div>
              <div className="whitespace-pre-wrap">{post.text}</div>
            </div>
          )}
        </div>
        <Field label="Send for approval on WhatsApp">
          <Input value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="+91XXXXXXXXXX" inputMode="tel" />
        </Field>
        <Button variant="secondary" onClick={send} loading={sending} disabled={sent}>
          {sent ? <Check className="w-4 h-4" /> : !sending && <Send className="w-4 h-4" />}
          {sent ? 'Sent' : 'Send for approval'}
        </Button>
      </div>
    </Card>
  );
};
