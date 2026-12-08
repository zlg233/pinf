/**
 * 文章富文本安全清洗工具：
 * 1. 不反转义 &lt; / &gt;，避免服务端已转义文本被还原为可执行/可注入 HTML 标签
 * 2. 微信懒加载 data-src -> src，且仅放行 http(s) 图片协议
 * 3. 图片自适应宽度，移除固定像素尺寸
 */
export const cleanArticleHtml = (content: string): string => {
  if (!content) return '';

  const decoded = content
    .replace(/&quot;/g, '"')
    .replace(/&#34;/g, '"')
    .replace(/&#39;/g, "'");

  return decoded
    .replace(/\bdata-src\b/gi, 'src')
    .replace(/<img\b[^>]*>/gi, (tag) => {
      const match =
        tag.match(/\bsrc\s*=\s*"([^"]+)"/i) || tag.match(/\bsrc\s*=\s*'([^']+)'/i);
      if (!match) return '';
      const src = match[1].trim();
      if (!/^https?:\/\//i.test(src)) {
        return '';
      }
      const safeSrc = src.replace(/"/g, '&quot;');
      return `<img src="${safeSrc}" style="display:block;width:100%;height:auto;margin:8px 0;border-radius:8px">`;
    });
};
