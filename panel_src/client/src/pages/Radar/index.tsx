import React, { useState } from 'react';
import { AlertCircle, ArrowRight, Bell, BellOff, ChevronRight, Clock3, Radar, RefreshCw, SlidersHorizontal } from 'lucide-react';
import { toast } from 'sonner';
import { useAppInfo } from '@lark-apaas/client-toolkit/hooks/useAppInfo';
import { Button } from '@client/src/components/ui/button';
import { Image } from '@client/src/components/ui/image';
import type { RadarRun, RadarSettings, RadarSnapshot } from '@shared/api.interface';
import { EXAMPLE } from './demo';
import { LoadingList, OpportunityList } from './OpportunityList';
import { RadarPanels, type Panel } from './RadarPanels';
import { headline } from './rules';
import { useRadar } from './useRadar';
import './radar.css';

const RadarPage: React.FC = () => {
  const { appName, appLogo } = useAppInfo();
  const [personal, setPersonal] = useState(true);
  const [sample, setSample] = useState<RadarSnapshot>(EXAMPLE);
  const [panel, setPanel] = useState<Panel>(null);
  const { query, save } = useRadar(personal);
  const failed: boolean = personal && query.isError;
  const data: RadarSnapshot | undefined = failed ? undefined : personal ? query.data : sample;
  const recent: RadarRun | undefined = data?.runs.find((x: RadarRun) =>
    x.run === data.run && (!personal || x.status === '已完成'),
  );
  const unfinished: RadarRun | undefined = personal
    ? data?.runs.find((x: RadarRun) => x.run > data.run && x.status !== '已完成')
    : undefined;
  const pending: boolean = Boolean(personal && data && data.version !== data.appliedVersion);

  const open = (next: Panel) => {
    if (next === 'settings') save.reset();
    setPanel(next);
  };
  const switchMode = (useLive: boolean) => {
    setPanel(null);
    setPersonal(useLive);
    save.reset();
  };
  const update = (draft: RadarSettings) => {
    if (!personal) {
      setSample({ ...sample, ...draft });
      open(null);
      return;
    }
    if (!data || save.isPending) return;
    save.mutate(draft, { onSuccess: () => {
      open(null);
      toast.success('已保存到个人表，雷达读取后生效。');
    } });
  };

  return (
    <div className="radar-app">
      <header className="radar-header">
        <div className="radar-bar">
          <div className="radar-brand">
            {appLogo ? <Image src={appLogo} alt="" width={34} height={34} /> : <Radar aria-hidden="true" />}
            <span className="truncate">{appName || 'FDE 机会雷达'}</span>
          </div>
          <div className="radar-switches" role="group" aria-label="选择数据来源">
            <button type="button" aria-pressed={!personal} onClick={() => switchMode(false)}>演示</button>
            <button type="button" aria-pressed={personal} onClick={() => switchMode(true)}>个人版</button>
          </div>
          <Button className="radar-settings" variant="outline" size="sm" disabled={!data} onClick={() => open('settings')}>
            <SlidersHorizontal aria-hidden="true" /><span>提醒设置</span>
          </Button>
        </div>
      </header>
      <main className="radar-main">
        <div className="radar-lead">
          <h1>我的机会</h1>
          <div className="radar-meta">
            {recent?.time && <span><Clock3 />最近检查 {recent.time}</span>}
            {personal && data && (
              <button type="button" className="radar-link" aria-label="刷新个人表" title="仅刷新清单，不启动检查"
                disabled={query.isFetching} onClick={() => void query.refetch()}>
                <RefreshCw className={query.isFetching ? 'animate-spin' : ''} />
              </button>
            )}
            {data && <button type="button" className="radar-link" onClick={() => open('history')}>
              运行记录 <ChevronRight />
            </button>}
          </div>
        </div>
        {personal && query.isLoading && <LoadingList />}
        {failed && (
          <section className="radar-alert" role="alert">
            <AlertCircle size={26} />
            <div className="space-y-3">
              <h2>暂时无法读取个人表</h2>
              <p>请先核对登录账号、表格绑定和当前轮次的运行记录。请勿批量改写历史轮次。</p>
              <div className="flex flex-wrap gap-2">
                <Button disabled={query.isFetching} onClick={() => void query.refetch()}>重新读取</Button>
                <Button variant="outline" onClick={() => open('install')}>检查连接</Button>
                <Button variant="outline" onClick={() => switchMode(false)}>查看演示</Button>
              </div>
            </div>
          </section>
        )}
        {data && (
          <>
            <section className="radar-summary" aria-label="本轮提醒结果">
              <div className="radar-bell">{data.paused ? <BellOff /> : <Bell />}</div>
              <div className="min-w-0 flex-1" aria-live="polite">
                <h2>{unfinished ? `最近检查${unfinished.status || '未完成'}，请查看运行记录` : headline(data, !personal)}</h2>
                <p>{!personal ? '当前仅展示模拟结果，不会改动个人设置'
                  : unfinished ? (data.run ? '当前显示上次完整清单。' : '暂无完整清单。')
                  : `个人表 · ${data.status || '部署状态未知'} · ${pending ? '已保存，等待雷达读取' : '显示最近一次检查结果'}`}</p>
              </div>
              <button type="button" className="radar-link" onClick={() => open('preview')}>
                预览提醒 <ArrowRight />
              </button>
            </section>
            <OpportunityList key={personal ? 'personal' : 'demo'} data={data} demo={!personal} onSelect={open} />
          </>
        )}
        <footer className="radar-footer">
          <span>{personal ? '仅连接此面板绑定的个人表' : '演示数据不会产生真实推送'}</span>
          <button type="button" className="radar-link" onClick={() => open('install')}>安装与连接检查 <ChevronRight /></button>
        </footer>
      </main>
      <RadarPanels panel={panel} open={open} data={data} demo={!personal}
        busy={save.isPending} failure={save.error?.message || ''} onSave={update} />
    </div>
  );
};

export default RadarPage;
