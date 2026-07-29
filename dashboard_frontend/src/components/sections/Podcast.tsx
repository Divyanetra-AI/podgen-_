import React, { useState } from 'react';
import { Sparkles, Volume2, Download } from 'lucide-react';
import { Card, CardHeader, Button, Field, Input, Select, PageHeader, ErrorBanner } from '../ui';
import { generatePodcast, generateAudio } from '../../api';
import type { BusinessProfile, PodcastResult } from '../../types';

const DURATIONS = [
  { label: 'Quick · 5 min', value: 5 },
  { label: 'Standard · 10 min', value: 10 },
  { label: 'Deep dive · 20 min', value: 20 },
  { label: 'Long-form · 30 min', value: 30 },
];

const VOICES = [
  { value: 'Kore', label: 'Kore — Firm' },
  { value: 'Puck', label: 'Puck — Upbeat' },
  { value: 'Charon', label: 'Charon — Clear' },
  { value: 'Aoede', label: 'Aoede — Natural ✦' },
  { value: 'Zephyr', label: 'Zephyr — Warm' },
  { value: 'Orus', label: 'Orus — Deep' },
  { value: 'Fenrir', label: 'Fenrir — Dynamic' },
  { value: 'Leda', label: 'Leda — Friendly' },
];

export const Podcast: React.FC<{ profile: BusinessProfile }> = ({ profile }) => {
  const [topic, setTopic] = useState('');
  // Matches the automated pipeline's 5-minute default — TTS is billed per
  // second of audio, so this is the field that most moves cost per episode.
  const [duration, setDuration] = useState(5);
  const [voice, setVoice] = useState('Aoede');
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState<PodcastResult | null>(null);
  const [audioLoading, setAudioLoading] = useState(false);
  const [audioUrl, setAudioUrl] = useState<string | null>(null);

  const handleGenerate = async () => {
    if (!topic.trim()) {
      setError('Enter an episode topic first.');
      return;
    }
    setError('');
    setGenerating(true);
    setResult(null);
    setAudioUrl(null);
    try {
      const d = await generatePodcast({
        website_name: profile.business_name || profile.website_url || '',
        topic,
        duration_minutes: duration,
      });
      setResult(d);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to generate podcast script.');
    } finally {
      setGenerating(false);
    }
  };

  const handleGenerateAudio = async () => {
    if (!result) return;
    setAudioLoading(true);
    setError('');
    try {
      const fullScript = result.segments.map((s) => s.script).join('\n\n');
      const d = await generateAudio(fullScript, voice);
      const blob = await (await fetch(`data:audio/${d.format};base64,${d.audio}`)).blob();
      setAudioUrl(URL.createObjectURL(blob));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to generate audio.');
    } finally {
      setAudioLoading(false);
    }
  };

  return (
    <div>
      <PageHeader title="Podcast" sub="Turn a topic into a scripted, studio-quality episode." />

      <Card className="mb-6">
        <CardHeader title="Podcast settings" />
        <div className="p-6 space-y-4">
          <Field label="Episode topic *">
            <Input
              value={topic}
              onChange={(e) => setTopic(e.target.value)}
              placeholder="e.g. How AI is reshaping content creation"
            />
          </Field>
          <div className="grid grid-cols-2 gap-4">
            <Field label="Episode length">
              <Select value={duration} onChange={(e) => setDuration(Number(e.target.value))}>
                {DURATIONS.map((d) => (
                  <option key={d.value} value={d.value}>
                    {d.label}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="AI voice" hint="Neural TTS — real human-like voice synthesis.">
              <Select value={voice} onChange={(e) => setVoice(e.target.value)}>
                {VOICES.map((v) => (
                  <option key={v.value} value={v.value}>
                    {v.label}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          {error && <ErrorBanner message={error} />}
          <Button className="w-full" onClick={handleGenerate} loading={generating}>
            <Sparkles className="w-4 h-4" /> Generate Podcast Script
          </Button>
        </div>
      </Card>

      {result && (
        <Card>
          <CardHeader title={result.episode_title} sub={result.duration_estimate} />
          <div className="p-6 space-y-5">
            <p className="text-sm text-slate-600">{result.episode_description}</p>

            <div className="space-y-3">
              {result.segments.map((seg, i) => (
                <div key={i} className="rounded-xl border border-slate-200 p-4">
                  <div className="flex items-center justify-between mb-1.5">
                    <span className="text-sm font-bold text-slate-900">{seg.name}</span>
                    <span className="text-xs text-slate-400">
                      {seg.duration} · {seg.tone}
                    </span>
                  </div>
                  <p className="text-sm text-slate-600 whitespace-pre-wrap">{seg.script}</p>
                </div>
              ))}
            </div>

            <div className="border-t border-slate-100 pt-5">
              <Button onClick={handleGenerateAudio} loading={audioLoading} variant="secondary">
                <Volume2 className="w-4 h-4" /> Generate Real Audio
              </Button>
              {audioUrl && (
                <div className="mt-4 flex items-center gap-3">
                  <audio controls src={audioUrl} className="flex-1" />
                  <a
                    href={audioUrl}
                    download={`${result.episode_title}.wav`}
                    className="p-2.5 rounded-xl border border-slate-200 text-slate-500 hover:text-emerald-700 hover:border-emerald-300"
                  >
                    <Download className="w-4 h-4" />
                  </a>
                </div>
              )}
            </div>
          </div>
        </Card>
      )}
    </div>
  );
};
