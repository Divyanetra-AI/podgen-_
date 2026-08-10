import React, { useState } from 'react';
import { Save, Check, KeyRound, Plus, X } from 'lucide-react';
import { Card, CardHeader, Button, Field, Input, Textarea, ErrorBanner, PageHeader, Badge } from '../ui';
import { patchBusinessProfile, saveSettings, setPlan } from '../../api';
import type { BusinessProfile } from '../../types';

const PLANS: Array<{ id: 'starter' | 'growth' | 'pro'; label: string; sub: string }> = [
  { id: 'starter', label: 'Starter', sub: 'Weekly cadence' },
  { id: 'growth', label: 'Growth', sub: 'Every-3-days cadence' },
  { id: 'pro', label: 'Pro', sub: 'Weekday cadence' },
];

export const Settings: React.FC<{ profile: BusinessProfile; onProfileChange: () => Promise<void> }> = ({
  profile,
  onProfileChange,
}) => {
  const [contactName, setContactName] = useState(profile.contact_name || '');
  const [businessName, setBusinessName] = useState(profile.business_name || '');
  const [websiteUrl, setWebsiteUrl] = useState(profile.website_url || '');
  const [niche, setNiche] = useState(profile.niche_summary || '');
  const [serviceArea, setServiceArea] = useState(profile.service_area || '');
  const [customTopics, setCustomTopics] = useState<string[]>(profile.custom_topics || []);
  const [newTopic, setNewTopic] = useState('');
  const [apiKey, setApiKey] = useState('');
  const [savingProfile, setSavingProfile] = useState(false);
  const [profileSaved, setProfileSaved] = useState(false);
  const [savingKey, setSavingKey] = useState(false);
  const [keySaved, setKeySaved] = useState(false);
  const [changingPlan, setChangingPlan] = useState<string | null>(null);
  const [error, setError] = useState('');

  const saveProfile = async () => {
    setSavingProfile(true);
    setError('');
    setProfileSaved(false);
    try {
      await patchBusinessProfile({
        contact_name: contactName,
        business_name: businessName,
        website_url: websiteUrl,
        niche_summary: niche,
        service_area: serviceArea,
        custom_topics: customTopics,
      });
      await onProfileChange();
      setProfileSaved(true);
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

  const saveKey = async () => {
    if (!apiKey.trim()) return;
    setSavingKey(true);
    setError('');
    setKeySaved(false);
    try {
      await saveSettings(businessName, apiKey);
      setApiKey('');
      setKeySaved(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to save API key.');
    } finally {
      setSavingKey(false);
    }
  };

  const handlePlanChange = async (plan: 'starter' | 'growth' | 'pro') => {
    setChangingPlan(plan);
    setError('');
    try {
      await setPlan(plan);
      await onProfileChange();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to change plan.');
    } finally {
      setChangingPlan(null);
    }
  };

  return (
    <div>
      <PageHeader title="Settings" sub="Your business profile, API key, and plan." />
      {error && (
        <div className="mb-5">
          <ErrorBanner message={error} />
        </div>
      )}

      <Card className="mb-5">
        <CardHeader title="Business profile" />
        <div className="p-6 space-y-4">
          <div className="grid grid-cols-2 gap-4">
            <Field label="Your name">
              <Input value={contactName} onChange={(e) => setContactName(e.target.value)} />
            </Field>
            <Field label="Business name">
              <Input value={businessName} onChange={(e) => setBusinessName(e.target.value)} />
            </Field>
          </div>
          <Field label="Company domain / website">
            <Input value={websiteUrl} onChange={(e) => setWebsiteUrl(e.target.value)} />
          </Field>
          <Field label="Niche / positioning summary">
            <Textarea rows={3} value={niche} onChange={(e) => setNiche(e.target.value)} />
          </Field>
          <Field
            label="Service area"
            hint="Neighborhood, city, or region you serve — grounds your Google Business Profile posts for local search."
          >
            <Input
              value={serviceArea}
              onChange={(e) => setServiceArea(e.target.value)}
              placeholder="e.g. Koramangala, Bengaluru"
            />
          </Field>
          <Field
            label="Content topics"
            hint="Specific topics your content should cover — e.g. AI Agentics, LLMs, Software Development. These are required coverage alongside your auto-detected niche above, not a replacement for it — the niche summary is inferred from your website, this is what you tell it directly."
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

      <Card className="mb-5">
        <CardHeader title="AI API key" sub="Session-only — never stored to disk." />
        <div className="p-6 space-y-4">
          <Field label="AI API key" hint="Leave blank to keep using your current key.">
            <Input type="password" value={apiKey} onChange={(e) => setApiKey(e.target.value)} placeholder="Paste your API key" />
          </Field>
          <Button onClick={saveKey} loading={savingKey} disabled={!apiKey.trim()}>
            {keySaved ? <Check className="w-4 h-4" /> : <KeyRound className="w-4 h-4" />}
            {keySaved ? 'Updated' : 'Update key'}
          </Button>
        </div>
      </Card>

      <Card>
        <CardHeader title="Plan & billing" />
        <div className="p-6">
          <div className="grid grid-cols-3 gap-3">
            {PLANS.map((p) => {
              const isCurrent = profile.plan === p.id;
              return (
                <button
                  key={p.id}
                  onClick={() => handlePlanChange(p.id)}
                  disabled={changingPlan !== null}
                  className={`text-left p-4 rounded-2xl border transition-colors cursor-pointer disabled:cursor-not-allowed ${
                    isCurrent ? 'border-emerald-500 bg-emerald-50' : 'border-slate-200 hover:border-slate-300'
                  }`}
                >
                  <div className="flex items-center gap-2 mb-1">
                    <span className="font-bold text-slate-900">{p.label}</span>
                    {isCurrent && <Badge color="emerald">Current</Badge>}
                  </div>
                  <div className="text-xs text-slate-500">{p.sub}</div>
                </button>
              );
            })}
          </div>
          <p className="text-xs text-slate-400 mt-4">
            Plan changes take effect immediately; a new plan may require admin re-approval.
          </p>
        </div>
      </Card>
    </div>
  );
};
