import { capabilityClient } from '@lark-apaas/client-toolkit';
import type { RadarItem, RadarRun, RadarSettings, RadarSnapshot } from '@shared/api.interface';
import { byPriority } from '@client/src/pages/Radar/rules';

// These three instances belong to this private development app only.
// No table address, credential or user identity from this app is exported in the skill.
const REGISTRY = {
  settings: 'radar_config',
  opportunities: 'radar_items',
  runs: 'radar_runs',
} as const;
const BASE_URL = '__RADAR_BASE_URL__';

type Fields = Record<string, unknown>;
interface BaseRow { id: string; record: Fields }
interface BasePage { records: BaseRow[]; hasMore: boolean; pageToken?: string }

function text(row: Fields, key: string): string {
  const cell = row[key];
  if (typeof cell === 'string') return cell;
  if (cell && typeof cell === 'object' && 'text' in cell && typeof cell.text === 'string') {
    return cell.text;
  }
  return '';
}

// Base returns plain strings, select options or multiple selections depending on field type.
// Keep identifiers and URLs on the original, stricter read path.
function display(cell: unknown): string {
  if (typeof cell === 'string') return cell.trim();
  if (typeof cell === 'number' && Number.isFinite(cell)) return String(cell);
  if (Array.isArray(cell)) return cell.map(display).filter(Boolean).join('、');
  if (cell && typeof cell === 'object') {
    const option = cell as Fields;
    for (const key of ['name', 'text', 'label', 'value']) {
      if (typeof option[key] === 'string' && option[key].trim()) return option[key].trim();
    }
  }
  return '';
}

function count(row: Fields, key: string, minimum = 0): number {
  const value = row[key];
  if (typeof value !== 'number' || !Number.isSafeInteger(value) || value < minimum) {
    throw new Error('无法核实“' + key + '”，请检查个人表的字段或权限。');
  }
  return value;
}

function star(row: Fields, key: string): number {
  const value = count(row, key, 1);
  if (value > 5) throw new Error('个人表中的星级超出范围。');
  return value;
}

function check(row: Fields, key: string): boolean {
  if (typeof row[key] !== 'boolean') throw new Error('个人表缺少“' + key + '”的明确值。');
  return row[key];
}

async function readPage(name: string, input: Record<string, unknown>): Promise<BasePage> {
  const page = await capabilityClient.load(name).call<BasePage>('searchRecords', input);
  if (!Array.isArray(page?.records) || typeof page.hasMore !== 'boolean') {
    throw new Error('没有取得完整记录，请稍后刷新。');
  }
  return page;
}

async function configuration() {
  const page = await readPage(REGISTRY.settings, { pageSize: 2 });
  if (page.hasMore || page.records.length !== 1) throw new Error('个人配置不唯一，请检查安装。');
  const { id, record } = page.records[0];
  if (!id || text(record, '安装标记') !== 'fde-radar-personal' || text(record, '版本') !== '1'
    || text(record, '部署状态') !== '已安装') {
    throw new Error('请先完成个人版安装。');
  }
  return {
    id, threshold: star(record, '最低星级'), paused: check(record, '暂停提醒'),
    version: count(record, '偏好版本', 1), appliedVersion: count(record, '生效版本'),
    run: count(record, '当前轮次'), status: text(record, '部署状态'),
  };
}

function item(record: Fields): RadarItem {
  const kind = display(record['类型']);
  const key = text(record, '任务键');
  const title = text(record, '标题');
  if (!key || !title || (kind !== '官方任务' && kind !== '客户项目')) {
    throw new Error('机会信息不完整，请检查当前轮次。');
  }
  return {
    key, title, kind: kind === '官方任务' ? 'official' : 'project',
    place: display(record['地点']), stars: star(record, '星级'), reward: display(record['报酬']),
    reason: text(record, '推荐理由'), caution: text(record, '注意事项'),
    eligible: check(record, '资格符合'), new: check(record, '本轮新增'),
    pending: check(record, '待提醒'), sent: check(record, '已提醒'),
    url: text(record, '原链接'), deadline: text(record, '截止时间'), published: text(record, '发布时间'),
    source: display(record['来源']), category: display(record['任务子类']),
    industry: display(record['行业']), clarity: display(record['清晰度']),
    scale: display(record['规模']), gate: display(record['门槛']),
    start: display(record['开始时间']), delivery: display(record['交付时间']),
    registration: display(record['报名状态']), slots: display(record['名额']),
    summary: text(record, '摘要').trim(),
  };
}

async function opportunities(run: number) {
  const output: RadarItem[] = [];
  const tokens = new Set<string>();
  let pageToken = '';
  do {
    if (tokens.has(pageToken) || tokens.size >= 20) throw new Error('清单分页未完成，请稍后刷新。');
    tokens.add(pageToken);
    const page = await readPage(REGISTRY.opportunities, {
      pageSize: 100, textFormat: 'original',
      ...(pageToken ? { pageToken } : {}),
      filter: { conjunction: 'and', conditions: [{ fieldName: '轮次', operator: 'is', value: [String(run)] }] },
    });
    for (const { record } of page.records) {
      if (count(record, '轮次') !== run) throw new Error('清单版本不一致，请刷新。');
      output.push(item(record));
    }
    pageToken = page.hasMore ? page.pageToken || '' : '';
    if (page.hasMore && !pageToken) throw new Error('清单未读完。');
  } while (pageToken);
  if (!output.length || new Set(output.map(x => x.key)).size !== output.length) {
    throw new Error('清单暂不完整，请核对表格权限和最近一次检查。');
  }
  return output.sort(byPriority);
}

function runRecord(record: Fields): RadarRun {
  const ms = record['完成时间'] ?? record['开始时间'];
  const time = typeof ms === 'number' ? new Date(ms).toLocaleString('zh-CN', {
    timeZone: 'Asia/Shanghai', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit',
  }) : '时间待核实';
  return {
    run: count(record, '轮次', 1), time, newCount: Number(record['新增数'] ?? 0),
    merged: Number(record['合并数'] ?? 0), matchCount: Number(record['匹配数'] ?? 0),
    status: text(record, '状态'), note: text(record, '失败原因') || text(record, '提醒结果'),
  };
}

export async function loadRadar(): Promise<RadarSnapshot> {
  const { id, ...cfg } = await configuration();
  const [items, page] = await Promise.all([
    cfg.run ? opportunities(cfg.run) : Promise.resolve([]),
    readPage(REGISTRY.runs, { pageSize: 12, sort: [{ fieldName: '轮次', desc: true }] }),
  ]);
  const runs = page.records.map(row => runRecord(row.record)).sort((a, b) => b.run - a.run);
  if (cfg.run && !runs.some(r => r.run === cfg.run && r.status === '已完成')) {
    throw new Error('最近检查尚未完成，请查看个人表的运行记录。');
  }
  if (!id) throw new Error('缺少配置记录。');
  return { ...cfg, items, runs, baseUrl: BASE_URL };
}

export async function saveRadar(input: RadarSettings): Promise<RadarSnapshot> {
  const current = await configuration();
  if (!Number.isInteger(input.threshold) || input.threshold < 1 || input.threshold > 5
    || typeof input.paused !== 'boolean' || input.version !== current.version) {
    throw new Error('设置已变化，请先刷新。');
  }
  const record: Fields = {};
  if (input.threshold !== current.threshold) record['最低星级'] = input.threshold;
  if (input.paused !== current.paused) record['暂停提醒'] = input.paused;
  if (!Object.keys(record).length) return loadRadar();
  const expected = current.version + 1;
  record['偏好版本'] = expected;
  await capabilityClient.load(REGISTRY.settings).call('batchUpdateRecords', {
    records: [{ id: current.id, record }],
  });
  for (const wait of [0, 600, 1400, 2800]) {
    if (wait) await new Promise<void>(resolve => setTimeout(resolve, wait));
    const confirmed = await loadRadar();
    if (confirmed.version === expected && confirmed.threshold === input.threshold
      && confirmed.paused === input.paused) return confirmed;
    if (confirmed.version >= expected) break;
  }
  throw new Error('尚未核实写入结果，请先刷新，避免重复保存。');
}
