import React from 'react';
import { Download, Sparkles, Volume2 } from 'lucide-react';
import { SaveBar } from '../SaveBar';
import { Button, Card, CardHeader, ErrorBanner, Field, Input, PageHeader, Select } from '../ui';
import { makeAudio, savePodcast, setPodcast, usePodcastJob, writePodcast } from '../../lib/studio';
import type { BusinessProfile } from '../../types';

const DURATIONS = [
  { label: 'Quick, 5 minutes', value: 5 },
  { label: 'Standard, 10 minutes', value: 10 },
  { label: 'Deep dive, 20 minutes', value: 20 },
  { label: 'Long-form, 30 minutes', value: 30 },
];

const VOICES = [
  { value: 'Aoede', label: 'Aoede, natural' },
  { value: 'Kore', label: 'Kore, firm' },
  { value: 'Puck', label: 'Puck, upbeat' },
  { value: 'Charon', label: 'Charon, clear' },
  { value: 'Zephyr', label: 'Zephyr, warm' },
  { value: 'Orus', label: 'Orus, deep' },
  { value: 'Fenrir', label: 'Fenrir, dynamic' },
  { value: 'Leda', label: 'Leda, friendly' },
];

export const Podcast: React.FC<{ profile: BusinessProfile; onNavigate: (id: string) => void }> = ({
  profile,
  onNavigate,
}) => {
  const job = usePodcastJob();
  const { result } = job;
  const site = profile.business_name || profile.website_url || window.S?.site || '';

  return (
    <div>
      <PageHeader title="Podcast" sub="Turn a topic into a scripted episode, then into real audio." />

      <Card>
        <CardHeader title="Your episode" />
        <form
          className="p-5 sm:p-6 space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            void writePodcast(site);
          }}
        >
          <Field label="Episode topic">
            <Input
              value={job.topic}
              onChange={(e) => setPodcast({ topic: e.target.value })}
              placeholder="e.g. What AI really changes for small clinics"
            />
          </Field>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Field label="Episode length">
              <Select value={job.duration} onChange={(e) => setPodcast({ duration: Number(e.target.value) })}>
                {DURATIONS.map((d) => (
                  <option key={d.value} value={d.value}>
                    {d.label}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Voice">
              <Select value={job.voice} onChange={(e) => setPodcast({ voice: e.target.value })}>
                {VOICES.map((v) => (
                  <option key={v.value} value={v.value}>
                    {v.label}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          {job.error && <ErrorBanner message={job.error} />}
          <Button type="submit" className="w-full" loading={job.generating} disabled={job.audioLoading}>
            {!job.generating && <Sparkles className="w-4 h-4" />}
            {job.generating ? 'Writing your script' : result ? 'Write a new script' : 'Write script'}
          </Button>
        </form>
      </Card>

      {result && (
        <Card className="mt-6">
          <CardHeader title={result.episode_title} sub={result.duration_estimate} />
          <div className="p-5 sm:p-6 space-y-6">
            <p className="text-sm text-slate-600">{result.episode_description}</p>

            <div className="rounded-xl bg-slate-50 border border-slate-200 p-4">
              {job.audioUrl ? (
                <div className="flex items-center gap-3">
                  <audio controls src={job.audioUrl} className="flex-1 min-w-0" />
                  <a
                    href={job.audioUrl}
                    download={`${result.episode_title.replace(/[\\/:*?"<>|]/g, '')}.${job.audio?.type === 'audio/mpeg' ? 'mp3' : 'wav'}`}
                    aria-label="Download audio"
                    className="p-2.5 rounded-xl border border-slate-200 bg-white text-slate-600 hover:text-emerald-700 hover:border-emerald-300"
                  >
                    <Download className="w-4 h-4" />
                  </a>
                </div>
              ) : (
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <p className="text-sm text-slate-600">
                    {job.audioLoading
                      ? 'Recording your episode. Longer episodes take a few minutes.'
                      : 'Happy with the script? Turn it into audio.'}
                  </p>
                  <Button variant="secondary" onClick={() => void makeAudio(site)} loading={job.audioLoading}>
                    {!job.audioLoading && <Volume2 className="w-4 h-4" />} Create audio
                  </Button>
                </div>
              )}
            </div>

            <div className="divide-y divide-slate-100">
              {result.segments.map((seg, i) => (
                <div key={i} className="py-5 first:pt-0 last:pb-0">
                  <div className="flex flex-wrap items-baseline justify-between gap-x-4 mb-1.5">
                    <h3 className="text-sm font-bold text-slate-900">{seg.name}</h3>
                    <span className="text-xs text-slate-500">
                      {seg.duration}, {seg.tone}
                    </span>
                  </div>
                  <p className="max-w-[70ch] text-sm leading-relaxed text-slate-600 whitespace-pre-wrap">{seg.script}</p>
                </div>
              ))}
            </div>
          </div>
        </Card>
      )}

      {(job.generating || result) && (
        <SaveBar
          writing={job.generating}
          startedAt={job.startedAt}
          writingLabel="Writing your script"
          readyLabel={job.audioUrl ? 'Your episode is ready, with audio' : 'Your script is ready'}
          saveWhenReady={job.saveWhenReady}
          onSaveWhenReady={(saveWhenReady) => setPodcast({ saveWhenReady })}
          save={job.save}
          onSave={() => void savePodcast(site)}
          onOpenLibrary={() => onNavigate('library')}
        />
      )}
    </div>
  );
};
