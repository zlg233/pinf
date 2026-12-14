export type ClassroomTab = 'article' | 'video';
export type ClassroomListMode = 'article' | 'video' | 'none';

/** 按当前激活 Tab 与功能开关解析应渲染的列表类型，严禁跨 Tab 混入异类数据。 */
export function resolveClassroomListMode(
  activeTab: ClassroomTab,
  articleEnabled: boolean,
  videoEnabled: boolean,
): ClassroomListMode {
  if (activeTab === 'article') {
    return articleEnabled ? 'article' : 'none';
  }
  return videoEnabled ? 'video' : 'none';
}

/** 翻页合并时按 id 去重（保留原顺序，重复 id 以最新项覆盖），避免数据库翻页边界或竞态出现重复卡片。 */
export function mergeUniqueById<T extends { id: number | string }>(
  existing: readonly T[],
  incoming: readonly T[],
): T[] {
  const result = [...existing];
  const indexById = new Map<number | string, number>();
  result.forEach((item, idx) => {
    indexById.set(item.id, idx);
  });

  for (const item of incoming) {
    const existingIdx = indexById.get(item.id);
    if (existingIdx !== undefined) {
      result[existingIdx] = item;
    } else {
      indexById.set(item.id, result.length);
      result.push(item);
    }
  }
  return result;
}

/** 生成分类与搜索词组成的查询键，用于跨 Tab 切换时判断缓存数据是否过期。 */
export function buildListQueryKey(category: string, search: string): string {
  return `${category.trim()}|${search.trim()}`;
}
