import React, { useEffect, useRef, useState } from 'react';
import { Check, Loader2, PlayCircle, StopCircle, Save, RotateCcw } from 'lucide-react';
import { Card, CardHeader, Button, Field, Input, Select, ErrorBanner, PageHeader, Badge } from '../ui';
import { patchBusinessProfile, startWorkflow, getWorkflow, abandonWorkflow, ApiError } from '../../api';
import type { BusinessProfile, Workflow } from '../../types';

const TIMEZONES = [
  'Asia/Kolkata',
  'Asia/Dubai',
  'Asia/Singapore',
  'Asia/Tokyo',
  'Europe/London',
  'Europe/Berlin',
  'America/New_York',
  'America/Los_Angeles',
  'Australia/Sydney',
  'UTC',
];
const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const HOURS = Array.from({ length: 24 }, (_, h) => h);

// 'daily' is a legacy value kept for existing profiles created before the
// 3_days/weekdays cadences existed — still shown correctly, just no longer
// assigned to new plans.
const CADENCE_LABELS: Record<string, string> = {
  weekly: 'Weekly cadence',
  '3_days': 'Every-3-days cadence',
  weekdays: 'Weekday cadence',
  daily: 'Daily cadence',
};

const STEPS = ['URL Analysed', 'Topics Sent', 'Blog Generated', 'Decision'];

function stepIndex(status: Workflow['status']): number {
  switch (status) {
    case 'submitted':
    case 'researching_topics':
      return 0;
    case 'waiting_selection':
      return 1;
    case 'generating':
      return 2;
    case 'preview_sent':
    case 'waiting_approval':
      return 3;
    case 'approved':
    case 'rejected':
    case 'error':
      return 4;
    default:
      return 0;
  }
}

export const WhatsAppFlow: React.FC<{
  profile: BusinessProfile;
  onProfileChange: () => Promise<void>;
  isAdmin?: boolean;
}> = ({ profile, onProfileChange, isAdmin = false }) => {
  const [phone, setPhone] = useState(profile.whatsapp_phone || '');
  const [timezone, setTimezone] = useState(profile.timezone || 'Asia/Kolkata');
  const [hour, setHour] = useState(profile.run_hour_local ?? 8);
  // -1 means "publish immediately on approval" (legacy/default behavior,
  // no separate time set) — matches the -1-clears-it sentinel the PATCH
  // endpoint expects, so this state doubles directly as the request value.
  const [publishHour, setPublishHour] = useState(profile.publish_hour_local ?? -1);
  const [weekday, setWeekday] = useState(profile.anchor_weekday ?? 0);
  const [savingSchedule, setSavingSchedule] = useState(false);
  const [scheduleSaved, setScheduleSaved] = useState(false);
  const [error, setError] = useState('');

  // Admins run one-off demos for whichever client they're presenting to, on
  // that client's own number — a fresh value every run, never the admin's
  // own saved schedule number, so it's kept fully separate from `phone`.
  const [demoPhone, setDemoPhone] = useState('');
  const activePhone = isAdmin ? demoPhone : phone;

  const [url, setUrl] = useState('');
  const [starting, setStarting] = useState(false);
  const [workflow, setWorkflow] = useState<Workflow | null>(null);
  const pollRef = useRef<number | null>(null);

  // Set when a start attempt hits the "already has an active pipeline" 409 —
  // happens whenever a prior run is stuck on this number from an earlier
  // session/tab, so `workflow` here is still null and the normal Abandon
  // button (which only shows once `workflow` is populated) never appears.
  const [conflict, setConflict] = useState(false);
  const [discarding, setDiscarding] = useState(false);

  useEffect(
    () => () => {
      if (pollRef.current) window.clearInterval(pollRef.current);
    },
    []
  );

  const saveSchedule = async () => {
    setSavingSchedule(true);
    setError('');
    setScheduleSaved(false);
    try {
      await patchBusinessProfile({
        whatsapp_phone: phone,
        timezone,
        run_hour_local: hour,
        publish_hour_local: publishHour,
        anchor_weekday: weekday,
      });
      await onProfileChange();
      setScheduleSaved(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to save.');
    } finally {
      setSavingSchedule(false);
    }
  };

  const pollWorkflow = (id: string) => {
    if (pollRef.current) window.clearInterval(pollRef.current);
    pollRef.current = window.setInterval(async () => {
      try {
        const wf = await getWorkflow(id);
        setWorkflow(wf);
        if (['approved', 'rejected', 'error'].includes(wf.status) && pollRef.current) {
          window.clearInterval(pollRef.current);
        }
      } catch {
        if (pollRef.current) window.clearInterval(pollRef.current);
      }
    }, 4000);
  };

  const handleStart = async () => {
    if (isAdmin && !demoPhone.trim()) {
      setError("Enter the client's WhatsApp number to demo.");
      return;
    }
    if (!url.trim()) {
      setError('Enter a page URL to analyse.');
      return;
    }
    setError('');
    setConflict(false);
    setStarting(true);
    try {
      const d = await startWorkflow({ url, user_phone: activePhone, is_demo: isAdmin });
      const wf = await getWorkflow(d.workflow_id);
      setWorkflow(wf);
      pollWorkflow(d.workflow_id);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to start pipeline.');
      setConflict(e instanceof ApiError && e.status === 409);
    } finally {
      setStarting(false);
    }
  };

  const handleAbandon = async () => {
    if (pollRef.current) window.clearInterval(pollRef.current);
    try {
      await abandonWorkflow(activePhone);
    } catch {
      /* ignore */
    }
    setWorkflow(null);
  };

  const handleDiscardAndRetry = async () => {
    setDiscarding(true);
    setError('');
    try {
      await abandonWorkflow(activePhone);
      setConflict(false);
      await handleStart();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to discard the stuck pipeline.');
    } finally {
      setDiscarding(false);
    }
  };

  const active = stepIndex(workflow?.status ?? 'submitted');

  return (
    <div>
      <PageHeader
        title="WhatsApp Flow"
        sub={
          isAdmin
            ? 'Run a live demo of the pipeline on any client’s own WhatsApp number.'
            : 'How and when NetraSocial reaches you over WhatsApp.'
        }
      />
      {error && (
        <div className="mb-5 space-y-3">
          <ErrorBanner message={error} />
          {conflict && (
            <Button variant="danger" onClick={handleDiscardAndRetry} loading={discarding}>
              <RotateCcw className="w-4 h-4" /> Discard stuck pipeline & retry
            </Button>
          )}
        </div>
      )}

      {!isAdmin && (
        <Card className="mb-5">
          <CardHeader title="WhatsApp number & schedule" />
          <div className="p-6 space-y-4">
            <Field label="WhatsApp number" hint="This is where topic previews and approvals arrive.">
              <Input
                value={phone}
                onChange={(e) => {
                  setPhone(e.target.value);
                  setConflict(false);
                }}
                placeholder="+91XXXXXXXXXX"
              />
            </Field>
            <div className="grid grid-cols-2 gap-4">
              <Field label="Topics time" hint="When topic options are texted to you.">
                <Select value={hour} onChange={(e) => setHour(Number(e.target.value))}>
                  {HOURS.map((h) => (
                    <option key={h} value={h}>
                      {h === 0 ? '12 AM' : h < 12 ? `${h} AM` : h === 12 ? '12 PM' : `${h - 12} PM`}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="Publish time" hint="When approved content goes live. Separate from the topics time above.">
                <Select value={publishHour} onChange={(e) => setPublishHour(Number(e.target.value))}>
                  <option value={-1}>Immediately after approval</option>
                  {HOURS.map((h) => (
                    <option key={h} value={h}>
                      {h === 0 ? '12 AM' : h < 12 ? `${h} AM` : h === 12 ? '12 PM' : `${h - 12} PM`}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="Timezone">
                <Select value={timezone} onChange={(e) => setTimezone(e.target.value)}>
                  {TIMEZONES.map((tz) => (
                    <option key={tz} value={tz}>
                      {tz}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="Weekly anchor day" hint={profile.cadence === 'weekly' ? undefined : 'Not used on this cadence'}>
                <Select
                  value={weekday}
                  onChange={(e) => setWeekday(Number(e.target.value))}
                  disabled={profile.cadence !== 'weekly'}
                >
                  {WEEKDAYS.map((d, i) => (
                    <option key={d} value={i}>
                      {d}
                    </option>
                  ))}
                </Select>
              </Field>
            </div>
            <div className="flex items-center gap-3">
              <Badge>{CADENCE_LABELS[profile.cadence] ?? 'Weekly cadence'} (from your plan)</Badge>
            </div>
            <Button onClick={saveSchedule} loading={savingSchedule}>
              {scheduleSaved ? <Check className="w-4 h-4" /> : <Save className="w-4 h-4" />}
              {scheduleSaved ? 'Saved' : 'Save schedule'}
            </Button>
          </div>
        </Card>
      )}

      <Card>
        <CardHeader
          title="Run the pipeline now"
          sub={
            isAdmin
              ? "Enter the client's number, analyse a URL, and the demo runs on their own WhatsApp."
              : 'Analyse a URL, select a topic via WhatsApp, and approve the generated blog.'
          }
        />
        <div className="p-6 space-y-5">
          {isAdmin && (
            <Field label="Client WhatsApp number" hint="The demo's topic previews and approvals arrive on this number.">
              <Input
                value={demoPhone}
                onChange={(e) => {
                  setDemoPhone(e.target.value);
                  setConflict(false);
                }}
                placeholder="+91XXXXXXXXXX"
                disabled={!!workflow && active < 4}
              />
            </Field>
          )}
          <div className="flex gap-3">
            <Input
              value={url}
              onChange={(e) => {
                setUrl(e.target.value);
                setConflict(false);
              }}
              placeholder="https://example.com/some-page"
              className="flex-1"
              disabled={!!workflow && active < 4}
            />
            {workflow && active < 4 ? (
              <Button variant="danger" onClick={handleAbandon}>
                <StopCircle className="w-4 h-4" /> Abandon
              </Button>
            ) : (
              <Button onClick={handleStart} loading={starting}>
                <PlayCircle className="w-4 h-4" /> Analyse & Start
              </Button>
            )}
          </div>

          {workflow && (
            <div>
              <div className="grid grid-cols-4 gap-2 mb-4">
                {STEPS.map((label, i) => (
                  <div
                    key={label}
                    className={`text-center py-2.5 rounded-xl text-xs font-bold border ${
                      i < active
                        ? 'bg-emerald-50 border-emerald-200 text-emerald-700'
                        : i === active
                        ? 'bg-emerald-600 border-emerald-600 text-white'
                        : 'bg-slate-50 border-slate-200 text-slate-400'
                    }`}
                  >
                    {i === active && workflow.status !== 'approved' && (
                      <Loader2 className="w-3 h-3 inline animate-spin mr-1" />
                    )}
                    {label}
                  </div>
                ))}
              </div>
              <div className="text-sm text-slate-600">
                <span className="font-semibold text-slate-800">{workflow.page_title || workflow.url}</span>
                {' · '}
                <Badge
                  color={
                    workflow.status === 'approved'
                      ? 'emerald'
                      : workflow.status === 'rejected' || workflow.status === 'error'
                      ? 'rose'
                      : 'amber'
                  }
                >
                  {workflow.status.replace('_', ' ')}
                </Badge>
              </div>
              {workflow.topics?.length > 0 && workflow.status === 'waiting_selection' && (
                <div className="mt-3 text-sm text-slate-500">
                  Topics were texted to {activePhone || (isAdmin ? "the client's number" : 'your WhatsApp number')} — reply with a number to pick one.
                </div>
              )}
            </div>
          )}
        </div>
      </Card>
    </div>
  );
};
