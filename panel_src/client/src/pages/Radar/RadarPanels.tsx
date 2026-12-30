import React, { useState } from 'react';
import { Check, Copy, ExternalLink, X } from 'lucide-react';
import { Button } from '@client/src/components/ui/button';
import {
  Dialog, DialogClose, DialogContent, DialogDescription, DialogTitle,
} from '@client/src/components/ui/dialog';
import { Switch } from '@client/src/components/ui/switch';
import type { RadarItem, RadarRun, RadarSettings, RadarSnapshot } from '@shared/api.interface';
import { Stars } from './OpportunityList';
import { availability, describe, explain, LEVELS, matching, safeBaseUrl, sourceUrl, statusFor } from './rules';

export type Panel = 'install' | 'settings' | 'preview' | 'history' | RadarItem | null;

const INSTALL_COMMAND = '帮我检查 site-radar 已绑定的个人表、字段和轮次，只读检查，不发送提醒。';
const PANEL_NAMES = {
  install: '安装与连接检查',
  settings: '提醒设置',
  preview: '预览提醒',
  history: '运行记录',
};

const Installation: React.FC = () => {
  const [result, setResult] = useState<'idle' | 'done' | 'failed'>('idle');
  const copyCommand = async () => {
    try {
      await navigator.clipboard.writeText(INSTALL_COMMAND);
      setResult('done');
    } catch {
      setResult('failed');
    }
  };
  return (
    <>
      <p>初次连接请按 site-radar 安装指南绑定自己的个人配置、机会清单和运行记录三张表。使用已有面板时，可复制下面的检查指令。</p>
      <div className="radar-note select-text">{INSTALL_COMMAND}</div>
      <Button className="w-full" onClick={copyCommand}>
        {result === 'done' ? <Check /> : <Copy />}
        {result === 'done' ? '已复制检查指令' : '复制检查指令'}
      </Button>
      {result === 'failed' && <p role="alert">浏览器不允许复制，请长按或选中上面的指令复制。</p>}
      <p className="radar-fine">请核对面板访问范围。分享时请使用不含个人配置和任务数据的分发包。</p>
    </>
  );
};

interface DataProps {
  data: RadarSnapshot;
  demo: boolean;
}

interface SettingsProps extends DataProps {
  onSave: (settings: RadarSettings) => void;
  busy: boolean;
  failure: string;
}

const Settings: React.FC<SettingsProps> = ({ data, demo, onSave, busy, failure }) => {
  const [draft, setDraft] = useState<RadarSettings>({
    threshold: data.threshold, paused: data.paused, version: data.version,
  });
  const eligible: RadarItem[] = matching(data.items, draft);
  const base = demo ? '' : safeBaseUrl(data.baseUrl);
  return (
    <>
      <p>{demo ? '试一试不同门槛会收到哪些机会。演示设置只在当前页面有效。'
        : '保存后写入个人表，下次检查读取后生效。调整星级不会自动开启定时任务。'}</p>
      <div>
        <h3>最低提醒星级</h3>
        <div className="mt-2 grid grid-cols-5 gap-1.5" role="group" aria-label="最低提醒星级">
          {LEVELS.map((level: number) => (
            <Button variant="outline" size="sm" key={level} disabled={busy}
              className="radar-option" aria-pressed={draft.threshold === level}
              onClick={() => setDraft({ ...draft, threshold: level })}>
              {level} 星
            </Button>
          ))}
        </div>
      </div>
      <div className="flex items-center justify-between gap-3">
        <div><h3 id="radar-pause">暂停提醒</h3><p>若已安排自动检查，暂停提醒后检查仍会消耗额度。</p></div>
        <Switch aria-labelledby="radar-pause" checked={draft.paused} disabled={busy}
          onCheckedChange={(checked: boolean) => setDraft({ ...draft, paused: checked })} />
      </div>
      <div className="radar-note" aria-live="polite">
        <h3>本轮预计提醒 {eligible.length} 条</h3>
        <p>{draft.paused ? '已选择暂停，恢复后不补发历史。'
          : eligible.length ? eligible.slice(0, 3).map((item: RadarItem) => item.title).join('、')
          : '暂无符合当前门槛的新增机会。'}</p>
      </div>
      <div>
        <h3>更多偏好</h3>
        <p>{demo ? '个人版可在个人配置表中调整来源、任务类型、地点、关键词和评分权重。'
          : '来源、任务类型、地点、关键词和评分权重请在个人配置表中调整。修改后重新评分，刷新面板即可查看。'}</p>
        <p className="radar-fine">检查时间由执行端的定时任务控制。面板仅显示上次结果。</p>
      </div>
      {failure && <p className="radar-error" role="alert">
        {/登录|权限|unauthorized|forbidden/i.test(failure)
          ? '未能保存。请确认已登录妙搭并有编辑权限，或直接在个人配置表里修改。'
          : '未能确认保存结果。请先刷新并核对个人配置表，避免重复提交。'}
      </p>}
      {base && <div>
        <a className="radar-link" href={`${base}?table=__RADAR_CONFIG_TABLE_ID__`} target="_blank" rel="noopener noreferrer">
          打开个人配置表 <ExternalLink size={16} />
        </a>
        <p className="radar-fine">直接在表中修改偏好后，请将偏好版本加 1。不要修改轮次和安装标记。</p>
      </div>}
      <div className="radar-actions">
        {demo && (
          <Button variant="outline" onClick={() => setDraft({ ...draft, threshold: 4, paused: false })}>
            恢复默认
          </Button>
        )}
        <Button className="flex-1" disabled={busy} onClick={() => onSave(draft)}>
          {busy ? '正在保存…' : demo ? '应用到演示' : '保存到个人表'}
        </Button>
      </div>
    </>
  );
};

const History: React.FC<DataProps> = ({ data, demo }) => {
  const rows: RadarRun[] = [...data.runs].sort((a: RadarRun, b: RadarRun) => b.run - a.run);
  const url: string = demo ? '' : safeBaseUrl(data.baseUrl);
  return (
    <>
      {demo ? <p>演示回放 · 3 次模拟检查。调整门槛不会改写历史。</p> : (
        <div className="radar-note">
          <h3>个人表状态 · {data.status || '未知'}</h3>
          <p>已保存版本 {data.version}，{data.appliedVersion ? `最近读取版本 ${data.appliedVersion}` : '雷达暂未读取'}</p>
          {url && (
            <a className="radar-link" href={url} rel="noopener noreferrer" target="_blank">
              打开个人表 <ExternalLink size={16} />
            </a>
          )}
        </div>
      )}
      {!rows.length && <p>还没有检查记录，请先核对数据来源和定时任务。</p>}
      {rows.map((run: RadarRun, index: number) => (
        <div key={`${run.run}-${run.time}-${index}`} className="border-b border-slate-200 pb-3 last:border-0">
          <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
            <h3>{run.time || '时间未知'} · 第 {run.run} 轮</h3>
            <span className="text-sm text-slate-600">{run.status}</span>
          </div>
          <p>合并重复 {run.merged} 条，新增 {run.newCount} 条，匹配 {run.matchCount} 条</p>
          {run.note && <p>{run.note}</p>}
        </div>
      ))}
    </>
  );
};

const Detail: React.FC<DataProps & {item: RadarItem}> = ({ item, data, demo }) => {
  const url: string = demo ? '' : sourceUrl(item);
  const state = availability(item);
  const fields = [
    ['行业', item.industry], ['清晰度', item.clarity], ['规模', item.scale], ['名额', item.slots],
    ['参与门槛', item.gate], ['发布时间', item.published], ['报名截止', item.deadline],
    ['开始时间', item.start], ['交付时间', item.delivery],
  ].filter(([, value]) => Boolean(value));
  return (
    <>
      <div className="flex items-center justify-between gap-3">
        <Stars value={item.stars} /><span>{statusFor(item, data, demo)}</span>
      </div>
      <div>
        <h3>{describe(item)}</h3>
        {item.summary && <p>{item.summary}</p>}
        <p className="radar-fine">{state === '在招' ? '采集时在招。' : ''}剩余时间以采集时为准，最新情况请查看原任务。</p>
      </div>
      {fields.length > 0 && <dl className="radar-facts">
        {fields.map(([name, value]) => (
          <div key={name}><dt>{name}</dt><dd>{value}</dd></div>
        ))}
      </dl>}
      <div><h3>推荐依据</h3><p>{item.reason || '暂无推荐依据'}</p></div>
      {item.caution && item.caution !== item.reason && <div><h3>接单前确认</h3><p>{item.caution}</p></div>}
      <div className="radar-note"><h3>提醒条件</h3><p>{explain(item, data, demo)}</p></div>
      {url ? (
        <Button asChild><a href={url} rel="noopener noreferrer" target="_blank">查看原任务 <ExternalLink /></a></Button>
      ) : <p className="radar-fine">{demo ? '虚构示例，没有真实任务链接。' : '尚无可核验的任务链接。'}</p>}
    </>
  );
};

interface PanelsProps extends Omit<SettingsProps, 'data'> {
  data?: RadarSnapshot;
  panel: Panel;
  open: (panel: Panel) => void;
}

export const RadarPanels: React.FC<PanelsProps> = ({ panel, open, data, demo, busy, failure, onSave }) => {
  if (!panel || (!data && panel !== 'install')) return null;
  const count: number = data ? matching(data.items, data).length : 0;
  const title: string = typeof panel === 'string' ? PANEL_NAMES[panel] : panel.title;
  return (
    <Dialog open onOpenChange={(next: boolean) => { if (!next && !busy) open(null); }}>
      <DialogContent className="radar-panel" showCloseButton={false}>
        <div className="radar-panel-heading">
          <DialogTitle className="text-left text-xl leading-snug">{title}</DialogTitle>
          <DialogClose asChild>
            <Button variant="ghost" disabled={busy} size="icon" aria-label="关闭"><X /></Button>
          </DialogClose>
        </div>
        <DialogDescription className="sr-only">{demo ? '演示数据' : '个人版'} · {title}</DialogDescription>
        {panel === 'install' && <Installation />}
        {panel === 'settings' && data && (
          <Settings data={data} demo={demo} busy={busy} failure={failure} onSave={onSave} />
        )}
        {panel === 'history' && data && <History data={data} demo={demo} />}
        {typeof panel === 'object' && data && <Detail item={panel} data={data} demo={demo} />}
        {panel === 'preview' && data && (
          <>
            <p>按当前设置重新判断本轮新增，只预览，不会发送消息。</p>
            <div className="radar-note">
              <h3>{count ? `本轮符合提醒条件 ${count} 条` : '本轮没有待提醒的机会'}</h3>
              <p>{data.paused ? '已设置暂停提醒。' : `门槛为 ${data.threshold} 星，已提醒的机会不会重复发送。`}</p>
            </div>
            {data.items.filter((x: RadarItem) => x.new).map((item: RadarItem) => (
              <div key={item.key} className="space-y-1 border-b border-slate-200 pb-3">
                <h3>{item.title}</h3><Stars value={item.stars} />
                <p>{describe(item)}</p><p>{item.reason}</p><p>{explain(item, data, demo)}</p>
              </div>
            ))}
            <p className="radar-fine">另有 {data.items.filter((x: RadarItem) => !x.new).length} 条已见机会。</p>
            <div className="radar-actions"><Button className="w-full" onClick={() => open('settings')}>调整提醒设置</Button></div>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
};
