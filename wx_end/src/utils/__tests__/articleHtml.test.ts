import { describe, expect, it } from 'bun:test';
import {
  cleanArticleHtml,
  extractArticleImageUrls,
  parseArticleSegments,
} from '../articleHtml';

describe('articleHtml', () => {
  it('keeps cleanArticleHtml compatible with wechat data-src and safety checks', () => {
    const html =
      '<p><img data-src="https://mmbiz.qpic.cn/1.jpg" width="1080"><img src="javascript:alert(1)"></p>';
    const cleaned = cleanArticleHtml(html);

    expect(cleaned).toContain('src="https://mmbiz.qpic.cn/1.jpg"');
    expect(cleaned).not.toContain('javascript:');
  });

  it('returns empty array for empty content', () => {
    expect(parseArticleSegments('')).toEqual([]);
    expect(parseArticleSegments('   <p><br></p>  ')).toEqual([]);
  });

  it('extracts pure image articles into image segments and drops empty wrappers', () => {
    const html =
      '<p><img src="https://a/1.jpg"></p><p><br/></p><section><img src="https://a/2.jpg"></section>';
    const segments = parseArticleSegments(html);

    expect(segments).toEqual([
      { type: 'image', src: 'https://a/1.jpg' },
      { type: 'image', src: 'https://a/2.jpg' },
    ]);
    expect(extractArticleImageUrls(segments)).toEqual([
      'https://a/1.jpg',
      'https://a/2.jpg',
    ]);
  });

  it('preserves text and image order for mixed content and decodes &amp; in src', () => {
    const html =
      '<p>第一段说明</p><p><img data-src="https://mmbiz.qpic.cn/img?wx_fmt=jpeg&amp;tp=webp"></p><p>第二段总结</p>';
    const segments = parseArticleSegments(html);

    expect(segments).toEqual([
      { type: 'html', html: '<p>第一段说明</p>' },
      {
        type: 'image',
        src: 'https://mmbiz.qpic.cn/img?wx_fmt=jpeg&tp=webp',
      },
      { type: 'html', html: '<p>第二段总结</p>' },
    ]);
    expect(extractArticleImageUrls(segments)).toEqual([
      'https://mmbiz.qpic.cn/img?wx_fmt=jpeg&tp=webp',
    ]);
  });

  it('returns single html segment for plain text article', () => {
    const html = '<h2>护理要点</h2><p>保持室内适宜温湿度。</p>';
    const segments = parseArticleSegments(html);

    expect(segments).toEqual([
      { type: 'html', html: '<h2>护理要点</h2><p>保持室内适宜温湿度。</p>' },
    ]);
    expect(extractArticleImageUrls(segments)).toEqual([]);
  });

  it('filters unsafe image protocols and does not unescape encoded script tags', () => {
    const html =
      '<p>&lt;script&gt;alert(1)&lt;/script&gt;</p><img src="javascript:alert(1)"><img src="data:image/png;base64,AAA"><img src="https://safe.example.com/ok.png">';
    const segments = parseArticleSegments(html);

    expect(segments).toEqual([
      { type: 'html', html: '<p>&lt;script&gt;alert(1)&lt;/script&gt;</p>' },
      { type: 'image', src: 'https://safe.example.com/ok.png' },
    ]);
  });

  it('keeps images inside table elements intact as html segment', () => {
    const html =
      '<p>表格前</p><table><tr><td><img src="https://a/in-table.jpg"></td><td>说明</td></tr></table><p><img src="https://a/outside.jpg"></p>';
    const segments = parseArticleSegments(html);

    expect(segments).toHaveLength(2);
    expect(segments[0].type).toBe('html');
    if (segments[0].type === 'html') {
      expect(segments[0].html).toContain('<p>表格前</p>');
      expect(segments[0].html).toContain('<table>');
      expect(segments[0].html).toContain('https://a/in-table.jpg');
      expect(segments[0].html).toContain('</table>');
    }
    expect(segments[1]).toEqual({ type: 'image', src: 'https://a/outside.jpg' });
    expect(extractArticleImageUrls(segments)).toEqual([
      'https://a/outside.jpg',
    ]);
  });
});
