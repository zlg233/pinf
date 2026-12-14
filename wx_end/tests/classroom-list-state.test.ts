import { describe, expect, test } from 'bun:test';
import {
  buildListQueryKey,
  mergeUniqueById,
  resolveClassroomListMode,
} from '../src/domain/classroom/listState';

describe('课堂列表纯函数状态边界', () => {
  test('resolveClassroomListMode 严格隔离文章与视频，视频 Tab 不混入文章', () => {
    expect(resolveClassroomListMode('article', true, true)).toBe('article');
    expect(resolveClassroomListMode('video', true, true)).toBe('video');
    expect(resolveClassroomListMode('video', true, false)).toBe('none');
    expect(resolveClassroomListMode('article', false, true)).toBe('none');
  });

  test('mergeUniqueById 保留原有顺序并按 id 去重覆盖，避免翻页重复卡片', () => {
    const existing = [
      { id: 10, title: 'A-旧' },
      { id: 9, title: 'B' },
    ];
    const incoming = [
      { id: 9, title: 'B-新' },
      { id: 8, title: 'C' },
    ];

    expect(mergeUniqueById(existing, incoming)).toEqual([
      { id: 10, title: 'A-旧' },
      { id: 9, title: 'B-新' },
      { id: 8, title: 'C' },
    ]);
  });

  test('buildListQueryKey 规范化分类与搜索词以便跨 Tab 校验数据新鲜度', () => {
    expect(buildListQueryKey('出院后', ' 母乳 ')).toBe('出院后|母乳');
    expect(buildListQueryKey('', '')).toBe('|');
  });
});
