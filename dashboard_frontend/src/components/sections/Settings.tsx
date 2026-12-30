import React, { useRef, useState } from 'react';
import { Save, Check, Plus, X } from 'lucide-react';
import { Card, CardHeader, Button, Field, Input, Textarea, ErrorBanner, PageHeader, Badge, toast } from '../ui';
import { patchBusinessProfile, setPlan } from '../../api';
import { PLANS, type PaidPlan } from '../../lib/profile';
import type { BusinessProfile } from '../../types';

export const Settings: React.FC<{
  profile: BusinessProfile;
  onProfile: (fields: Partial<BusinessProfile>) => void;
}> = ({ profile, onProfile }) => {
  const [contactName, setContactName] = useState(profile.contact_name || '');
  const [businessName, setBusinessName] = useState(profile.business_name || '');
  const [websiteUrl, setWebsiteUrl] = useState(profile.website_url || '');
  const [niche, setNiche] = useState(profile.niche_summary || '');
  const [serviceArea, setServiceArea] = useState(profile.service_area || '');
  const [customTopics, setCustomTopics] = useState<string[]>(profile.custom_topics || []);
  const [newTopic, setNewTopic] = useState('');
  const [savingProfile, setSavingProfile] = useState(false);
  const [profileSaved, setProfileSaved] = useState(false);
  // The plan the server last confirmed, and the newest click. Clicks show at
  // once; only the latest one may settle what is on screen.
  const confirmedPlan = useRef(profile.plan);
  const latestPick = useRef(0);
  const planQueue = useRef<Promise<unknown>>(Promise.resolve());
  const [error, setError] = useState('');

  const saveProfile = async () => {
    setSavingProfile(true);
    setError('');
    setProfileSaved(false);
    try {
      const { profile: saved } = await patchBusinessProfile({
        contact_name: contactName,
        business_name: businessName,
        website_url: websiteUrl,
        niche_summary: niche,
        service_area: serviceArea,
        custom_topics: customTopics,
      });
      onProfile(saved);
      setProfileSaved(true);
      setTimeout(() => setProfileSaved(false), 2500);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to save profile.');
    } finally {
      setSavingProfile(false);
    }
  };

  const addTopic = () => {
    const t = newTopic.trim();
    if (!t) return;
    if (customTopics.some((existing) => existing.toLowerCase() === t.toLowerCase())) {
      setNewTopic('');
      return;
    }
    setCustomTopics([...customTopics, t]);
    setNewTopic('');
  };

  const removeTopic = (topic: string) => {
    setCustomTopics(customTopics.filter((t) => t !== topic));
  };

  const handlePlanChange = (plan: PaidPlan) => {
    if (plan === profile.plan) return;
    const pick = ++latestPick.current;
    setError('');
    onProfile({ plan, cadence: PLANS.find((p) => p.id === plan)!.cadence });
    // One at a time, in click order, so the last click is what gets stored.
    planQueue.current = planQueue.current.then(async () => {
      if (pick !== latestPick.current) return; // a newer click replaced this one
      try {
        const saved = await setPlan(plan);
        confirmedPlan.current = saved.plan;
        if (pick === latestPick.current) toast('Plan updated');
      } catch (e) {
        if (pick !== latestPick.current) return;
        const back = confirmedPlan.current;
        onProfile({ plan: back, cadence: PLANS.find((p) => p.id === back)?.cadence ?? '' });
        setError(e instanceof Error ? e.message : 'Failed to change plan.');
      }
    });
  };

  return (
    <div>
      <PageHeader title="Settings" sub="Your business profile and plan." />
      {error && (
        <div className="mb-5">
          <ErrorBanner message={error} />
        </div>
      )}

      <Card className="mb-5">
        <CardHeader title="Business profile" />
        <div className="p-5 sm:p-6 space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Field label="Your name">
              <Input value={contactName} onChange={(e) => setContactName(e.target.value)} />
            </Field>
            <Field label="Business name">
              <Input value={businessName} onChange={(e) => setBusinessName(e.target.value)} />
            </Field>
          </div>
          <Field label="Website">
            <Input value={websiteUrl} onChange={(e) => setWebsiteUrl(e.target.value)} />
          </Field>
          <Field label="What your business does">
            <Textarea rows={3} value={niche} onChange={(e) => setNiche(e.target.value)} />
          </Field>
          <Field
            label="Service area"
            hint="The area or city you serve. We use it in your Google Business posts."
          >
            <Input
              value={serviceArea}
              onChange={(e) => setServiceArea(e.target.value)}
              placeholder="e.g. Koramangala, Bengaluru"
            />
          </Field>
          <Field
            label="Content topics"
            hint="Subjects you always want covered, on top of what we work out from your description above."
          >
            <div className="flex gap-2">
              <Input
                value={newTopic}
                onChange={(e) => setNewTopic(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    addTopic();
                  }
                }}
                placeholder="e.g. AI Agentics"
                className="flex-1"
              />
              <Button variant="secondary" onClick={addTopic} disabled={!newTopic.trim()}>
                <Plus className="w-4 h-4" /> Add
              </Button>
            </div>
            {customTopics.length > 0 && (
              <div className="flex flex-wrap gap-2 mt-3">
                {customTopics.map((topic) => (
                  <Badge key={topic}>
                    {topic}
                    <button
                      type="button"
                      onClick={() => removeTopic(topic)}
                      className="ml-0.5 hover:text-slate-900"
                      aria-label={`Remove ${topic}`}
                    >
                      <X className="w-3 h-3" />
                    </button>
                  </Badge>
                ))}
              </div>
            )}
          </Field>
          <Button onClick={saveProfile} loading={savingProfile}>
            {profileSaved ? <Check className="w-4 h-4" /> : <Save className="w-4 h-4" />}
            {profileSaved ? 'Saved' : 'Save profile'}
          </Button>
        </div>
      </Card>

      <Card>
        <CardHeader title="Plan" sub="How often new content is prepared for you. Changes apply straight away." />
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 p-5 sm:p-6" role="radiogroup" aria-label="Plan">
          {PLANS.map((p) => {
            const current = profile.plan === p.id;
            return (
              <button
                key={p.id}
                role="radio"
                aria-checked={current}
                onClick={() => handlePlanChange(p.id)}
                className={`flex items-start justify-between gap-3 rounded-2xl border p-4 text-left transition-colors cursor-pointer ${
                  current ? 'border-emerald-600 bg-emerald-50 ring-1 ring-emerald-600' : 'border-slate-200 hover:border-slate-300'
                }`}
              >
                <span>
                  <span className="block font-bold text-slate-900">{p.label}</span>
                  <span className="block text-sm text-slate-600 mt-0.5">{p.rhythm}</span>
                </span>
                <span
                  className={`mt-0.5 grid place-items-center w-5 h-5 rounded-full border shrink-0 ${
                    current ? 'border-emerald-600 bg-emerald-600 text-white' : 'border-slate-300'
                  }`}
                >
                  {current && <Check className="w-3 h-3" strokeWidth={3} />}
                </span>
              </button>
            );
          })}
        </div>
      </Card>
    </div>
  );
};
