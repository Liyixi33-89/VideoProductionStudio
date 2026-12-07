"""cache 模块：生成缓存（迭代一 FR-20）。"""

from .service import compute_cache_key, invalidate_cache, lookup_cache, put_cache

__all__ = ["compute_cache_key", "invalidate_cache", "lookup_cache", "put_cache"]
