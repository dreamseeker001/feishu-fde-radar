import { RADAR_LABELS } from '@shared/api.interface';
import type { RadarItem, RadarSettings, RadarSnapshot } from '@shared/api.interface';

export const LEVELS = [1, 2, 3, 4, 5] as const;

export function describe(item: RadarItem): string {
  return [item.source || RADAR_LABELS[item.kind], item.category, item.place, item.reward || '报酬待确认']
    .filter(Boolean).join(' · ');
}

// Missing evidence (including a legacy row) is never interpreted as an open registration.
export function availability(item: RadarItem): string {
  const state = item.registration || '';
  if (/^(?:本轮未见|本轮未出现|未见|已下架)$/.test(state)) return '本轮未见';
  if (/^(?:名额已满|满员|已满员|已满)$/.test(state)
    || /名额(?:已经|已)?满/.test(item.slots || '')) return '名额已满';
  if (/^(?:报名)?(?:已截止|截止|已结束)$/.test(state) || /已截止/.test(item.deadline)) return '已截止';
  if (/^(?:资格不足|资格不符|门槛不符)$/.test(state)
    || (!item.eligible && /(?:资格|等级|门槛)(?:不足|不符|未达)|不够这张单的门槛/.test(item.caution))) return '资格不足';
  if (!['在招', '正在招', '可报名', '报名中'].includes(state)) return '未核实';
  return item.eligible ? '在招' : '条件不符';
}

export function byPriority(a: RadarItem, b: RadarItem): number {
  return Number(b.new) - Number(a.new)
    || b.stars - a.stars
    || (b.published ?? '').localeCompare(a.published ?? '')
    || a.key.localeCompare(b.key);
}

export function matching(items: RadarItem[], settings: RadarSettings): RadarItem[] {
  if (settings.paused) return [];
  return items.filter((item: RadarItem) =>
    item.new && !item.sent && !item.pending && availability(item) === '在招' && item.stars >= settings.threshold,
  );
}

export function statusFor(item: RadarItem, settings: RadarSettings, demo: boolean): string {
  const state = availability(item);
  if (state !== '在招') return state;
  if (item.sent) return demo ? '已模拟提醒' : '已提醒';
  if (item.pending) return '送达待核实';
  if (item.stars < settings.threshold) return '低于门槛';
  if (!item.new) return '已见不补发';
  if (settings.paused) return '已暂停';
  return demo ? '模拟待提醒' : '符合偏好';
}

export function explain(item: RadarItem, settings: RadarSettings, demo: boolean): string {
  const state = availability(item);
  if (state === '本轮未见') return '本次检查未见这条机会，保留上次信息供参考。是否下架请查看原任务。';
  if (state === '名额已满') return '检查时名额已满，本轮不提醒。';
  if (state === '已截止') return '检查时报名已截止，本轮不提醒。';
  if (state === '资格不足') return '未满足报名门槛，降低提醒星级也不会触发提醒。';
  if (state === '未核实') return '暂时无法核实报名状态或参与资格，未计入提醒预览。请查看原任务。';
  if (state === '条件不符') return '这条机会不符合当前条件，请核对推荐依据或个人配置。';
  if (item.sent) return demo
    ? '此前已模拟提醒过，本轮不会重复发送。'
    : '已记录发送成功，本轮不会重复提醒。';
  if (item.pending) return '尚未核实送达结果。请对照运行记录和飞书私聊，避免重复发送。';
  if (!item.new) return '此前已见，降低门槛不会补发历史任务。';
  if (settings.paused) return '当前设置为暂停提醒，恢复后不补发历史。';
  if (item.stars < settings.threshold) {
    return `这条机会为 ${item.stars} 星，低于当前 ${settings.threshold} 星门槛。`;
  }
  return '首次出现，按当前偏好会进入提醒预览。';
}

export function headline(data: RadarSnapshot, demo: boolean): string {
  if (!demo && !data.run) return data.paused
    ? '个人表已连接，已设置暂停提醒'
    : '个人表已连接，等待首次检查';
  const fresh: RadarItem[] = data.items.filter((item: RadarItem) => item.new);
  if (data.paused) return `已设置暂停提醒，本轮新增 ${fresh.length} 条`;
  if (!fresh.length) return '本轮没有新增机会';
  const prefix: string = `本轮新增 ${fresh.length} 条，`;
  const sent: number = fresh.filter((item: RadarItem) => item.sent).length;
  if (sent) return prefix + `已提醒 ${sent} 条`;
  const count: number = matching(fresh, data).length;
  if (count) return prefix + `符合提醒条件 ${count} 条`;
  if (fresh.some(item => item.pending)) return prefix + '有提醒尚待核实';
  if (fresh.some(item => availability(item) === '未核实')) return prefix + '有机会待核实';
  return prefix + (fresh.some((item: RadarItem) => availability(item) === '在招' && item.stars < data.threshold)
    ? `未达到 ${data.threshold} 星提醒门槛` : '不符合当前条件');
}

// Do not expose a navigation action for arbitrary spreadsheet contents.
export function sourceUrl(item: RadarItem): string {
  const prefix: string = item.kind === 'project' ? 'market/g' : 'tasks';
  const id: string = item.key.slice(item.kind.length + 1);
  const expected: string = `https://bytedance.feishu.link/app/app_17gu258rydm/${prefix}/${id}`;
  if (item.key !== `${item.kind}/${id}` || !/^[A-Za-z0-9_-]{1,96}$/.test(id)) return '';
  return expected === item.url ? expected : '';
}

export function safeBaseUrl(candidate: string): string {
  const allowed: RegExp = /^https:\/\/(?:[\w-]+\.)?(?:feishu\.cn|larkoffice\.com|larksuite\.com)\/base\/[\w-]+\/?$/;
  const url: string = (candidate || '').split(/[?#]/, 1)[0];
  return allowed.test(url) ? url : '';
}
