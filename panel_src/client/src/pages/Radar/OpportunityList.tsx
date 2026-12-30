import React, { useState } from 'react';
import { ChevronRight, Folder, Funnel, Star, Trophy } from 'lucide-react';
import { Button } from '@client/src/components/ui/button';
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from '@client/src/components/ui/select';
import { Skeleton } from '@client/src/components/ui/skeleton';
import { isRadarKind, RADAR_KINDS, RADAR_LABELS } from '@shared/api.interface';
import type { RadarItem, RadarKind, RadarSnapshot } from '@shared/api.interface';
import { byPriority, describe, LEVELS, statusFor } from './rules';

export const Stars: React.FC<{ value: number }> = ({ value }) => (
  <span className="radar-stars" role="img" aria-label={`${value} 星`}>
    {LEVELS.map((level: number) => (
      <Star key={level} aria-hidden="true" className={level <= value ? 'is-gold' : ''} />
    ))}
  </span>
);

type Filter = 'all' | 'new' | 'top';
interface OpportunityListProps {
  data: RadarSnapshot;
  demo: boolean;
  onSelect: (item: RadarItem) => void;
}

const FILTERS: { id: Filter; label: string }[] = [
  { id: 'all', label: '全部' },
  { id: 'new', label: '本轮新增' },
  { id: 'top', label: '4 星及以上' },
];

export const OpportunityList: React.FC<OpportunityListProps> = ({ data, demo, onSelect }) => {
  const [tab, setTab] = useState<Filter>('all');
  const [kind, setKind] = useState<RadarKind | 'all'>('all');
  const all: RadarItem[] = data.items.filter((x: RadarItem) => kind === 'all' || x.kind === kind);
  const groups: Record<Filter, RadarItem[]> = {
    all,
    new: all.filter((x: RadarItem) => x.new),
    top: all.filter((x: RadarItem) => x.stars >= 4),
  };
  const rows: RadarItem[] = groups[tab].sort(byPriority);
  const changeKind = (value: string) => {
    if (value === 'all' || isRadarKind(value)) setKind(value);
  };

  return (
    <section aria-label="机会列表">
      <div className="radar-tools">
        <div className="radar-tabs" role="group" aria-label="筛选机会">
          {FILTERS.map(({ id, label }: (typeof FILTERS)[number]) => (
            <button key={id} type="button" aria-pressed={tab === id} onClick={() => setTab(id)}>
              {label} {groups[id].length}
            </button>
          ))}
        </div>
        <Select value={kind} onValueChange={changeKind}>
          <SelectTrigger aria-label="机会类型" className="radar-kind">
            <Funnel aria-hidden="true" /><SelectValue />
          </SelectTrigger>
          <SelectContent align="end">
            <SelectItem value="all">全部类型</SelectItem>
            {RADAR_KINDS.map((id: RadarKind) => (
              <SelectItem key={id} value={id}>
                {id === 'project' ? '客户' + RADAR_LABELS[id] : RADAR_LABELS[id] + '任务'}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <div className="radar-list" aria-live="polite">
        {rows.map((item: RadarItem) => {
          const state: string = statusFor(item, data, demo);
          return (
            <button key={item.key} type="button" className="radar-row" onClick={() => onSelect(item)}
              aria-label={`${item.title} ${item.new ? '新增 ' : ''}${item.stars} 星 ${state}`}>
              <span className={`radar-category ${item.kind}`} aria-hidden="true">
                {item.kind === 'official' ? <Trophy /> : <Folder />}
              </span>
              <span className="radar-name">
                <span className="radar-title">
                  <span>{item.title}</span>
                  {item.new && <span className="radar-new">新增</span>}
                </span>
                <span className="radar-sub">{describe(item)}</span>
              </span>
              <Stars value={item.stars} />
              <span className="radar-state">{state}</span>
              <ChevronRight className="radar-chevron" aria-hidden="true" />
            </button>
          );
        })}
        {!rows.length && (
          <div className="grid justify-items-center gap-3 py-12 text-center text-sm text-slate-600">
            {data.items.length ? (
              <>
                <p>当前筛选下没有机会</p>
                <Button variant="outline" onClick={() => { setKind('all'); setTab('all'); }}>清除筛选</Button>
              </>
            ) : (
              <p>{data.run ? '本次清单为空，请查看运行记录。' : '完成首次检查后，机会会显示在这里。'}</p>
            )}
          </div>
        )}
      </div>
    </section>
  );
};

export const LoadingList: React.FC = () => (
  <div aria-busy="true" aria-label="正在读取个人表">
    <Skeleton className="mb-7 h-20 w-full rounded-xl" />
    <Skeleton className="mb-3 h-9 w-2/3" />
    {LEVELS.map((num: number) => (
      <div className="flex items-center gap-4 border-b py-5" key={num}>
        <Skeleton className="size-12 rounded-lg" />
        <div className="flex-1 space-y-2"><Skeleton className="h-5 w-2/3" /><Skeleton className="h-4 w-5/6" /></div>
        <Skeleton className="h-5 w-1/6" />
      </div>
    ))}
  </div>
);
