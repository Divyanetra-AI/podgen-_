export interface MatrixRow {
  id: string;
  metric: string;
  humanTeam: { text: string; status: 'good' | 'bad' | 'medium' };
  genericAi: { text: string; status: 'good' | 'bad' | 'medium' };
  podgen: { text: string; status: 'good' | 'bad' | 'medium' };
}

export interface VoiceOption {
  id: string;
  name: string;
  description: string;
  avatar: string;
  frequency: number;
  pitch: number;
  gender: string;
}

export interface WhatsappMessage {
  id: string;
  sender: 'ai' | 'user';
  text: string;
  time: string;
  mediaType?: 'text' | 'draft_preview' | 'audio' | 'campaign' | 'status';
  meta?: {
    seoScore?: number;
    wordCount?: number;
    channels?: string[];
    audioDuration?: string;
    adBudget?: string;
    title?: string;
  };
}

export interface ChannelPreview {
  id: string;
  name: string;
  icon: string;
  previewTitle: string;
  previewBody: string;
  badge: string;
}
