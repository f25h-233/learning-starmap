"""配置加载。

设计文档 §5 的三条约束落在这里：
  1. 模型名是配置项，代码里不出现任何模型字面量。
  2. 每个任务可以有一串候选模型，主模型报错（限流/宕机/区域封锁）时按序退下一个。
  3. 按任务分流：聊天、生成树、抽卡可以是不同的模型。

配置文件读取顺序（后者覆盖前者）：
    config.toml        可以进版本库的公共部分
    config.local.toml  本地私货：api key、内网地址（已 gitignore）
用了 --config 参数时只读那一个文件。
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent

DEFAULT_REF = "mock:mock"

# 各任务的输出预算（max_tokens）。**思考 token 也从这里扣**，所以聊天这种
# 「人设 + 长回答」的任务必须留足：4000 在 2026-12-01 实测会被思考吃光，
# 正文断在半句（真实库 message#170/#176），甚至一个字不剩（#178）。
#
# 为什么是 32000 而不是「干脆不传」：
#   * 不传 `max_tokens` 时，不少兼容端点会回落到自己的小默认值（常见 4096/8192），
#     比写死 4000 好不了多少——「取消」可能反而更容易断；
#   * 上游实测照收 65536，32000 留了一半余量给「思考很长 + 正文很长」的最坏情况；
#   * 成本可以忽略：一次顶格 32000 输出按 deepseek 价位不到一分钱，
#     而截断导致重问一轮要重付全部输入 token，更贵。
# 配置 [llm] 表可以按任务覆盖；写 0 表示**不传 max_tokens**（交给上游默认）。
DEFAULT_TOKEN_BUDGETS: dict[str, int] = {
    "chat": 32000,
    "tree": 32000,
    "extract": 16000,
    "extract_self": 8000,
    "digest": 4000,
    "receipt": 2400,
    "quiz_gen": 16000,
    "grade": 8000,
}
DEFAULT_TOKEN_BUDGET = 16000


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class Provider:
    """一家 API。kind=openai 走 OpenAI 兼容的 /chat/completions；kind=mock 离线假数据。"""

    name: str
    kind: str = "openai"
    base_url: str = ""
    api_key: str = ""
    proxy: str = ""          # 走本地代理时填 http://127.0.0.1:7892，直连留空
    timeout: float = 120.0
    headers: dict[str, str] = field(default_factory=dict)
    responses: dict[str, str] = field(default_factory=dict)

    @property
    def is_mock(self) -> bool:
        return self.kind == "mock"


@dataclass
class Settings:
    raw: dict[str, Any]
    providers: dict[str, Provider]
    task_models: dict[str, list[str]]
    sources: list[Path] = field(default_factory=list)

    # ── 路径 ────────────────────────────────────────────────────────
    @property
    def app_section(self) -> dict[str, Any]:
        return self.raw.get("app", {})

    @property
    def data_dir(self) -> Path:
        # 测试可以用 STARMAP_DATA_DIR 指到临时目录，避免污染真实数据
        override = os.environ.get("STARMAP_DATA_DIR")
        if override:
            return Path(override)
        p = Path(self.app_section.get("data_dir", "data"))
        return p if p.is_absolute() else ROOT / p

    @property
    def db_path(self) -> Path:
        return self.data_dir / "starmap.db"

    @property
    def materials_dir(self) -> Path:
        return self.data_dir / "materials"

    @property
    def images_dir(self) -> Path:
        return self.data_dir / "images"

    # ── 首跑种子 ────────────────────────────────────────────────────
    @property
    def seed_subjects(self) -> list[dict[str, str]]:
        """首跑要种哪些学科。配置里没写 [seed].subjects 时用调用方给的缺省值。

        发行版靠这个把「高等数学 / Python」换成自己的两棵树；
        不写就还是原来那两个，测试和日常使用完全不受影响。
        """
        raw = (self.raw.get("seed") or {}).get("subjects")
        if not raw:
            return []
        out: list[dict[str, str]] = []
        for item in raw:
            if isinstance(item, dict):
                out.append(
                    {
                        "slug": str(item.get("slug", "")),
                        "name": str(item.get("name", "")),
                        "description": str(item.get("description", "")),
                    }
                )
        return [s for s in out if s["slug"] and s["name"]]

    # ── 模型 ────────────────────────────────────────────────────────
    @property
    def chat_section(self) -> dict[str, Any]:
        return self.raw.get("chat", {})

    @property
    def embed_section(self) -> dict[str, Any]:
        return self.raw.get("embed", {})

    def candidates(self, task: str) -> list[tuple[Provider, str]]:
        """按任务取候选模型列表，先主后补。"""
        refs = self.task_models.get(task)
        if not refs:
            refs = self.task_models.get("default")
        if not refs:
            raise ConfigError(
                f"任务 {task!r} 没有配置模型。请在 config.toml 的 [task_models] 里写 "
                f'{task} = "provider:model"，或给一个 default。'
            )
        out: list[tuple[Provider, str]] = []
        for ref in refs:
            if ":" not in ref:
                raise ConfigError(f"任务 {task!r} 的模型引用 {ref!r} 应写成 provider:model")
            pname, model = ref.split(":", 1)
            prov = self.providers.get(pname)
            if prov is None:
                raise ConfigError(f"任务 {task!r} 引用了未定义的 provider {pname!r}")
            out.append((prov, model))
        return out

    def model_label(self, task: str) -> str:
        try:
            return self.candidates(task)[0][1]
        except ConfigError:
            return ""

    # ── 输出预算 ────────────────────────────────────────────────────
    @property
    def llm_section(self) -> dict[str, Any]:
        return self.raw.get("llm") or {}

    def token_budget(self, task: str, override: int | None = None) -> int:
        """这个任务这一轮给多少 max_tokens。

        优先级：调用点显式传的 `override` > `[llm]` 里同名键 > `[llm].default`
        > 内置 `DEFAULT_TOKEN_BUDGETS[task]` > `DEFAULT_TOKEN_BUDGET`。

        **`0` 是一个有意义的值**：表示「不把这个参数发给上游」。推理模型会把
        思考算进 completion_tokens，各家对「不给 max_tokens 时的默认值」口径
        又不一致，所以留这个口子，而不是把 0 当成「没配」。
        """
        if override is not None:
            return max(0, int(override))
        section = self.llm_section
        for key in (task, "default"):
            if key in section:
                try:
                    return max(0, int(section[key]))
                except (TypeError, ValueError):
                    break  # 配置写坏了不静默吞，落到内置默认并留痕
        return DEFAULT_TOKEN_BUDGETS.get(task, DEFAULT_TOKEN_BUDGET)


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, val in override.items():
        if isinstance(val, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], val)
        else:
            out[key] = val
    return out


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value]
    raise ConfigError(f"期望字符串或数组，收到 {type(value).__name__}")


def _read_secret(name: str, spec: dict[str, Any]) -> str:
    if spec.get("api_key"):
        return str(spec["api_key"])
    env_name = spec.get("api_key_env")
    if env_name:
        val = os.environ.get(str(env_name))
        if val:
            return val.strip()
    file_name = spec.get("api_key_file")
    if file_name:
        path = Path(os.path.expanduser(str(file_name)))
        if path.is_file():
            return path.read_text(encoding="utf-8").strip()
        raise ConfigError(f"provider {name!r} 的 api_key_file 不存在：{path}")
    return ""


def load_settings(config_path: str | os.PathLike[str] | None = None) -> Settings:
    paths: list[Path] = []
    if config_path:
        paths = [Path(config_path)]
    else:
        for name in ("config.toml", "config.local.toml"):
            candidate = ROOT / name
            if candidate.is_file():
                paths.append(candidate)
    if not paths:
        raise ConfigError(
            "找不到配置文件。把 config.example.toml 复制成 config.local.toml 再填 key。"
        )

    merged: dict[str, Any] = {}
    for path in paths:
        with path.open("rb") as fh:
            merged = _deep_merge(merged, tomllib.load(fh))

    providers: dict[str, Provider] = {}
    for name, spec in (merged.get("providers") or {}).items():
        if not isinstance(spec, dict):
            raise ConfigError(f"providers.{name} 必须是一个表")
        kind = str(spec.get("kind", "openai"))
        providers[name] = Provider(
            name=name,
            kind=kind,
            base_url=str(spec.get("base_url", "")).rstrip("/"),
            api_key=_read_secret(name, spec),
            proxy=str(spec.get("proxy", "") or ""),
            timeout=float(spec.get("timeout", 120.0)),
            headers={str(k): str(v) for k, v in (spec.get("headers") or {}).items()},
            responses={str(k): str(v) for k, v in (spec.get("responses") or {}).items()},
        )

    task_models: dict[str, list[str]] = {}
    for task, refs in (merged.get("task_models") or {}).items():
        task_models[str(task)] = _as_list(refs)

    if not providers:
        raise ConfigError("配置里一个 provider 都没有")
    if not task_models:
        task_models["default"] = [DEFAULT_REF]

    return Settings(raw=merged, providers=providers, task_models=task_models, sources=paths)
