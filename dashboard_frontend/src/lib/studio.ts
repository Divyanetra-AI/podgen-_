import { useSyncExternalStore } from 'react';
import {
  generateAudio,
  generateBlog,
  generatePodcast,
  saveCmsPost,
  suggestTopics,
  uploadPodcastAudio,
} from '../api';
import type { BlogResult, PodcastResult, Topic } from '../types';
import { refreshLibrary } from './data';

// Work in progress for the Blog and Podcast pages. It lives outside the pages
// so that opening another section doesn't throw it away: a blog keeps being
// written while you look elsewhere, and is still there when you come back.

type SaveState = 'unsaved' | 'saving' | 'saved';

interface Job {
  topic: string;
  generating: boolean;
  startedAt: number;
  /** Save to the library by itself as soon as it is ready. */
  saveWhenReady: boolean;
  save: SaveState;
  savedId: string;
  error: string;
}

export interface BlogJob extends Job {
  keywords: string;
  tone: string;
  wordCount: number;
  result: BlogResult | null;
  topics: Topic[] | null;
  topicsLoading: boolean;
  topicsError: string;
}

export interface PodcastJob extends Job {
  duration: number;
  voice: string;
  result: PodcastResult | null;
  audio: Blob | null;
  audioUrl: string;
  audioLoading: boolean;
}

const job: Job = {
  topic: '',
  generating: false,
  startedAt: 0,
  saveWhenReady: false,
  save: 'unsaved',
  savedId: '',
  error: '',
};

let blog: BlogJob = {
  ...job,
  keywords: '',
  tone: 'professional',
  wordCount: 1400,
  result: null,
  topics: null,
  topicsLoading: false,
  topicsError: '',
};
// 5 minutes matches the automated pipeline's default — audio is billed per
// second, so this is the field that most moves the cost of an episode.
let podcast: PodcastJob = {
  ...job,
  duration: 5,
  voice: 'Aoede',
  result: null,
  audio: null,
  audioUrl: '',
  audioLoading: false,
};

const listeners = new Set<() => void>();
const emit = () => listeners.forEach((l) => l());
const subscribe = (l: () => void) => {
  listeners.add(l);
  return () => {
    listeners.delete(l);
  };
};
export const setBlog = (change: Partial<BlogJob>) => {
  blog = { ...blog, ...change };
  emit();
};
export const setPodcast = (change: Partial<PodcastJob>) => {
  podcast = { ...podcast, ...change };
  emit();
};
export const useBlogJob = () => useSyncExternalStore(subscribe, () => blog);
export const usePodcastJob = () => useSyncExternalStore(subscribe, () => podcast);

const message = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback);
const countWords = (s: string) => s.split(/\s+/).filter(Boolean).length;

// Leaving the page (not just the section) really does lose unsaved work.
window.addEventListener('beforeunload', (e) => {
  const atRisk = (j: Job & { result: unknown }) => j.generating || (j.result && j.save !== 'saved');
  if (atRisk(blog) || atRisk(podcast) || podcast.audioLoading) e.preventDefault();
});

// ── Blog ─────────────────────────────────────────────────────────────────────

const TOPICS_KEY = 'dash-topics';
const TOPICS_MAX_AGE = 12 * 60 * 60 * 1000;

/** Topic ideas take a live news search, so keep them until refreshed. */
export async function loadTopics(site: string, force = false) {
  if (blog.topicsLoading || (!force && blog.topics)) return;
  if (!force) {
    try {
      const saved = JSON.parse(sessionStorage.getItem(TOPICS_KEY) || 'null');
      if (saved?.site === site && Date.now() - saved.at < TOPICS_MAX_AGE) {
        setBlog({ topics: saved.topics });
        return;
      }
    } catch {
      /* unreadable: just load them */
    }
  }
  setBlog({ topicsLoading: true, topicsError: '' });
  try {
    const { topics } = await suggestTopics(site);
    setBlog({ topics });
    try {
      sessionStorage.setItem(TOPICS_KEY, JSON.stringify({ site, topics, at: Date.now() }));
    } catch {
      /* fine: they stay in memory */
    }
  } catch (e) {
    setBlog({ topicsError: message(e, 'Could not load topic ideas.') });
  } finally {
    setBlog({ topicsLoading: false });
  }
}

export async function writeBlog(site: string) {
  if (blog.generating) return;
  if (!blog.topic.trim()) {
    setBlog({ error: 'Enter a topic first.' });
    return;
  }
  setBlog({
    error: '',
    generating: true,
    startedAt: Date.now(),
    result: null,
    saveWhenReady: false,
    save: 'unsaved',
    savedId: '',
  });
  try {
    const result = await generateBlog({
      website_name: site,
      topic: blog.topic,
      keywords: blog.keywords,
      tone: blog.tone,
      word_count: blog.wordCount,
    });
    setBlog({ result, generating: false });
    if (blog.saveWhenReady) await saveBlog(site);
  } catch (e) {
    setBlog({ generating: false, error: message(e, 'Failed to generate the blog.') });
  }
}

export async function saveBlog(site: string) {
  const r = blog.result;
  if (!r || blog.save !== 'unsaved') return;
  setBlog({ save: 'saving', error: '' });
  try {
    const { post_id } = await saveCmsPost({
      title: r.meta_title,
      slug: r.slug,
      content: r.blog_content,
      excerpt: r.meta_description,
      focus_keyword: r.focus_keyword,
      tags: r.tags,
      website_name: site,
      word_count: countWords(r.blog_content),
    });
    setBlog({ save: 'saved', savedId: post_id });
    void refreshLibrary();
  } catch (e) {
    setBlog({ save: 'unsaved', error: message(e, 'Failed to save to your library.') });
  }
}

// ── Podcast ──────────────────────────────────────────────────────────────────

export async function writePodcast(site: string) {
  if (podcast.generating) return;
  if (!podcast.topic.trim()) {
    setPodcast({ error: 'Enter an episode topic first.' });
    return;
  }
  if (podcast.audioUrl) URL.revokeObjectURL(podcast.audioUrl);
  setPodcast({
    error: '',
    generating: true,
    startedAt: Date.now(),
    result: null,
    audio: null,
    audioUrl: '',
    saveWhenReady: false,
    save: 'unsaved',
    savedId: '',
  });
  try {
    const result = await generatePodcast({
      website_name: site,
      topic: podcast.topic,
      duration_minutes: podcast.duration,
    });
    setPodcast({ result, generating: false });
    if (podcast.saveWhenReady) await savePodcast(site);
  } catch (e) {
    setPodcast({ generating: false, error: message(e, 'Failed to generate the script.') });
  }
}

const scriptMarkdown = (r: PodcastResult) =>
  r.segments.map((s) => `## ${s.name}\n\n${s.script}`).join('\n\n') + (r.show_notes ? `\n\n## Show notes\n\n${r.show_notes}` : '');

/** Saves the script, plus the audio if it has been made. Safe to repeat. */
export async function savePodcast(site: string) {
  const r = podcast.result;
  if (!r || podcast.save !== 'unsaved') return;
  setPodcast({ save: 'saving', error: '' });
  const audio = podcast.audio;
  try {
    let id = podcast.savedId;
    if (!id) {
      const content = scriptMarkdown(r);
      ({ post_id: id } = await saveCmsPost({
        title: r.episode_title,
        content,
        excerpt: r.episode_description,
        tags: r.seo_keywords,
        website_name: site,
        word_count: countWords(content),
        content_type: 'podcast',
      }));
      setPodcast({ savedId: id });
    }
    if (audio) await uploadPodcastAudio(id, audio);
    // Audio finished while the script was being saved: it still needs saving.
    setPodcast({ save: podcast.audio === audio ? 'saved' : 'unsaved' });
  } catch (e) {
    setPodcast({ save: 'unsaved', error: message(e, 'Failed to save to your library.') });
  }
  void refreshLibrary();
}

export async function makeAudio(site: string) {
  const r = podcast.result;
  if (!r || podcast.audioLoading) return;
  setPodcast({ audioLoading: true, error: '' });
  try {
    const d = await generateAudio(r.segments.map((s) => s.script).join('\n\n'), podcast.voice);
    const bytes = Uint8Array.from(atob(d.audio), (c) => c.charCodeAt(0));
    const audio = new Blob([bytes], { type: d.format === 'mp3' ? 'audio/mpeg' : 'audio/wav' });
    if (podcast.result !== r) return; // a new episode was started meanwhile
    if (podcast.audioUrl) URL.revokeObjectURL(podcast.audioUrl);
    const wasSaved = podcast.save === 'saved';
    setPodcast({ audio, audioUrl: URL.createObjectURL(audio), save: podcast.save === 'saving' ? 'saving' : 'unsaved' });
    if (wasSaved) await savePodcast(site); // already in the library, so keep it complete
  } catch (e) {
    setPodcast({ error: message(e, 'Failed to generate audio.') });
  } finally {
    setPodcast({ audioLoading: false });
  }
}

