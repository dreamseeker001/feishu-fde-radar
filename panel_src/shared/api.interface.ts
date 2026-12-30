export const RADAR_KINDS = ['project', 'official'] as const;
export type RadarKind = (typeof RADAR_KINDS)[number];
export const isRadarKind = (value: string): value is RadarKind =>
  RADAR_KINDS.some(kind => kind === value);
export const RADAR_LABELS: Record<RadarKind, string> = {project: '项目', official: '官方'};

export interface RadarItem {
  key: string;
  title: string;
  kind: RadarKind;
  place: string;
  reward: string;
  reason: string;
  caution: string;
  eligible: boolean;
  new: boolean;
  stars: number;
  sent: boolean;
  pending: boolean;
  url: string;
  deadline: string;
  published?: string;
  source?: string;
  category?: string;
  industry?: string;
  clarity?: string;
  scale?: string;
  gate?: string;
  start?: string;
  delivery?: string;
  registration?: string;
  slots?: string;
  summary?: string;
}

export interface RadarRun {
  run: number;
  time: string;
  newCount: number;
  merged: number;
  matchCount: number;
  status: string;
  note: string;
}

export interface RadarSettings {
  threshold: number;
  paused: boolean;
  version: number;
}

export interface RadarSnapshot extends RadarSettings {
  appliedVersion: number;
  run: number;
  status: string;
  items: RadarItem[];
  runs: RadarRun[];
  baseUrl: string;
}
