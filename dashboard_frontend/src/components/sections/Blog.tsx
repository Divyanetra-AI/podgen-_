import React, { useEffect, useState } from 'react';
import { Sparkles, RefreshCw, Send, Save, Linkedin, Twitter, Check } from 'lucide-react';
import {
  Card,
  CardHeader,
  Button,
  Field,
  Input,
  Select,
  PageHeader,
  Spinner,
  ErrorBanner,
  EmptyState,
  Badge,
} from '../ui';
import { suggestTopics, generateBlog, notifyWhatsapp, saveCmsPost, generateSocialSnippet } from '../../api';
import type { BlogResult, BusinessProfile, Topic } from '../../types';

const TONES = ['professional', 'conversational', 'authoritative', 'friendly', 'technical'];
const LENGTHS = [
  { label: 'Concise ~800w', value: 800 },
  { label: 'SEO Optimal ~1400w', value: 1400 },
  { label: 'In-depth ~2000w', value: 2000 },
  { label: 'Comprehensive ~2500w', value: 2500 },
];

export const Blog: React.FC<{ profile: BusinessProfile }> = ({ profile }) => {
  const [topics, setTopics] = useState<Topic[] | null>(null);
  const [topicsLoading, setTopicsLoading] = useState(true);
  const [topic, setTopic] = useState('');
  const [keywords, setKeywords] = useState('');
  const [tone, setTone] = useState('professional');
  const [wordCount, setWordCount] = useState(1400);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState<BlogResult | null>(null);

  const [phone, setPhone] = useState(profile.whatsapp_phone || '');
  const [sending, setSending] = useState(false);
  const [sent, setSent] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [socialLoading, setSocialLoading] = useState<'linkedin' | 'twitter' | null>(null);
  const [socialPost, setSocialPost] = useState<{ platform: string; text: string } | null>(null);

  const loadTopics = () => {
    setTopicsLoading(true);
    suggestTopics(profile.business_name || profile.website_url || 'your brand')
      .then((d) => setTopics(d.topics))
      .catch(() => setTopics([]))
      .finally(() => setTopicsLoading(false));
  };

  useEffect(() => {
    loadTopics();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleGenerate = async () => {
    if (!topic.trim()) {
      setError('Enter a topic first.');
      return;
    }
    setError('');
    setGenerating(true);
    setResult(null);
    setSent(false);
    setSaved(false);
    setSocialPost(null);
    try {
      const d = await generateBlog({
        website_name: profile.business_name || profile.website_url || '',
        topic,
        keywords,
        tone,
        word_count: wordCount,
      });
      setResult(d);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to generate blog.');
    } finally {
      setGenerating(false);
    }
  };

  const handleSendApproval = async () => {
    if (!result || !phone.trim()) return;
    setSending(true);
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

  const handleSaveLibrary = async () => {
    if (!result) return;
    setSaving(true);
    try {
      await saveCmsPost({
        title: result.meta_title,
        slug: result.slug,
        content: result.blog_content,
        excerpt: result.meta_description,
        focus_keyword: result.focus_keyword,
        tags: result.tags,
        website_name: profile.business_name || profile.website_url || '',
        word_count: result.blog_content.split(/\s+/).length,
      });
      setSaved(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to save to library.');
    } finally {
      setSaving(false);
    }
  };

  const html = result && window.marked ? window.marked.parse(result.blog_content) : '';

  return (
    <div>
      <PageHeader title="Blog" sub="Generate SEO-ready long-form articles with Gemini." />

      <Card className="mb-6">
        <CardHeader
          title="AI topic ideas"
          sub={`For ${profile.business_name || profile.website_url || 'your brand'}`}
          action={
            <button
              onClick={loadTopics}
              className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-500 hover:text-emerald-700 cursor-pointer"
            >
              <RefreshCw className="w-3.5 h-3.5" /> Refresh
            </button>
          }
        />
        <div className="p-6">
          {topicsLoading ? (
            <Spinner label="Analysing top topics for your brand…" />
          ) : !topics || topics.length === 0 ? (
            <EmptyState title="No suggestions yet" sub="Write your own topic below instead." />
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              {topics.map((t, i) => (
                <button
                  key={i}
                  onClick={() => setTopic(t.title)}
                  className="text-left p-4 rounded-xl border border-slate-200 hover:border-emerald-300 hover:bg-emerald-50/50 transition-colors cursor-pointer"
                >
                  <Badge color="emerald">{t.category}</Badge>
                  <div className="text-sm font-bold text-slate-900 mt-2">{t.title}</div>
                  <div className="text-xs text-slate-500 mt-1 line-clamp-2">{t.description}</div>
                </button>
              ))}
            </div>
          )}
        </div>
      </Card>

      <Card className="mb-6">
        <CardHeader title="Blog settings" />
        <div className="p-6 space-y-4">
          <Field label="Topic *">
            <Input
              value={topic}
              onChange={(e) => setTopic(e.target.value)}
              placeholder="e.g. Best AI tools for small businesses in 2025"
            />
          </Field>
          <Field label="Target keywords" hint="Comma-separated. Leave blank to auto-detect.">
            <Input value={keywords} onChange={(e) => setKeywords(e.target.value)} placeholder="ai tools, small business" />
          </Field>
          <div className="grid grid-cols-2 gap-4">
            <Field label="Tone">
              <Select value={tone} onChange={(e) => setTone(e.target.value)}>
                {TONES.map((t) => (
                  <option key={t} value={t}>
                    {t[0].toUpperCase() + t.slice(1)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Length">
              <Select value={wordCount} onChange={(e) => setWordCount(Number(e.target.value))}>
                {LENGTHS.map((l) => (
                  <option key={l.value} value={l.value}>
                    {l.label}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          {error && <ErrorBanner message={error} />}
          <Button className="w-full" onClick={handleGenerate} loading={generating}>
            <Sparkles className="w-4 h-4" /> Generate SEO Blog
          </Button>
        </div>
      </Card>

      {result && (
        <Card className="mb-6">
          <CardHeader title={result.meta_title} sub={`${result.estimated_read_time} · ${result.focus_keyword}`} />
          <div className="p-6 space-y-5">
            <div className="flex flex-wrap gap-1.5">
              {result.tags.map((t) => (
                <Badge key={t}>{t}</Badge>
              ))}
            </div>
            <div
              className="prose prose-sm max-w-none prose-headings:font-black prose-a:text-emerald-700"
              dangerouslySetInnerHTML={{ __html: html }}
            />
            {result.faq.length > 0 && (
              <div className="border-t border-slate-100 pt-5">
                <div className="text-sm font-bold text-slate-900 mb-3">FAQ</div>
                <div className="space-y-3">
                  {result.faq.map((f, i) => (
                    <div key={i}>
                      <div className="text-sm font-semibold text-slate-800">{f.question}</div>
                      <div className="text-sm text-slate-500">{f.answer}</div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div className="border-t border-slate-100 pt-5 grid grid-cols-1 sm:grid-cols-3 gap-3">
              <Button variant="secondary" onClick={handleSaveLibrary} loading={saving} disabled={saved}>
                {saved ? <Check className="w-4 h-4" /> : <Save className="w-4 h-4" />}
                {saved ? 'Saved to Library' : 'Save to Library'}
              </Button>
              <Button
                variant="secondary"
                loading={socialLoading === 'linkedin'}
                onClick={async () => {
                  setSocialLoading('linkedin');
                  try {
                    const d = await generateSocialSnippet(
                      'linkedin',
                      result.blog_content,
                      result.meta_title,
                      profile.business_name || profile.website_url
                    );
                    setSocialPost({ platform: 'LinkedIn', text: d.post_text });
                  } catch (e) {
                    setError(e instanceof Error ? e.message : 'Failed to generate post.');
                  } finally {
                    setSocialLoading(null);
                  }
                }}
              >
                <Linkedin className="w-4 h-4" /> LinkedIn Post
              </Button>
              <Button
                variant="secondary"
                loading={socialLoading === 'twitter'}
                onClick={async () => {
                  setSocialLoading('twitter');
                  try {
                    const d = await generateSocialSnippet(
                      'twitter',
                      result.blog_content,
                      result.meta_title,
                      profile.business_name || profile.website_url
                    );
                    setSocialPost({ platform: 'Twitter/X', text: d.post_text });
                  } catch (e) {
                    setError(e instanceof Error ? e.message : 'Failed to generate post.');
                  } finally {
                    setSocialLoading(null);
                  }
                }}
              >
                <Twitter className="w-4 h-4" /> Twitter Thread
              </Button>
            </div>

            {socialPost && (
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-700 whitespace-pre-wrap">
                <div className="font-bold text-slate-900 mb-1.5">{socialPost.platform} draft</div>
                {socialPost.text}
              </div>
            )}

            <div className="border-t border-slate-100 pt-5">
              <div className="text-sm font-bold text-slate-900 mb-3">Send for WhatsApp approval</div>
              <div className="flex gap-3">
                <Input
                  value={phone}
                  onChange={(e) => setPhone(e.target.value)}
                  placeholder="+91XXXXXXXXXX"
                  className="flex-1"
                />
                <Button onClick={handleSendApproval} loading={sending} disabled={sent}>
                  {sent ? <Check className="w-4 h-4" /> : <Send className="w-4 h-4" />}
                  {sent ? 'Sent' : 'Send for Approval'}
                </Button>
              </div>
            </div>
          </div>
        </Card>
      )}
    </div>
  );
};
