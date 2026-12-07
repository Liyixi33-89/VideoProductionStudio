import { useEffect, useRef, useState } from 'react';

/**
 * 浏览器无法直接加载的 URL 转换成可显示的地址：
 * - mock://asset/xxx → 内联 SVG 占位图（标注 MOCK）
 * - file://.../xxx.png → 经网关 /api/assets/xxx.png（浏览器不能从 http 页读 file://）
 */
function displaySrc(src: string): { url: string; isMock: boolean } {
  if (src.startsWith('mock://')) {
    const label = src.replace('mock://asset/', '').slice(0, 24);
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="480" height="270"><rect width="100%" height="100%" fill="#eef2f7"/><text x="50%" y="45%" text-anchor="middle" font-size="20" fill="#64748b">MOCK 图片</text><text x="50%" y="60%" text-anchor="middle" font-size="12" fill="#94a3b8">${label}</text></svg>`;
    return { url: `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`, isMock: true };
  }
  if (src.startsWith('file://')) {
    const name = src.split(/[\\/]/).pop() ?? '';
    return { url: `/api/assets/${encodeURIComponent(name)}`, isMock: false };
  }
  return { url: src, isMock: false };
}

/**
 * 懒加载图片：进入视口才加载（IntersectionObserver），加载失败显示占位。
 * 加载前显示骨架占位，避免大量关键帧/画格同时请求。
 */
export function LazyImage({
  src,
  alt,
  className,
}: {
  src: string;
  alt: string;
  className?: string;
}) {
  const ref = useRef<HTMLImageElement>(null);
  const [inView, setInView] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [failed, setFailed] = useState(false);
  const { url, isMock } = displaySrc(src);

  useEffect(() => {
    if (typeof IntersectionObserver === 'undefined') {
      setInView(true);
      return;
    }
    const node = ref.current;
    if (!node) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          setInView(true);
          observer.disconnect();
        }
      },
      { rootMargin: '200px' },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  return (
    <div ref={ref} className={`relative overflow-hidden bg-muted ${className ?? ''}`}>
      {!inView || failed ? (
        <div className="flex h-full w-full items-center justify-center text-xs text-muted-foreground">
          {failed ? '加载失败' : '加载中…'}
        </div>
      ) : (
        <img
          src={url}
          alt={isMock ? `${alt}（Mock 占位图）` : alt}
          loading="lazy"
          onLoad={() => setLoaded(true)}
          onError={() => setFailed(true)}
          className={`h-full w-full object-cover transition-opacity duration-300 ${loaded ? 'opacity-100' : 'opacity-0'}`}
        />
      )}
    </div>
  );
}
