import React, { useEffect, useState } from 'react';
import { ArrowRight, Check, Loader2, Save } from 'lucide-react';
import { Button } from './ui';

/**
 * Stays at the bottom of the Blog and Podcast pages from the moment writing
 * starts, so saving is always one click away: ask for it while it's still
 * being written, or press it once it's done.
 */
export const SaveBar: React.FC<{
  writing: boolean;
  startedAt: number;
  writingLabel: string;
  readyLabel: string;
  saveWhenReady: boolean;
  onSaveWhenReady: (on: boolean) => void;
  save: 'unsaved' | 'saving' | 'saved';
  onSave: () => void;
  onOpenLibrary: () => void;
}> = ({ writing, startedAt, writingLabel, readyLabel, saveWhenReady, onSaveWhenReady, save, onSave, onOpenLibrary }) => {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!writing) return;
    setNow(Date.now());
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [writing]);
  const seconds = Math.max(0, Math.floor((now - startedAt) / 1000));

  return (
    <div className="sticky bottom-3 z-20 mt-6 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white px-4 sm:px-5 py-3 shadow-lg">
      <div className="flex min-w-0 items-center gap-2.5 text-sm font-semibold text-slate-800">
        {writing ? (
          <>
            <Loader2 className="w-4 h-4 shrink-0 animate-spin text-emerald-600" />
            <span>
              {writingLabel}{' '}
              <span className="font-medium text-slate-500 tabular-nums">
                {Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, '0')}
              </span>
            </span>
          </>
        ) : save === 'saved' ? (
          <>
            <Check className="w-4 h-4 shrink-0 text-emerald-600" /> Saved to your library as a draft
          </>
        ) : (
          <span className="truncate">{readyLabel}</span>
        )}
      </div>
      {writing ? (
        <Button variant={saveWhenReady ? 'secondary' : 'primary'} onClick={() => onSaveWhenReady(!saveWhenReady)} aria-pressed={saveWhenReady}>
          {saveWhenReady ? <Check className="w-4 h-4 text-emerald-600" /> : <Save className="w-4 h-4" />}
          {saveWhenReady ? 'Will save when ready' : 'Save when ready'}
        </Button>
      ) : save === 'saved' ? (
        <Button variant="secondary" onClick={onOpenLibrary}>
          Open library <ArrowRight className="w-4 h-4" />
        </Button>
      ) : (
        <Button onClick={onSave} loading={save === 'saving'}>
          {save !== 'saving' && <Save className="w-4 h-4" />} Save to library
        </Button>
      )}
    </div>
  );
};
