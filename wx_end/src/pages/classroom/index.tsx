/**
 * 在线课堂页面 (Taro/WeChat Mini-Program)
 *
 * 文章/视频浏览，支持 Tab 内搜索、SWR 缓存、分页去重加载、下拉刷新。
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { View, Text, ScrollView, Image } from '@tarojs/components';
import Taro from '@tarojs/taro';

import { OrganicBackground } from '@/components/ui/OrganicBackground';
import { OrganicCard } from '@/components/ui/OrganicCard';
import { OrganicButton } from '@/components/ui/OrganicButton';
import { OrganicChipButton } from '@/components/ui/OrganicButton';
import { OrganicIcon } from '@/components/ui/OrganicIcon';
import { Input } from '@/components/ui/Input';
import { useFeaturesStore } from '@/store/features';

import * as contentApi from '@/services/api/content';
import { STORAGE_KEYS } from '@/services/api/client';
import type { ContentArticle, ContentPagination, ContentVideo } from '@/types/content';
import { isVideoEntryEnabled, shouldLeaveClassroom } from '@/domain/features/switches';
import { CONTENT_CATEGORIES } from '@/constants/content-categories';
import {
  buildListQueryKey,
  mergeUniqueById,
  resolveClassroomListMode,
  type ClassroomTab,
} from '@/domain/classroom/listState';

import './index.scss';

// ── Constants ──

const ARTICLE_PAGE_SIZE = 8;
const CACHE_TTL_MS = 30 * 60 * 1000; // 30 minutes（仅用于首屏瞬开，后台始终静默刷新）
const CACHE_STORAGE_KEY = STORAGE_KEYS.CONTENT_CACHE;
const LEGACY_CACHE_STORAGE_KEY = 'content_cache';
const ARTICLE_CATEGORIES = CONTENT_CATEGORIES;

// ── Types ──

type ArticleCategory = (typeof ARTICLE_CATEGORIES)[number];
type ArticleCategoryFilter = ArticleCategory | '';

const ARTICLE_CATEGORY_OPTIONS: ReadonlyArray<{
  label: string;
  value: ArticleCategoryFilter;
}> = [
  { label: '全部', value: '' },
  ...ARTICLE_CATEGORIES.map((category) => ({ label: category, value: category })),
];

type ContentCache = {
  key: string;
  cachedAt: number;
  articles: ContentArticle[];
  articlePagination: ContentPagination | null;
};

interface FetchListOptions {
  force?: boolean;
  showLoading?: boolean;
  search?: string;
  category?: ArticleCategoryFilter;
}

// ── Helpers ──

const buildCacheKey = (search: string, tab: string, category: string) =>
  `${search.trim()}|${tab.trim()}|${category.trim()}`;

const formatDate = (value?: string | null) => {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
};

const buildArticleMeta = (article: ContentArticle) => {
  const date = formatDate(article.publishDate);
  const author = article.author?.trim() || '匿名作者';
  return date ? `${author} · ${date}` : author;
};

// ── Page Component ──

export default function ClassroomPage() {
  // ── Features ──
  const { features, loaded: featuresLoaded } = useFeaturesStore();
  // 视频入口：必须开关已从后端加载完成且后端明确开启才可见（个人主体审核要求）
  const videoEnabled = isVideoEntryEnabled(features, featuresLoaded);
  const articleEnabled = features.classroom_article;
  const shouldExit = shouldLeaveClassroom(features, featuresLoaded);

  // 文章与视频都被后端关闭时退回首页。
  // 注意：不能写成 hooks 之前的条件 return，否则开关状态变化会改变 Hook 数量导致白屏。
  useEffect(() => {
    if (shouldExit) {
      Taro.switchTab({ url: '/pages/index/index' });
    }
  }, [shouldExit]);

  // ── State ──
  const [searchText, setSearchText] = useState('');
  const [searchQuery, setSearchQuery] = useState('');
  const [activeTab, setActiveTab] = useState<ClassroomTab>(
    articleEnabled ? 'article' : 'video'
  );
  const [activeCategory, setActiveCategory] = useState<ArticleCategoryFilter>('');
  const [articles, setArticles] = useState<ContentArticle[]>([]);
  const [articlePagination, setArticlePagination] = useState<ContentPagination | null>(null);
  const [videos, setVideos] = useState<ContentVideo[]>([]);
  const [videoPagination, setVideoPagination] = useState<ContentPagination | null>(null);
  const [loading, setLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const previousCategoryRef = useRef<ArticleCategoryFilter>(activeCategory);
  // "只开视频"配置下只自动补拉一次，避免请求失败后 effect 反复重试
  const autoVideoFetchRef = useRef(false);
  // 递增请求序号：切 Tab 或快速连续切换筛选时，丢弃过期响应防止串数据
  const requestSeqRef = useRef(0);
  const articlesQueryKeyRef = useRef<string | null>(null);
  const videosQueryKeyRef = useRef<string | null>(null);

  const cacheKey = useMemo(
    () => buildCacheKey(searchQuery, 'article', activeCategory),
    [searchQuery, activeCategory],
  );

  // ── Cache ──

  const loadCache = useCallback(async () => {
    try {
      Taro.removeStorage({ key: LEGACY_CACHE_STORAGE_KEY }).catch(() => {});
      const raw = Taro.getStorageSync(CACHE_STORAGE_KEY);
      if (!raw) return false;
      const cache: ContentCache = JSON.parse(raw);
      if (cache.key !== cacheKey) return false;
      if (Date.now() - cache.cachedAt > CACHE_TTL_MS) return false;
      setArticles(cache.articles);
      setArticlePagination(cache.articlePagination);
      articlesQueryKeyRef.current = buildListQueryKey(activeCategory, searchQuery);
      return true;
    } catch {
      return false;
    }
  }, [activeCategory, cacheKey, searchQuery]);

  const saveCache = useCallback(async (payload: ContentCache) => {
    try {
      Taro.setStorageSync(CACHE_STORAGE_KEY, JSON.stringify(payload));
    } catch (cacheError) {
      console.warn('Failed to save content cache:', cacheError);
    }
  }, []);

  // ── Data fetching ──

  const fetchContent = useCallback(
    async (options?: FetchListOptions) => {
      const {
        force = false,
        showLoading = true,
        search = searchQuery,
        category = activeCategory,
      } = options || {};
      const seq = ++requestSeqRef.current;

      let hasCache = false;
      if (!force && search === searchQuery && category === activeCategory) {
        hasCache = await loadCache();
      }
      if (seq !== requestSeqRef.current) return;

      if (showLoading && !hasCache) {
        setLoading(true);
      }
      setError(null);

      try {
        const articleRes = await contentApi.listArticles({
          page: 1,
          per_page: ARTICLE_PAGE_SIZE,
          search: search || undefined,
          category: category || undefined,
        });
        if (seq !== requestSeqRef.current) return;

        setArticles(articleRes.data);
        setArticlePagination(articleRes.pagination);
        articlesQueryKeyRef.current = buildListQueryKey(category, search);

        await saveCache({
          key: buildCacheKey(search, 'article', category),
          cachedAt: Date.now(),
          articles: articleRes.data,
          articlePagination: articleRes.pagination,
        });
      } catch (fetchError) {
        if (seq !== requestSeqRef.current) return;
        if (!hasCache) {
          const message =
            fetchError instanceof Error ? fetchError.message : '获取内容失败';
          setError(message);
        }
      } finally {
        if (seq === requestSeqRef.current) {
          setLoading(false);
        }
      }
    },
    [activeCategory, loadCache, saveCache, searchQuery],
  );

  const fetchVideos = useCallback(
    async (options?: FetchListOptions) => {
      const {
        showLoading = true,
        search = searchQuery,
        category = activeCategory,
      } = options || {};
      const seq = ++requestSeqRef.current;

      if (showLoading) {
        setLoading(true);
      }
      setError(null);

      try {
        const videoRes = await contentApi.listVideos({
          page: 1,
          per_page: ARTICLE_PAGE_SIZE,
          search: search || undefined,
          category: category || undefined,
        });
        if (seq !== requestSeqRef.current) return;

        setVideos(videoRes.data);
        setVideoPagination(videoRes.pagination);
        videosQueryKeyRef.current = buildListQueryKey(category, search);
      } catch (fetchError) {
        if (seq !== requestSeqRef.current) return;
        const message =
          fetchError instanceof Error ? fetchError.message : '获取视频失败';
        setError(message);
      } finally {
        if (seq === requestSeqRef.current) {
          setLoading(false);
        }
      }
    },
    [activeCategory, searchQuery],
  );

  // ── Event handlers ──

  const refreshByTab = useCallback(
    async (options?: FetchListOptions) => {
      if (activeTab === 'article') {
        await fetchContent(options);
      } else {
        await fetchVideos(options);
      }
    },
    [activeTab, fetchContent, fetchVideos],
  );

  const handleRefresh = useCallback(async () => {
    setRefreshing(true);
    try {
      await refreshByTab({ force: true, showLoading: false });
    } finally {
      setRefreshing(false);
    }
  }, [refreshByTab]);

  const handleSearchInput = useCallback(
    (e: { detail: { value: string } }) => {
      const nextValue = e.detail.value;
      setSearchText(nextValue);
      // 用户手动删空搜索框时自动恢复全量列表，不要求再按一次回车
      if (nextValue.trim() === '' && searchQuery !== '') {
        setSearchQuery('');
        if (activeTab === 'article') {
          fetchContent({ force: true, search: '', category: activeCategory });
        } else {
          fetchVideos({ force: true, search: '', category: activeCategory });
        }
      }
    },
    [activeCategory, activeTab, fetchContent, fetchVideos, searchQuery],
  );

  const handleSearchSubmit = useCallback(() => {
    const query = searchText.trim();
    setSearchQuery(query);
    if (activeTab === 'article') {
      fetchContent({ force: true, search: query, category: activeCategory });
    } else {
      fetchVideos({ force: true, search: query, category: activeCategory });
    }
  }, [activeCategory, activeTab, fetchContent, fetchVideos, searchText]);

  const handleCategoryChange = useCallback(
    (category: ArticleCategoryFilter) => {
      if (category === activeCategory) return;
      setSearchText('');
      setSearchQuery('');
      setArticles([]);
      setArticlePagination(null);
      setVideos([]);
      setVideoPagination(null);
      articlesQueryKeyRef.current = null;
      videosQueryKeyRef.current = null;
      setActiveCategory(category);
    },
    [activeCategory],
  );

  const handleTabChange = useCallback(
    (tab: ClassroomTab) => {
      if (tab === activeTab) return;
      setActiveTab(tab);
      setError(null);
      const targetQueryKey = buildListQueryKey(activeCategory, searchQuery);
      if (tab === 'article') {
        if (articles.length === 0 || articlesQueryKeyRef.current !== targetQueryKey) {
          setArticles([]);
          setArticlePagination(null);
          fetchContent({ force: true, search: searchQuery, category: activeCategory });
        }
      } else {
        if (videos.length === 0 || videosQueryKeyRef.current !== targetQueryKey) {
          setVideos([]);
          setVideoPagination(null);
          fetchVideos({ force: true, search: searchQuery, category: activeCategory });
        }
      }
    },
    [
      activeCategory,
      activeTab,
      articles.length,
      fetchContent,
      fetchVideos,
      searchQuery,
      videos.length,
    ],
  );

  const handleArticlePress = useCallback((articleId: number) => {
    Taro.navigateTo({ url: `/pages/article-detail/index?id=${articleId}` });
  }, []);

  const handleVideoPress = useCallback((videoId: number) => {
    Taro.navigateTo({ url: `/pages/video-detail/index?id=${videoId}` });
  }, []);

  const handleLoadMore = useCallback(async () => {
    const pagination = activeTab === 'article' ? articlePagination : videoPagination;
    if (!pagination?.hasNext || loadingMore) return;
    const nextPage = (pagination.page || 1) + 1;
    const seq = requestSeqRef.current;
    setLoadingMore(true);
    try {
      if (activeTab === 'article') {
        const articleRes = await contentApi.listArticles({
          page: nextPage,
          per_page: ARTICLE_PAGE_SIZE,
          search: searchQuery || undefined,
          category: activeCategory || undefined,
        });
        if (seq !== requestSeqRef.current) return;
        const merged = mergeUniqueById(articles, articleRes.data);
        setArticles(merged);
        setArticlePagination(articleRes.pagination);
        await saveCache({
          key: cacheKey,
          cachedAt: Date.now(),
          articles: merged,
          articlePagination: articleRes.pagination,
        });
      } else {
        const videoRes = await contentApi.listVideos({
          page: nextPage,
          per_page: ARTICLE_PAGE_SIZE,
          search: searchQuery || undefined,
          category: activeCategory || undefined,
        });
        if (seq !== requestSeqRef.current) return;
        setVideos(mergeUniqueById(videos, videoRes.data));
        setVideoPagination(videoRes.pagination);
      }
    } catch (fetchError) {
      if (seq !== requestSeqRef.current) return;
      const message =
        fetchError instanceof Error ? fetchError.message : '加载更多失败';
      setError(message);
    } finally {
      if (seq === requestSeqRef.current) {
        setLoadingMore(false);
      }
    }
  }, [
    activeTab,
    activeCategory,
    articlePagination,
    articles,
    cacheKey,
    loadingMore,
    saveCache,
    searchQuery,
    videoPagination,
    videos,
  ]);

  // ── Bootstrap ──

  useEffect(() => {
    if (articleEnabled) {
      fetchContent({ force: false });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 文章被后端关闭、只开视频时：等开关加载完成后再切到视频 tab
  useEffect(() => {
    if (!featuresLoaded) return;
    if (!articleEnabled && videoEnabled && activeTab !== 'video') {
      setActiveTab('video');
    }
  }, [featuresLoaded, articleEnabled, videoEnabled, activeTab]);

  // "只开视频"配置下补拉一次列表（切 tab 后 deps 变化会再进一次，用 ref 防重复）
  useEffect(() => {
    if (!featuresLoaded || articleEnabled || !videoEnabled) return;
    if (activeTab !== 'video' || autoVideoFetchRef.current) return;
    autoVideoFetchRef.current = true;
    fetchVideos({ force: false });
  }, [featuresLoaded, articleEnabled, videoEnabled, activeTab, fetchVideos]);

  useEffect(() => {
    if (previousCategoryRef.current === activeCategory) return;
    previousCategoryRef.current = activeCategory;
    if (activeTab === 'article') {
      fetchContent({ force: true, search: '', category: activeCategory });
    } else if (activeTab === 'video') {
      fetchVideos({ force: true, search: '', category: activeCategory });
    }
  }, [activeCategory, activeTab, fetchContent, fetchVideos]);

  // ── Derived state ──

  const listMode = resolveClassroomListMode(activeTab, articleEnabled, videoEnabled);
  const currentListCount =
    listMode === 'article' ? articles.length : listMode === 'video' ? videos.length : 0;
  const isEmpty = !loading && currentListCount === 0;
  const total =
    listMode === 'article'
      ? articlePagination?.total ?? 0
      : listMode === 'video'
        ? videoPagination?.total ?? 0
        : 0;
  const hasNext =
    listMode === 'article'
      ? articlePagination?.hasNext
      : listMode === 'video'
        ? videoPagination?.hasNext
        : false;

  // ── Render ──

  // 兜底：文章与视频都被关闭（放在所有 Hook 之后，保持 Hook 数量稳定）
  if (shouldExit) {
    return null;
  }

  return (
    <OrganicBackground variant="morning">
      <ScrollView
        className="page-classroom__scroll"
        scrollY
        refresherEnabled
        refresherTriggered={refreshing}
        onRefresherRefresh={handleRefresh}
      >
        <View className="page-classroom__inner">
            {/* ──── Search & Refresh Bar ──── */}
            <View className="page-classroom__search-bar">
              <View className="page-classroom__search-input">
                <Input
                  placeholder="搜索喂养、护理、随访科普..."
                  containerStyle={{ marginBottom: 0 }}
                  value={searchText}
                  onInput={handleSearchInput}
                  onConfirm={handleSearchSubmit}
                  confirmType="search"
                  leftIcon={<OrganicIcon name="search" size={16} color="#A3958F" />}
                />
              </View>
              <View
                className="page-classroom__refresh-btn"
                onClick={handleRefresh}
                hoverClass="page-classroom__refresh-btn--pressed"
              >
                <OrganicIcon name="refresh" size={15} color="#786B66" />
              </View>
            </View>

            {/* ──── Tab switches ──── */}
            <View className="page-classroom__category-row">
              {articleEnabled && (
                <OrganicChipButton
                  label="文章"
                  active={activeTab === 'article'}
                  onPress={() => handleTabChange('article')}
                />
              )}
              {videoEnabled && (
                <OrganicChipButton
                  label="视频"
                  active={activeTab === 'video'}
                  onPress={() => handleTabChange('video')}
                />
              )}
            </View>

            {/* 文章与视频共用同一套出院状态分类 */}
            {listMode !== 'none' && (
              <ScrollView
                className="page-classroom__stage-scroll"
                scrollX
                enhanced
                showScrollbar={false}
              >
                <View className="page-classroom__stage-row">
                  {ARTICLE_CATEGORY_OPTIONS.map((option) => (
                    <View key={option.value || 'all'} className="page-classroom__stage-item">
                      <OrganicChipButton
                        label={option.label}
                        active={activeCategory === option.value}
                        onPress={() => handleCategoryChange(option.value)}
                      />
                    </View>
                  ))}
                </View>
              </ScrollView>
            )}

            {/* ──── Error banner ──── */}
            {error && (
              <OrganicCard
                variant="soft"
                shadow={false}
                style={{ marginTop: '12px', paddingTop: 8, paddingBottom: 8 }}
              >
                <View className="page-classroom__error-banner">
                  <Text className="page-classroom__error-text">{error}</Text>
                  <View
                    onClick={() => refreshByTab({ force: true })}
                    hoverClass="page-classroom__retry-btn--pressed"
                  >
                    <Text className="page-classroom__error-retry">重试</Text>
                  </View>
                </View>
              </OrganicCard>
            )}

            {/* ──── Section header ──── */}
            <View className="page-classroom__section-header">
              <Text className="page-classroom__section-title">
                {listMode === 'video' ? '精选视频' : '精选文章'}
              </Text>
              <Text className="page-classroom__section-meta">
                共 {total} 条
              </Text>
            </View>

            {/* ──── Content: loading / empty / isolated lists ──── */}
            {loading && currentListCount === 0 ? (
              <View className="page-classroom__loading-row">
                <View className="page-classroom__spinner" />
                <Text className="page-classroom__loading-text">加载中...</Text>
              </View>
            ) : isEmpty ? (
              <OrganicCard variant="ghost" shadow={false} style={{ marginTop: '8px' }}>
                <Text className="page-classroom__empty-text">暂无内容</Text>
              </OrganicCard>
            ) : listMode === 'article' ? (
              <View key="classroom-articles-list" className="page-classroom__article-list">
                {articles.map((article) => (
                  <OrganicCard
                    key={`article-${article.id}`}
                    shadow
                    style={{ paddingTop: 4, paddingBottom: 4 }}
                  >
                    <View
                      className="page-classroom__article-pressable"
                      onClick={() => handleArticlePress(article.id)}
                      hoverClass="page-classroom__article-pressable--pressed"
                    >
                      {article.coverUrl ? (
                        <Image
                          src={article.coverUrl}
                          className="page-classroom__article-thumb"
                          mode="aspectFill"
                          lazyLoad
                        />
                      ) : (
                        <View className="page-classroom__article-thumb page-classroom__thumb-center">
                          <OrganicIcon name="book" size={22} color="#D96B58" />
                        </View>
                      )}

                      <View className="page-classroom__article-body">
                        <Text className="page-classroom__article-title">
                          {article.title}
                        </Text>
                        <Text className="page-classroom__article-meta">
                          {buildArticleMeta(article)}
                        </Text>
                      </View>

                      <Text className="page-classroom__article-arrow">{'\u{203A}'}</Text>
                    </View>
                  </OrganicCard>
                ))}
              </View>
            ) : listMode === 'video' ? (
              <View key="classroom-videos-list" className="page-classroom__video-list">
                {videos.map((video) => (
                  <OrganicCard
                    key={`video-${video.id}`}
                    shadow
                    style={{ paddingTop: 4, paddingBottom: 4 }}
                  >
                    <View
                      className="page-classroom__article-pressable"
                      onClick={() => handleVideoPress(video.id)}
                      hoverClass="page-classroom__article-pressable--pressed"
                    >
                      <View className="page-classroom__article-thumb page-classroom__thumb-center page-classroom__article-thumb--video">
                        <OrganicIcon name="play" size={22} color="#4B89A6" />
                      </View>

                      <View className="page-classroom__article-body">
                        <Text className="page-classroom__article-title">
                          {video.title}
                        </Text>
                        <Text className="page-classroom__article-meta">
                          {video.description || '视频'}
                        </Text>
                      </View>

                      <Text className="page-classroom__article-arrow">{'\u{203A}'}</Text>
                    </View>
                  </OrganicCard>
                ))}
              </View>
            ) : null}

            {/* ──── Load more ──── */}
            {hasNext && (
              <View className="page-classroom__load-more">
                <OrganicButton
                  title={loadingMore ? '加载中...' : '加载更多'}
                  onPress={handleLoadMore}
                  variant="secondary"
                  disabled={loadingMore}
                  style={{ minWidth: 140 }}
                />
              </View>
            )}

            {/* bottom safe-area spacer */}
            <View className="page-classroom__bottom-spacer" />
        </View>
      </ScrollView>
    </OrganicBackground>
  );
}
