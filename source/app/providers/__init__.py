"""适配器注册表。"""
from .base import ProviderResult
from . import aliyun, codex, deepseek, gemini, grok, volc

PROVIDERS = [codex, grok, gemini, deepseek, volc, aliyun]
BY_ID = {p.ID: p for p in PROVIDERS}

def fetch_one(pid: str, cfg: dict) -> ProviderResult:
    mod = BY_ID[pid]
    try:
        return mod.fetch(cfg)
    except Exception as e:  # 兜底，任何 provider 崩了都不影响别的
        r = ProviderResult(id=pid, name=getattr(mod, "NAME", pid), error=f"{type(e).__name__}: {e}")
        import time
        r.fetched_at = time.time()
        return r
